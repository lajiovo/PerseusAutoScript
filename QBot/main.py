import asyncio
import base64
from collections import OrderedDict
import os
import re
import time
import logging

import botpy
from botpy.message import C2CMessage, GroupMessage
from botpy.types.message import MarkdownPayload, MessageMarkdownParams

from config import (
    APP_ID,
    APP_SECRET,
    zConfig,
    _log,
    BotDataManager,
    apply_sdk_patch,
)
from game import GameSystem
from chat import is_unviewable_message, strip_qq_faces
from morecmd import MoreCommandSystem
from opcmd import handle_op_command
from server import start_http_servers
from yz import YunzaiWSClient

# ------------------- 文件配置区 -------------------
TARGET_BOT_PREFIX = zConfig.get_config("bot.target_bot_prefix")
# --------------------------------------------------

apply_sdk_patch()


class MyClient(botpy.Client):

    # =========================================================================
    # 1. 初始化与生命周期
    # =========================================================================
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.start_time = time.time()  # 记录程序初始化开机时间戳
        self.bot_loop = None
        self.data_mgr = BotDataManager()
        self.game_sys = GameSystem(self.data_mgr)
        self.more_cmd_sys = MoreCommandSystem(self.data_mgr)
        # 合并发送防抖缓冲区（按 session_key 独立管理）
        self._chat_buffers = {}
        self.chat_debounce_seconds = 2.0
        # 主动打招呼后台调度任务
        self._greeting_task = None
        self.greeting_poll_seconds = 60.0
        # 消息去重缓存（结合 msg_id + msg_seq + message_scene.ext.msg_idx）
        self._seen_msg_keys = OrderedDict()
        self._seen_msg_max_size = 1000
        self._seen_msg_ttl = 300.0
        # msg_idx -> 发送者/内容索引缓存（用于精准识别引用消息的原发送者）
        self._msg_idx_cache = OrderedDict()
        self._msg_idx_cache_max = 1000
        # 各会话最近机器人回复文本（用于辅助识别被引用消息是否出自机器人）
        self._recent_bot_replies = {}
        # 实例化 YunzaiWSClient
        self.youzai_mgr = YunzaiWSClient(self)
        
        # 统计信息计数器（从 data_mgr 的 extra 恢复或初始化）
        saved_stats = self.data_mgr.get_extra_data("bot_stats", {})
        self.stats_total_messages = saved_stats.get("total_messages", 0)  # 消息总通量（接收+发送或总接收量）
        self.stats_received_messages = saved_stats.get("received_messages", 0)  # 接收量
        self.stats_reply_count = saved_stats.get("reply_count", 0)        # 回复量
        self.stats_processed_count = saved_stats.get("processed_count", 0)    # 处理量（指令/事件处理数）
        self.active_groups = set(saved_stats.get("active_groups", []))        # 活跃群聊集合
        self.save_bot_stats()

    def save_bot_stats(self):
        """将 QBot 统计信息保存到 data_mgr 的 extra 字段中进行持久化与管理"""
        uptime = int(time.time() - getattr(self, "start_time", time.time()))
        status_data = {
            "status": "success",
            "uptime": uptime,
            "total_messages": self.stats_total_messages,
            "received_messages": self.stats_received_messages,
            "reply_count": self.stats_reply_count,
            "processed_count": self.stats_processed_count,
            "active_groups_count": len(self.active_groups),
            "active_groups": list(self.active_groups),
            "system_active": self.data_mgr.is_system_active()
        }
        self.data_mgr.set_extra_data("bot_stats", status_data)

    async def on_ready(self):
        logging.info(f"robot 「{self.robot.name}」 已成功上线！")
        self.bot_loop = asyncio.get_running_loop()
        start_http_servers(self)
        if not self._greeting_task or self._greeting_task.done():
            self._greeting_task = asyncio.create_task(self._proactive_greeting_loop())
        await self.notify_group_3("🟢 机器人已上线并准备就绪！")

    # =========================================================================
    # 2. 核心 HTTP 底层请求封装
    # =========================================================================
    async def _raw_post(self, route_path: str, payload: dict, **path_params):
        """通用底层 HTTP POST 请求，绕过 SDK 强类型校验"""
        route = botpy.http.Route("POST", route_path, **path_params)
        http_client = getattr(self.api, "_http", None) or getattr(
            self, "_http", None
        )
        if not http_client:
            raise AttributeError("未能获取到 SDK 底层 _http 请求对象")
        return await http_client.request(route, json=payload)

    async def _raw_put(self, route_path: str, payload: dict, **path_params):
        """通用底层 HTTP PUT 请求，绕过 SDK 强类型校验"""
        route = botpy.http.Route("PUT", route_path, **path_params)
        http_client = getattr(self.api, "_http", None) or getattr(
            self, "_http", None
        )
        if not http_client:
            raise AttributeError("未能获取到 SDK 底层 _http 请求对象")
        return await http_client.request(route, json=payload)

    # =========================================================================
    # 3. 各种类型消息发送接口 (Text, Markdown, Image, Card, Panel/Menu)
    # =========================================================================
    # --- 文本/引用消息 ---
    async def send_group_text(
        self,
        group_openid: str,
        content: str,
        msg_id: str = "",
        ref_msg_id: str = None,
        msg_seq: int = None,
    ):
        """发送纯文本消息 (msg_type=0)，支持引用回复与消息序号"""
        kwargs = {
            "group_openid": group_openid,
            "msg_type": 0,
            "content": content,
            "msg_id": msg_id,
        }
        self.stats_reply_count += 1
        self.stats_total_messages += 1
        self.save_bot_stats()
        if ref_msg_id:
            kwargs["message_reference"] = {"message_id": ref_msg_id}
        if msg_seq is not None:
            kwargs["msg_seq"] = msg_seq

        await self.api.post_group_message(**kwargs)
        logging.info(f"💬 [文本/引用消息发送成功] OpenID: {group_openid}")

    async def send_c2c_text(
        self,
        user_openid: str,
        content: str,
        msg_id: str = "",
        ref_msg_id: str = None,
        msg_seq: int = None,
    ):
        """发送单聊纯文本消息 (msg_type=0)，支持引用回复与消息序号"""
        payload = {
            "msg_type": 0,
            "content": content,
        }
        self.stats_reply_count += 1
        self.stats_total_messages += 1
        self.save_bot_stats()
        if msg_id:
            payload["msg_id"] = msg_id
        if ref_msg_id:
            payload["message_reference"] = {"message_id": ref_msg_id}
        if msg_seq is not None:
            payload["msg_seq"] = msg_seq

        await self._raw_post(
            "/v2/users/{user_openid}/messages",
            payload,
            user_openid=user_openid,
        )
        logging.info(f"💬 [单聊文本消息发送成功] UserOpenID: {user_openid}")

    # --- Markdown & 内嵌键盘 ---
    async def send_group_markdown_by_content(
        self,
        group_openid: str,
        content: str,
        msg_id: str = "",
        keyboard: dict = None,
        msg_seq: int = None,
    ):
        """通过原生的 Markdown 文本内容发送群消息 (msg_type=2)，支持拼接内嵌键盘与消息序号"""
        markdown = MarkdownPayload(content=content)
        kwargs = {
            "group_openid": group_openid,
            "msg_type": 2,
            "markdown": markdown,
            "msg_id": msg_id,
        }
        self.stats_reply_count += 1
        self.stats_total_messages += 1
        self.save_bot_stats()
        if keyboard:
            kwargs["keyboard"] = keyboard
        if msg_seq is not None:
            kwargs["msg_seq"] = msg_seq

        await self.api.post_group_message(**kwargs)
        logging.info(f"📢 [Markdown 发送成功] OpenID: {group_openid}")

    async def send_c2c_markdown_by_content(
        self,
        user_openid: str,
        content: str,
        msg_id: str = "",
        keyboard: dict = None,
        msg_seq: int = None,
    ):
        """通过原生的 Markdown 文本内容发送单聊消息 (msg_type=2)，支持拼接内嵌键盘与消息序号"""
        payload = {
            "msg_type": 2,
            "markdown": {"content": content},
        }
        self.stats_reply_count += 1
        self.stats_total_messages += 1
        self.save_bot_stats()
        if msg_id:
            payload["msg_id"] = msg_id
        if keyboard:
            payload["keyboard"] = keyboard
        if msg_seq is not None:
            payload["msg_seq"] = msg_seq

        await self._raw_post(
            "/v2/users/{user_openid}/messages",
            payload,
            user_openid=user_openid,
        )
        logging.info(f"📢 [单聊 Markdown 发送成功] UserOpenID: {user_openid}")

    async def send_group_markdown_by_template(
        self,
        group_openid: str,
        template_id: str,
        params_dict: dict,
        msg_id: str = "",
        keyboard: dict = None,
        msg_seq: int = None,
    ):
        """通过自定义模板 ID 和参数列表发送 Markdown 消息"""
        self.stats_reply_count += 1
        self.stats_total_messages += 1
        self.save_bot_stats()
        params = [
            MessageMarkdownParams(key=k, values=v if isinstance(v, list) else [v])
            for k, v in params_dict.items()
        ]
        markdown = MarkdownPayload(
            custom_template_id=template_id, params=params
        )
        kwargs = {
            "group_openid": group_openid,
            "msg_type": 2,
            "markdown": markdown,
            "msg_id": msg_id,
        }
        if keyboard:
            kwargs["keyboard"] = keyboard
        if msg_seq is not None:
            kwargs["msg_seq"] = msg_seq

        await self.api.post_group_message(**kwargs)
        logging.info(f"📢 [Markdown 模板发送成功] OpenID: {group_openid}")

    # --- 富媒体图片发送 ---
    async def send_group_image(
        self,
        group_openid: str,
        file_path_or_url: str,
        content: str = "",
        msg_id: str = "",
        ref_msg_id: str = None,
        msg_seq: int = None,
    ):
        """支持本地路径或网络 URL 发送群图片 (msg_type=7)"""
        logging.info(f"🖼️ 正在处理群图片发送: {file_path_or_url}")
        self.stats_reply_count += 1
        self.stats_total_messages += 1
        self.save_bot_stats()

        if file_path_or_url.startswith("http://") or file_path_or_url.startswith(
            "https://"
        ):
            upload_res = await self.api.post_group_file(
                group_openid=group_openid, file_type=1, url=file_path_or_url
            )
        else:
            if not os.path.exists(file_path_or_url):
                raise FileNotFoundError(f"本地图片不存在: {file_path_or_url}")

            with open(file_path_or_url, "rb") as f:
                file_base64 = base64.b64encode(f.read()).decode("utf-8")

            upload_payload = {"file_type": 1, "file_data": file_base64}
            upload_res = await self._raw_post(
                "/v2/groups/{group_openid}/files",
                upload_payload,
                group_openid=group_openid,
            )

        file_info = (
            upload_res.get("file_info")
            if isinstance(upload_res, dict)
            else getattr(upload_res, "file_info", upload_res)
        )

        kwargs = {
            "group_openid": group_openid,
            "msg_type": 7,
            "msg_id": msg_id,
            "media": {"file_info": file_info},
        }
        if content:
            kwargs["content"] = content
        if ref_msg_id:
            kwargs["message_reference"] = {"message_id": ref_msg_id}
        if msg_seq is not None:
            kwargs["msg_seq"] = msg_seq

        await self.api.post_group_message(**kwargs)
        logging.info(f"🖼️ [富媒体图片发送成功] OpenID: {group_openid}")

    async def send_c2c_image(
        self,
        user_openid: str,
        file_path_or_url: str,
        content: str = "",
        msg_id: str = "",
        ref_msg_id: str = None,
        msg_seq: int = None,
    ):
        """支持本地路径或网络 URL 发送单聊图片 (msg_type=7)"""
        logging.info(f"🖼️ 正在处理单聊图片发送: {file_path_or_url}")
        self.stats_reply_count += 1
        self.stats_total_messages += 1
        self.save_bot_stats()

        if file_path_or_url.startswith("http://") or file_path_or_url.startswith(
            "https://"
        ):
            upload_res = await self._raw_post(
                "/v2/users/{user_openid}/files",
                {"file_type": 1, "url": file_path_or_url},
                user_openid=user_openid,
            )
        else:
            if not os.path.exists(file_path_or_url):
                raise FileNotFoundError(f"本地图片不存在: {file_path_or_url}")

            with open(file_path_or_url, "rb") as f:
                file_base64 = base64.b64encode(f.read()).decode("utf-8")

            upload_payload = {"file_type": 1, "file_data": file_base64}
            upload_res = await self._raw_post(
                "/v2/users/{user_openid}/files",
                upload_payload,
                user_openid=user_openid,
            )

        file_info = (
            upload_res.get("file_info")
            if isinstance(upload_res, dict)
            else getattr(upload_res, "file_info", upload_res)
        )

        payload = {
            "msg_type": 7,
            "media": {"file_info": file_info},
        }
        if content:
            payload["content"] = content
        if msg_id:
            payload["msg_id"] = msg_id
        if ref_msg_id:
            payload["message_reference"] = {"message_id": ref_msg_id}
        if msg_seq is not None:
            payload["msg_seq"] = msg_seq

        await self._raw_post(
            "/v2/users/{user_openid}/messages",
            payload,
            user_openid=user_openid,
        )
        logging.info(f"🖼️ [单聊富媒体图片发送成功] UserOpenID: {user_openid}")

    # --- 图文卡片 ---
    async def send_group_card(
        self,
        group_openid: str,
        title: str,
        desc: str,
        pic_url: str,
        jump_url: str,
        msg_id: str = "",
        msg_seq: int = None,
    ):
        """发送图文卡片消息 (msg_type=8)"""
        payload = {
            "msg_type": 8,
            "card": {
                "type": "tuwen",
                "content": {
                    "title": title,
                    "description": desc,
                    "pic_url": pic_url,
                    "url": jump_url,
                },
            },
        }
        self.stats_reply_count += 1
        self.stats_total_messages += 1
        if msg_id:
            payload["msg_id"] = msg_id
        if msg_seq is not None:
            payload["msg_seq"] = msg_seq

        await self._raw_post(
            "/v2/groups/{group_openid}/messages",
            payload,
            group_openid=group_openid,
        )
        logging.info(f"🃏 [图文卡片发送成功] OpenID: {group_openid}")
        self.save_bot_stats()

    # --- 指令面板 & 自定义菜单 ---
    async def create_panel(
        self,
        scope: str,
        panel: dict,
        target_type: str = "all",
        user_openids: list = None,
        group_openids: list = None,
    ):
        """创建指令面板，仅支持 c2c 和 group 场景"""
        if scope not in ["c2c", "group"]:
            raise ValueError("仅支持 c2c 或 group 场景创建面板")

        payload = {
            "scope": scope,
            "target_type": target_type,
            "panel": panel,
        }
        if scope == "c2c" and target_type == "specific" and user_openids:
            payload["user_openids"] = user_openids
        elif scope == "group" and target_type == "specific" and group_openids:
            payload["group_openids"] = group_openids

        res = await self._raw_post("/v2/panels", payload)
        logging.info(f"📋 [创建指令面板成功] Scope: {scope}, Response: {res}")
        return res

    async def set_c2c_menu(self, menu: dict):
        """修改 C2C 全局自定义菜单"""
        payload = {"menu": menu}
        res = await self._raw_put("/v2/menu", payload)
        logging.info(f"📌 [修改C2C自定义菜单成功] Response: {res}")
        return res

    # =========================================================================
    # 4. SERVER / 外部调用与系统辅助
    # =========================================================================
    async def api_send_c2c_text(self, user_openid: str, content: str):
        """供 Server 调用的主动发送私聊纯文本消息接口，并同步写入聊天记录"""
        try:
            await self.send_c2c_text(user_openid=user_openid, content=content)
            # 使用标准的 append_c2c_message 写入，助手角色指定为 assistant
            self.data_mgr.append_c2c_message(
                user_id=user_openid, content=content, role="assistant"
            )
            return True
        except Exception as e:
            logging.error(f"❌ [Server 发送 C2C 消息被拒收/报错] UserOpenID: {user_openid}, 原因: {e}")
            return False

    async def api_send_group_text(self, group_openid: str, content: str):
        """供 Server 调用的主动发送群聊纯文本消息接口，并同步写入聊天记录"""
        try:
            await self.send_group_text(group_openid=group_openid, content=content)
            # 使用标准的 append_group_message 写入
            self.data_mgr.append_group_message(
                group_id=group_openid, user_id="BOT", content=content, role="assistant"
            )
            return True
        except Exception as e:
            logging.error(f"❌ [Server 发送 Group 消息被拒收/报错] GroupOpenID: {group_openid}, 原因: {e}")
            return False

    def _get_group_openid_by_num(self, target_group_num, opsetting: dict = None):
        """获取指定编号对应的群 OpenID
        查找优先级：优先从 opsetting["group_tags"] 读取，其次从 groupinfo (get_group_list/get_group_tag) 读取
        """
        if target_group_num is None:
            return None

        eff_str = str(target_group_num)
        if opsetting is None:
            opsetting = self.data_mgr.get_opsetting()

        # 1. 优先从 opsetting 的 group_tags 读取
        group_tags = opsetting.get("group_tags", {})
        if isinstance(group_tags, dict):
            # 兼容 {"1": "openid_xxx"} 格式
            if eff_str in group_tags and isinstance(group_tags[eff_str], str):
                return group_tags[eff_str]
            # 兼容 {"openid_xxx": 1} 或 {"openid_xxx": "1"} 格式
            for gid, tag in group_tags.items():
                if str(tag) == eff_str:
                    return gid

        # 2. 其次从 groupinfo (get_group_list / get_group_tag) 中读取
        group_list = self.data_mgr.get_group_list()
        for g_info in group_list:
            gid = g_info.get("group_id")
            tag_num = g_info.get("tag_num")
            grouptag = g_info.get("grouptag")
            direct_tag = self.data_mgr.get_group_tag(gid) if gid else ""

            if (
                (tag_num is not None and str(tag_num) == eff_str)
                or (grouptag is not None and str(grouptag) == eff_str)
                or (direct_tag and str(direct_tag) == eff_str)
            ):
                return gid

        return None

    async def notify_group_3(self, message: str):
        """上下线通知群（从 opsetting 读取提醒群编号，默认群 3；优先 opsetting 读取 group_tags，其次 groupinfo）"""
        # 1. 从 opsetting 中读取提醒群编号
        opsetting = self.data_mgr.get_opsetting()
        target_group_num = opsetting.get("notify_group_num", 3)

        # 2. 定位 OpenID：优先 opsetting["group_tags"]，其次 groupinfo
        target_openid = self._get_group_openid_by_num(target_group_num, opsetting)

        if target_openid:
            try:
                await self.api.post_group_message(
                    group_openid=target_openid, msg_type=0, content=message
                )
                logging.info(
                    f"📢 [群{target_group_num}通知成功] 内容: {message}"
                )
            except Exception as e:
                logging.error(
                    f"❌ 发送群 {target_group_num} 通知失败: {e}"
                )
        else:
            logging.info(
                f"ℹ️ 未绑定【群 {target_group_num}】，跳过通知。"
            )

    async def shutdown_system(self, reason: str = "系统下线"):
        logging.info(f"🛑 正在执行系统退出程序... 原因: {reason}")
        self.save_bot_stats()
        if hasattr(self, "youzai_mgr") and self.youzai_mgr:
            await self.youzai_mgr.close_connection()
        await self.notify_group_3(
            f"🔴 机器人收到下线指令 ({reason})，正在退出..."
        )
        await asyncio.sleep(1)
        os._exit(0)

    async def push_message_to_group(
        self, msg_content: str, target_group_num: str = None
    ):
        """推送消息到指定群，接入新版 data_mgr 协议"""
        push_active = self.data_mgr.get_extra_data("push_active", True)
        if not push_active:
            logging.info("ℹ️ Push 功能已关闭，跳过推送。")
            return

        # 1. 从 opsetting 读取默认推送群配置
        opsetting = self.data_mgr.get_opsetting()
        default_push_group = opsetting.get("push_target_group", None)

        target_openid, warning_msg = None, ""
        effective_group_num = target_group_num or default_push_group

        # 2. 定位 OpenID：优先 opsetting["group_tags"]，其次 groupinfo
        if effective_group_num:
            target_openid = self._get_group_openid_by_num(effective_group_num, opsetting)

        # 3. 如果未定位到对应的群，降级寻找绑定的群 1
        if not target_openid:
            target_openid = self._get_group_openid_by_num(1, opsetting)

            if effective_group_num and target_openid:
                warning_msg = f"\n\n⚠️ [系统提示] 未找到绑定的群 {effective_group_num}，已默认推送至群 1"

        if not target_openid:
            logging.error(
                f"❌ 推送失败：未找到群 {effective_group_num}，且数据库中未绑定【群 1】。"
            )
            return

        full_content = f"{msg_content}{warning_msg}"

        try:
            await self.send_group_markdown_by_content(
                group_openid=target_openid,
                content=full_content,
            )
            logging.info(f"📢 [Markdown 推送成功] OpenID: {target_openid}")

        except Exception as e:
            logging.error(f"❌ 推送消息被拒收/失败: {e}")

    # =========================================================================
    # 5. 指令处理与统一回复分发逻辑
    # =========================================================================
    def handle_op_command(
        self,
        args: list,
        sender_openid: str,
        raw_message: object,
        group_id: str,
    ):
        return handle_op_command(self, args, sender_openid, raw_message, group_id)

    async def send_reply(
        self, res: dict, target_id: str, msg_id: str, is_c2c: bool = False
    ):
        """统一合并的回复发送函数，根据 res 数据字典中的 msg_type 参数分发逻辑"""
        # self.stats_reply_count += 1
        # self.stats_total_messages += 1
        msg_type = res.get("msg_type", 0)
        reply_content = res.get("content", "")
        msg_seq = res.get("msg_seq", None)

        if msg_type == 2:
            kb = res.get("keyboard")
            try:
                if is_c2c:
                    await self.send_c2c_markdown_by_content(
                        user_openid=target_id,
                        content=reply_content,
                        msg_id=msg_id,
                        keyboard=kb,
                        msg_seq=msg_seq,
                    )
                else:
                    await self.send_group_markdown_by_content(
                        group_openid=target_id,
                        content=reply_content,
                        msg_id=msg_id,
                        keyboard=kb,
                        msg_seq=msg_seq,
                    )
            except Exception as md_err:
                if kb:
                    logging.warning(
                        f"⚠️ [send_reply] 带 keyboard 的 Markdown 发送失败，自动降级为无 keyboard 发送: {md_err}"
                    )
                    try:
                        if is_c2c:
                            await self.send_c2c_markdown_by_content(
                                user_openid=target_id,
                                content=reply_content,
                                msg_id=msg_id,
                                keyboard=None,
                                msg_seq=msg_seq,
                            )
                        else:
                            await self.send_group_markdown_by_content(
                                group_openid=target_id,
                                content=reply_content,
                                msg_id=msg_id,
                                keyboard=None,
                                msg_seq=msg_seq,
                            )
                    except Exception as md_err2:
                        logging.warning(
                            f"⚠️ [send_reply] 无 keyboard Markdown 仍失败，降级为纯文本发送: {md_err2}"
                        )
                        if is_c2c:
                            await self.send_c2c_text(
                                user_openid=target_id,
                                content=reply_content,
                                msg_id=msg_id,
                                msg_seq=msg_seq,
                            )
                        else:
                            await self.send_group_text(
                                group_openid=target_id,
                                content=reply_content,
                                msg_id=msg_id,
                                msg_seq=msg_seq,
                            )
                else:
                    logging.warning(
                        f"⚠️ [send_reply] Markdown 发送失败，降级为纯文本发送: {md_err}"
                    )
                    if is_c2c:
                        await self.send_c2c_text(
                            user_openid=target_id,
                            content=reply_content,
                            msg_id=msg_id,
                            msg_seq=msg_seq,
                        )
                    else:
                        await self.send_group_text(
                            group_openid=target_id,
                            content=reply_content,
                            msg_id=msg_id,
                            msg_seq=msg_seq,
                        )
        elif msg_type == 7:
            if is_c2c:
                await self.send_c2c_image(
                    user_openid=target_id,
                    file_path_or_url=res.get("url") or res.get("file_path"),
                    content=reply_content,
                    msg_id=msg_id,
                    msg_seq=msg_seq,
                )
            else:
                await self.send_group_image(
                    group_openid=target_id,
                    file_path_or_url=res.get("url") or res.get("file_path"),
                    content=reply_content,
                    msg_id=msg_id,
                    msg_seq=msg_seq,
                )
        elif msg_type == 8:
            card = res.get("card", {})
            card_content = card.get("content", {})
            reply_content = card_content.get("title", "")
            if is_c2c:
                await self.send_c2c_text(
                    user_openid=target_id,
                    content=reply_content,
                    msg_id=msg_id,
                    msg_seq=msg_seq,
                )
            else:
                await self.send_group_card(
                    group_openid=target_id,
                    title=card_content.get("title", ""),
                    desc=card_content.get("description", ""),
                    pic_url=card_content.get("pic_url", ""),
                    jump_url=card_content.get("url", ""),
                    msg_id=msg_id,
                    msg_seq=msg_seq,
                )
        else:
            if is_c2c:
                await self.send_c2c_text(
                    user_openid=target_id,
                    content=reply_content,
                    msg_id=msg_id,
                    msg_seq=msg_seq,
                )
            else:
                await self.send_group_text(
                    group_openid=target_id,
                    content=reply_content,
                    msg_id=msg_id,
                    msg_seq=msg_seq,
                )

        # 自动记录机器人的回复 ( role 使用 assistant )
        if reply_content:
            if is_c2c:
                self.data_mgr.append_c2c_message(
                    user_id=target_id, content=reply_content, role="assistant"
                )
            else:
                self.data_mgr.append_group_message(
                    group_id=target_id, user_id="BOT", content=reply_content, role="assistant"
                )
        self.save_bot_stats()

    async def process_command(
        self,
        content: str,
        sender_openid: str,
        raw_message: object,
        group_id: str,
        is_c2c: bool = False,
    ):
        target_id = sender_openid if is_c2c else group_id
        cmd_text = content[1:].strip()
        parts = cmd_text.split()
        cmd = parts[0].lower() if parts else ""

        # #op 指令分发与动态消息类型处理
        if cmd == "op":
            op_res = self.handle_op_command(
                parts[1:], sender_openid, raw_message, group_id
            )
            if asyncio.iscoroutine(op_res):
                op_res = await op_res

            if isinstance(op_res, dict):
                await self.send_reply(
                    op_res, target_id, raw_message.id, is_c2c=is_c2c
                )
                return None
            return op_res

        if cmd == "ping":
            elapsed_seconds = int(time.time() - self.start_time)
            days, remainder = divmod(elapsed_seconds, 86400)
            hours, remainder = divmod(remainder, 3600)
            minutes, seconds = divmod(remainder, 60)

            uptime_str = ""
            if days > 0:
                uptime_str += f"{days}天"
            if hours > 0 or days > 0:
                uptime_str += f"{hours}小时"
            if minutes > 0 or hours > 0 or days > 0:
                uptime_str += f"{minutes}分"
            uptime_str += f"{seconds}秒"

            # 使用标准的 is_system_active 检查激活状态
            system_active = self.data_mgr.is_system_active()
            status_text = "正常开启" if system_active else "暂停维护中"
            return (
                f"Pong! 机器人正常运行中 ⚡\n当前服务状态：{status_text}\n已连续运行：{uptime_str}"
            )

        # 维护状态下，直接返回 None，不响应其他指令
        if not self.data_mgr.is_system_active():
            return None

        # ------------------- #y / #yxxx 按需连接并转发至 YouzaiBot (15min自动断开) -------------------
        if cmd_text.startswith("y"):
            yb_command = cmd_text[1:].lstrip("#").strip()
            if not yb_command:
                yb_command = "帮助"

            yz_res = await self.youzai_mgr.send_command(
                command_text=yb_command,
                sender_openid=sender_openid,
                raw_message=raw_message,
                group_id=group_id,
                is_c2c=is_c2c,
            )

            if isinstance(yz_res, dict):
                await self.send_reply(yz_res, target_id, raw_message.id, is_c2c=is_c2c)
                return None
            return yz_res

        # ------------------- #morecmd / 前置指令转发 -------------------
        # 若用户执行 #chat stop，取消当前会话尚未发出的 5s 合并缓冲任务
        if cmd in ("chat", "聊天") and len(parts) > 1 and parts[1].lower() in ("stop", "off", "停止", "关闭"):
            chat_sys = getattr(self.more_cmd_sys, "chat_sys", None)
            if chat_sys:
                skey = chat_sys.get_session_key(sender_openid, group_id, is_c2c)
                buf = self._chat_buffers.pop(skey, None)
                if buf and buf.get("task") and not buf["task"].done():
                    buf["task"].cancel()
                    logging.info(f"[ChatDebounce] 收到 #chat stop，已取消待合并任务 | session={skey}")

        more_res = await asyncio.to_thread(
            self.more_cmd_sys.handle_command,
            cmd,
            parts,
            sender_openid,
            group_id,
            is_c2c,
        )
        if more_res is not None:
            if isinstance(more_res, dict):
                await self.send_reply(more_res, target_id, raw_message.id, is_c2c=is_c2c)
                return None
            return more_res

        # ------------------- #game 等其他指令分发与动态消息类型处理 -------------------
        game_res = self.game_sys.handle_command(cmd, parts, sender_openid)

        # 支持 handle_command 返回字典格式，灵活判定 msg_type
        if isinstance(game_res, dict):
            await self.send_reply(game_res, target_id, raw_message.id, is_c2c=is_c2c)
            return None

        # 若返回普通字符串，则交给 _handle_group_msg / _handle_c2c_msg 发送纯文本消息
        return game_res

    async def _flush_chat_buffer_after_delay(self, skey: str, delay: float):
        """等待防抖窗口结束后，将 5s 内收到的多条消息合并发送给聊天模块"""
        try:
            await asyncio.sleep(delay)
        except asyncio.CancelledError:
            return

        current_task = asyncio.current_task()
        buf = self._chat_buffers.get(skey)
        if not buf or buf.get("task") is not current_task:
            return
        self._chat_buffers.pop(skey, None)

        messages = buf.get("messages") or []
        if not messages:
            return

        sender_openid = buf.get("sender_openid", "")
        group_id = buf.get("group_id", "")
        msg_id = buf.get("msg_id", "")
        is_c2c = bool(buf.get("is_c2c", False))

        chat_sys = getattr(self.more_cmd_sys, "chat_sys", None)
        if not chat_sys or not self.data_mgr.is_system_active():
            return
        if not chat_sys.is_chat_active(sender_openid, group_id=group_id, is_c2c=is_c2c):
            logging.info(f"[ChatDebounce] 窗口结束但聊天模式已关闭，跳过发送 | session={skey}")
            return

        logging.info(
            f"[ChatDebounce] 5s 合并窗口结束，开始发送批次 | session={skey} | count={len(messages)}"
        )
        self.stats_processed_count += 1
        try:
            chat_res = await asyncio.to_thread(
                chat_sys.chat_reply,
                None,
                sender_openid,
                group_id,
                is_c2c,
                messages,
            )
            reply_text = (chat_res.get("text") or "").strip() if isinstance(chat_res, dict) else ""
            if not reply_text:
                return

            target_id = sender_openid if is_c2c else group_id
            # 若包含 Markdown 排版或 inline keyboard（包括限额/超时/限制错误弹窗），统一走 send_reply (msg_type=2)
            if isinstance(chat_res, dict) and (
                chat_res.get("msg_type") == 2 or chat_res.get("keyboard")
            ):
                payload_dict = dict(chat_res)
                payload_dict.setdefault("msg_type", 2)
                payload_dict.setdefault("content", reply_text)
                await self.send_reply(payload_dict, target_id, msg_id, is_c2c=is_c2c)
                self._record_bot_reply_text(target_id, reply_text)
                return

            if is_c2c:
                await self.send_c2c_text(
                    user_openid=sender_openid,
                    content=reply_text,
                    msg_id=msg_id,
                )
                self._record_bot_reply_text(sender_openid, reply_text)
                self.data_mgr.append_c2c_message(
                    user_id=sender_openid, content=reply_text, role="assistant"
                )
            else:
                await self.send_group_text(
                    group_openid=group_id,
                    content=reply_text,
                    msg_id=msg_id,
                )
                self._record_bot_reply_text(group_id, reply_text)
                self.data_mgr.append_group_message(
                    group_id=group_id, user_id="BOT", content=reply_text, role="assistant"
                )
            self.save_bot_stats()
        except Exception as e:
            logging.error(f"[ChatDebounce] Chat 模式消息回复失败 (session={skey}): {e}")

    async def _run_due_proactive_greetings(self):
        """检查并发送已到时间的主动打招呼；若 AI 请求或消息推送失败则直接放弃"""
        if not self.data_mgr.is_system_active():
            return
        chat_sys = getattr(self.more_cmd_sys, "chat_sys", None)
        if not chat_sys:
            return

        due_sessions = await asyncio.to_thread(chat_sys.get_due_greeting_sessions)
        for skey in due_sessions:
            try:
                greet_res = await asyncio.to_thread(
                    chat_sys.generate_proactive_greeting, skey
                )
                if not isinstance(greet_res, dict) or not greet_res.get("ok"):
                    # 请求失败则放弃本次打招呼，不打扰用户
                    continue

                reply_text = (greet_res.get("text") or "").strip()
                target_id = greet_res.get("target_id") or ""
                is_c2c = bool(greet_res.get("is_c2c", False))
                if not reply_text or not target_id:
                    continue

                if greet_res.get("msg_type") == 2 or greet_res.get("keyboard"):
                    payload_dict = dict(greet_res)
                    payload_dict.setdefault("msg_type", 2)
                    payload_dict.setdefault("content", reply_text)
                    await self.send_reply(payload_dict, target_id, msg_id="", is_c2c=is_c2c)
                    self._record_bot_reply_text(target_id, reply_text)
                elif is_c2c:
                    await self.send_c2c_text(user_openid=target_id, content=reply_text, msg_id="")
                    self._record_bot_reply_text(target_id, reply_text)
                    self.data_mgr.append_c2c_message(
                        user_id=target_id, content=reply_text, role="assistant"
                    )
                else:
                    await self.send_group_text(group_openid=target_id, content=reply_text, msg_id="")
                    self._record_bot_reply_text(target_id, reply_text)
                    self.data_mgr.append_group_message(
                        group_id=target_id, user_id="BOT", content=reply_text, role="assistant"
                    )
                self.save_bot_stats()
                logging.info(
                    f"[ChatGreet] 主动打招呼发送成功 | session={skey} | next_in={greet_res.get('next_greet_minutes')}min"
                )
            except Exception as e:
                logging.warning(f"[ChatGreet] 主动打招呼推送失败，已放弃本次发送 (session={skey}): {e}")

    async def _proactive_greeting_loop(self):
        """后台定时巡检主动打招呼任务"""
        logging.info(f"[ChatGreet] 主动打招呼调度协程已启动（间隔 {self.greeting_poll_seconds}s）")
        while True:
            try:
                await asyncio.sleep(self.greeting_poll_seconds)
                await self._run_due_proactive_greetings()
            except asyncio.CancelledError:
                logging.info("[ChatGreet] 主动打招呼调度协程已停止")
                return
            except Exception as e:
                logging.warning(f"[ChatGreet] 主动打招呼巡检异常: {e}")

    async def _handle_chat_message(
        self,
        content: str,
        sender_openid: str,
        msg_id: str,
        group_id: str = "",
        is_c2c: bool = False,
        sender_nickname: str = "",
        images: list | None = None,
    ):
        """非指令消息在 chat 模式下过滤表情与不可查看占位消息，并在等待窗口内合并多条消息（含多模态图片）后一起转发给聊天模块"""
        if not content or not self.data_mgr.is_system_active():
            return

        # 过滤 QQ 表情标签与“暂不能查看该消息内容”占位消息
        clean_content = strip_qq_faces(content)
        if not clean_content or is_unviewable_message(clean_content):
            logging.info(
                f"[ChatMode] 忽略纯表情或不可查看消息 | is_c2c={is_c2c} | user={sender_openid} | group={group_id}"
            )
            return

        chat_sys = getattr(self.more_cmd_sys, "chat_sys", None)
        if not chat_sys:
            return

        if not chat_sys.is_chat_active(
            sender_openid, group_id=group_id, is_c2c=is_c2c
        ):
            return

        skey = chat_sys.get_session_key(sender_openid, group_id, is_c2c)
        now_ts = time.time()
        buf = self._chat_buffers.get(skey)
        msg_item = {
            "sender_openid": sender_openid,
            "sender_nickname": sender_nickname,
            "text": clean_content,
        }
        if images:
            msg_item["images"] = list(images)
        if buf:
            old_task = buf.get("task")
            if old_task and not old_task.done():
                old_task.cancel()
            gap = now_ts - float(buf.get("last_ts", now_ts))
            buf["messages"].append(msg_item)
            buf["sender_openid"] = sender_openid
            buf["group_id"] = group_id
            buf["msg_id"] = msg_id
            buf["is_c2c"] = is_c2c
            buf["last_ts"] = now_ts
            logging.info(
                f"[ChatDebounce] 距上条消息 {gap:.2f}s (<= {self.chat_debounce_seconds}s)，继续合并等待 | session={skey} | buffered={len(buf['messages'])}"
            )
        else:
            buf = {
                "messages": [msg_item],
                "sender_openid": sender_openid,
                "group_id": group_id,
                "msg_id": msg_id,
                "is_c2c": is_c2c,
                "last_ts": now_ts,
                "task": None,
            }
            self._chat_buffers[skey] = buf
            logging.info(
                f"[ChatDebounce] 收到首条聊天消息，启动 {self.chat_debounce_seconds}s 等待窗口 | session={skey}"
            )

        buf["task"] = asyncio.create_task(
            self._flush_chat_buffer_after_delay(skey, self.chat_debounce_seconds)
        )

    # =========================================================================
    # 5.5 消息去重、附件/卡片/引用解析与 Chat 模式图片 OCR 静默入库
    # =========================================================================
    @staticmethod
    def _parse_message_scene_ext(message) -> dict:
        """解析 message_scene.ext 中的 key=value 列表（msg_idx, ref_msg_idx, auth_token 等）"""
        result = {}
        scene = getattr(message, "message_scene", None)
        if isinstance(scene, dict):
            ext_list = scene.get("ext") or []
        else:
            ext_list = getattr(scene, "ext", None) or []
        for item in ext_list:
            if isinstance(item, str) and "=" in item:
                k, v = item.split("=", 1)
                result[k.strip()] = v.strip()
        return result

    def _is_duplicate_message(self, message) -> bool:
        """结合 msg_id、msg_seq 与 message_scene.ext.msg_idx 进行事件去重"""
        msg_id = str(getattr(message, "id", "") or "").strip()
        if not msg_id:
            return False

        msg_seq = getattr(message, "msg_seq", None)
        scene_ext = self._parse_message_scene_ext(message)
        msg_idx = scene_ext.get("msg_idx", "")
        dedup_key = (msg_id, str(msg_seq) if msg_seq is not None else "", msg_idx)

        now_ts = time.time()
        # 清理过期条目
        while self._seen_msg_keys:
            oldest_key, oldest_ts = next(iter(self._seen_msg_keys.items()))
            if now_ts - oldest_ts > self._seen_msg_ttl or len(self._seen_msg_keys) >= self._seen_msg_max_size:
                self._seen_msg_keys.popitem(last=False)
            else:
                break

        if dedup_key in self._seen_msg_keys:
            logging.info(f"[MsgDedup] 检测到重复推送消息，已忽略 | key={dedup_key}")
            return True

        self._seen_msg_keys[dedup_key] = now_ts
        return False

    @staticmethod
    def _normalize_attachment(att) -> dict:
        """兼容 dict 与 botpy _Attachments 对象，统一抽取 MessageAttachment 字段"""
        if isinstance(att, dict):
            return {
                "url": str(att.get("url") or "").strip(),
                "filename": str(att.get("filename") or "").strip(),
                "width": att.get("width"),
                "height": att.get("height"),
                "size": att.get("size"),
                "content_type": str(att.get("content_type") or "").strip().lower(),
                "voice_wav_url": str(att.get("voice_wav_url") or "").strip(),
                "asr_refer_text": str(att.get("asr_refer_text") or "").strip(),
            }
        return {
            "url": str(getattr(att, "url", "") or "").strip(),
            "filename": str(getattr(att, "filename", "") or "").strip(),
            "width": getattr(att, "width", None),
            "height": getattr(att, "height", None),
            "size": getattr(att, "size", None),
            "content_type": str(getattr(att, "content_type", "") or "").strip().lower(),
            "voice_wav_url": str(getattr(att, "voice_wav_url", "") or "").strip(),
            "asr_refer_text": str(getattr(att, "asr_refer_text", "") or "").strip(),
        }

    @staticmethod
    def _format_ark_summary(ark_data: dict) -> str:
        """提取 ARK 结构化卡片摘要文本"""
        if not isinstance(ark_data, dict) or not ark_data:
            return ""
        ark_name = str(ark_data.get("ark_name") or ark_data.get("ark_type") or "卡片").strip()
        prompt = str(ark_data.get("prompt") or "").strip()
        fields = ark_data.get("fields") if isinstance(ark_data.get("fields"), dict) else {}
        title = str(fields.get("title") or "").strip()
        desc = str(fields.get("desc") or "").strip()
        source = str(fields.get("source") or "").strip()

        parts = []
        if title:
            parts.append(title)
        if desc and desc != title:
            parts.append(desc)
        if not parts and prompt:
            parts.append(prompt)
        if source:
            parts.append(f"来源:{source}")
        detail = " | ".join(parts)
        return f"[卡片:{ark_name}] {detail}".strip() if detail else f"[卡片:{ark_name}]"

    @classmethod
    def _collect_msg_elements(cls, elements: list, depth: int = 0) -> list[dict]:
        """递归提取 msg_elements（如 message_type=103 引用消息）中的文本、摘要与 msg_idx"""
        if not isinstance(elements, list) or depth > 4:
            return []
        collected = []
        for elem in elements:
            if not isinstance(elem, dict):
                continue
            elem_idx = str(elem.get("msg_idx") or "").strip()
            elem_parts = []
            elem_content = strip_qq_faces(str(elem.get("content") or ""))
            if elem_content and not is_unviewable_message(elem_content):
                elem_parts.append(elem_content)
            elem_ark = cls._format_ark_summary(elem.get("ark_data") or {})
            if elem_ark:
                elem_parts.append(elem_ark)
            elem_atts = elem.get("attachments") or []
            for raw_att in elem_atts:
                att = cls._normalize_attachment(raw_att)
                if att["asr_refer_text"]:
                    elem_parts.append(f"[语音:{att['asr_refer_text']}]")
                elif att["content_type"].startswith("image/"):
                    elem_parts.append(f"[图片:{att['filename'] or 'image'}]")
                elif att["filename"]:
                    elem_parts.append(f"[附件:{att['filename']}]")
            if elem_parts:
                collected.append({"msg_idx": elem_idx, "text": " ".join(elem_parts)})
            nested = elem.get("msg_elements") or []
            if nested:
                collected.extend(cls._collect_msg_elements(nested, depth + 1))
        return collected

    @staticmethod
    def _extract_author_nickname(message, is_c2c: bool = False) -> str:
        """从事件 author 中提取用户昵称（群聊优先 member_nickname，其次 username；私聊优先 username）"""
        raw_author = getattr(message, "raw_author", None)
        author = getattr(message, "author", None)

        def _get_field(name: str) -> str:
            val = ""
            if isinstance(raw_author, dict):
                val = str(raw_author.get(name) or "").strip()
            if not val and author is not None:
                val = str(getattr(author, name, "") or "").strip()
            return val

        if is_c2c:
            return _get_field("username") or _get_field("member_nickname")
        return _get_field("member_nickname") or _get_field("username")

    def _record_bot_reply_text(self, target_id: str, text: str) -> None:
        """记录机器人最近发送的回复文本，用于辅助判断引用消息是否出自机器人"""
        if not target_id or not text:
            return
        bucket = self._recent_bot_replies.setdefault(str(target_id), [])
        bucket.append(text.strip())
        if len(bucket) > 30:
            self._recent_bot_replies[str(target_id)] = bucket[-30:]

    def _cache_msg_idx(
        self,
        msg_idx: str,
        sender_id: str,
        sender_name: str,
        content: str,
        is_bot: bool = False,
    ) -> None:
        """缓存 msg_idx -> 发送者信息，供后续引用消息精准定位原发送者"""
        if not msg_idx:
            return
        while len(self._msg_idx_cache) >= self._msg_idx_cache_max:
            self._msg_idx_cache.popitem(last=False)
        self._msg_idx_cache[msg_idx] = {
            "sender_id": sender_id,
            "sender_name": sender_name,
            "content": content,
            "is_bot": is_bot,
        }

    def _parse_mentions_and_rewrite_content(
        self, message, content: str, group_id: str = ""
    ) -> dict:
        """解析群聊 mentions（支持 GroupMentionsUser 全字段），替换 <@openid>/<@all> 为可读昵称并识别是否 @ 机器人"""
        raw_mentions = getattr(message, "raw_mentions", None)
        if not raw_mentions:
            raw_mentions = getattr(message, "mentions", None) or []

        rewritten = content
        mentioned_bot = False
        mentioned_all = False
        mentioned_others = []

        if re.search(r"<@all>", rewritten, flags=re.IGNORECASE):
            mentioned_all = True
            rewritten = re.sub(r"<@all>", "@全体成员", rewritten, flags=re.IGNORECASE)

        for m in raw_mentions:
            if isinstance(m, dict):
                uid = str(m.get("member_openid") or m.get("id") or "").strip()
                nick = str(m.get("member_nickname") or m.get("username") or "").strip()
                is_you = bool(m.get("is_you", False))
                scope = str(m.get("scope") or "").strip().lower()
            else:
                uid = str(getattr(m, "member_openid", None) or getattr(m, "id", None) or "").strip()
                nick = str(getattr(m, "member_nickname", None) or getattr(m, "username", None) or "").strip()
                is_you = bool(getattr(m, "is_you", False))
                scope = str(getattr(m, "scope", "") or "").strip().lower()

            if scope == "all":
                mentioned_all = True
                continue

            uid_upper = uid.upper()
            if uid_upper and nick and not is_you:
                try:
                    if not self.data_mgr.get_nickname(uid_upper, is_group=False):
                        self.data_mgr.set_user_info(uid_upper, {"nickname": nick})
                except Exception:
                    pass

            if is_you:
                mentioned_bot = True
                replace_label = "@你(机器人)"
            else:
                fallback_nick = ""
                if not nick and uid_upper:
                    try:
                        fallback_nick = self.data_mgr.get_nickname(uid_upper, is_group=False) or ""
                    except Exception:
                        fallback_nick = ""
                display = nick or fallback_nick or (f"群友{uid_upper[-4:]}" if uid_upper else "某群友")
                if display not in mentioned_others:
                    mentioned_others.append(display)
                replace_label = f"@{display}"

            if uid:
                rewritten = re.sub(
                    rf"<@{re.escape(uid)}>",
                    replace_label,
                    rewritten,
                    flags=re.IGNORECASE,
                )

        return {
            "rewritten_content": rewritten.strip(),
            "mentioned_bot": mentioned_bot,
            "mentioned_all": mentioned_all,
            "mentioned_others": mentioned_others,
        }

    def _build_quote_context(
        self, extras: dict, target_id: str, is_c2c: bool = False
    ) -> str:
        """构造强调引用来源与说话对象的上下文前缀，避免模型误以为引用他人的话是在对自己说"""
        quote_summary = extras.get("quote_summary") or ""
        if not quote_summary:
            return ""

        ref_idx = extras.get("ref_msg_idx") or ""
        ref_info = self._msg_idx_cache.get(ref_idx) if ref_idx else None

        # 若缓存未命中，尝试与机器人最近发出的回复比对
        is_ref_bot = False
        ref_sender_name = ""
        if ref_info:
            is_ref_bot = bool(ref_info.get("is_bot", False))
            ref_sender_name = ref_info.get("sender_name") or ""
        elif target_id:
            recent_bot = self._recent_bot_replies.get(str(target_id), [])
            if any(quote_summary in r or r in quote_summary for r in recent_bot if r):
                is_ref_bot = True

        if is_c2c:
            if is_ref_bot:
                return f"【引用了你之前说的话】: 「{quote_summary}」"
            return f"【引用了历史消息】: 「{quote_summary}」"

        if is_ref_bot:
            return f"【引用了你(机器人)之前说的话】: 「{quote_summary}」"
        if ref_sender_name:
            return (
                f"【引用了群友「{ref_sender_name}」的消息（注意：这是在回复「{ref_sender_name}」，并非直接对你说话）】: "
                f"「{quote_summary}」"
            )
        return (
            f"【引用了群内历史消息（注意结合引用内容判断说话对象，不要误以为是对你说话）】: "
            f"「{quote_summary}」"
        )

    def _extract_message_extras(self, message) -> dict:
        """读取消息中的附件(attachments)、结构化卡片(ark_data)及引用元素(msg_elements)"""
        raw_atts = getattr(message, "raw_attachments", None)
        if not raw_atts:
            raw_atts = getattr(message, "attachments", None) or []

        images = []
        voices = []
        videos = []
        files = []
        summary_parts = []

        img_exts = (".png", ".jpg", ".jpeg", ".gif", ".bmp", ".webp")
        for item in raw_atts:
            att = self._normalize_attachment(item)
            ctype = att["content_type"]
            fname_lower = att["filename"].lower()

            if ctype.startswith("image/") or (not ctype and fname_lower.endswith(img_exts)):
                images.append(att)
                label = att["filename"] or "image"
                summary_parts.append(f"[图片:{label}]")
            elif ctype == "voice" or att["voice_wav_url"] or att["asr_refer_text"]:
                voices.append(att)
                if att["asr_refer_text"]:
                    summary_parts.append(f"[语音识别:{att['asr_refer_text']}]")
                else:
                    summary_parts.append("[语音]")
            elif ctype.startswith("video/"):
                videos.append(att)
                summary_parts.append(f"[视频:{att['filename'] or 'video'}]")
            elif att["url"] or att["filename"] or ctype:
                files.append(att)
                summary_parts.append(f"[文件:{att['filename'] or ctype or 'file'}]")

        ark_data = getattr(message, "ark_data", None) or {}
        ark_summary = self._format_ark_summary(ark_data)
        if ark_summary:
            summary_parts.append(ark_summary)

        scene_ext = self._parse_message_scene_ext(message)
        msg_elements = getattr(message, "msg_elements", None) or []
        quote_entries = self._collect_msg_elements(msg_elements)
        quote_items = [e["text"] for e in quote_entries if e.get("text")]
        quote_summary = " / ".join(quote_items)
        ref_msg_idx = scene_ext.get("ref_msg_idx", "")
        if not ref_msg_idx:
            for e in quote_entries:
                if e.get("msg_idx"):
                    ref_msg_idx = e["msg_idx"]
                    break
        if quote_summary:
            summary_parts.append(f"[引用消息:{quote_summary}]")

        return {
            "message_type": getattr(message, "message_type", 0),
            "scene_ext": scene_ext,
            "msg_idx": scene_ext.get("msg_idx", ""),
            "ref_msg_idx": ref_msg_idx,
            "images": images,
            "voices": voices,
            "videos": videos,
            "files": files,
            "ark_summary": ark_summary,
            "quote_summary": quote_summary,
            "summary_text": " ".join(summary_parts).strip(),
        }

    async def _process_chat_images(
        self,
        extras: dict,
        sender_openid: str,
        group_id: str = "",
        is_c2c: bool = False,
    ) -> tuple[str, list]:
        """在 chat 模式下处理图片附件：开启识图时下载并缓存图片供多模态模型直接查看；关闭或下载失败时仍保留图片占位记录纳入上下文"""
        images = extras.get("images") or []
        if not images or not self.data_mgr.is_system_active():
            return "", []

        chat_sys = getattr(self.more_cmd_sys, "chat_sys", None)
        if not chat_sys:
            return "", []

        if not chat_sys.is_chat_active(sender_openid, group_id=group_id, is_c2c=is_c2c):
            return "", []

        img_count = len(images)
        img_label = "一张图片" if img_count == 1 else f"{img_count} 张图片"

        if not chat_sys.is_image_ocr_enabled():
            logging.info(
                f"[ChatVision] OP 图像识别开关已关闭，不传图片字节但保留占位记录 | count={img_count} | is_c2c={is_c2c} | user={sender_openid} | group={group_id}"
            )
            return f"[发送了{img_label}]", []

        logging.info(
            f"[ChatVision] 开始下载图片供多模态模型直接输入 | count={img_count} | is_c2c={is_c2c} | user={sender_openid} | group={group_id}"
        )
        saved_imgs = await asyncio.to_thread(
            chat_sys.download_and_cache_images,
            images,
            sender_openid,
            group_id,
            is_c2c,
        )
        if not saved_imgs:
            logging.info("[ChatVision] 图片下载失败或无有效 URL，保留图片占位记录纳入上下文")
            return f"[发送了{img_label}]", []

        return f"[发送了{img_label}]", saved_imgs

    async def _process_chat_image_ocr(
        self,
        extras: dict,
        sender_openid: str,
        group_id: str = "",
        is_c2c: bool = False,
    ) -> str:
        """向后兼容封装：返回图片上下文说明文本"""
        note, _ = await self._process_chat_images(
            extras, sender_openid, group_id=group_id, is_c2c=is_c2c
        )
        return note

    # =========================================================================
    # 6. 事件接收与回调处理 (群消息 & 私聊消息)
    # =========================================================================
    async def _handle_group_msg(self, message: GroupMessage, event_name: str):
        if self._is_duplicate_message(message):
            return

        content = (getattr(message, "content", "") or "").strip()
        group_id = getattr(message, "group_openid", "") or ""
        msg_id = getattr(message, "id", "") or ""
        author = getattr(message, "author", None)
        sender_openid = (
            getattr(author, "member_openid", "未知用户") if author else "未知用户"
        )
        sender_openid = str(sender_openid).upper()
        sender_nick = self._extract_author_nickname(message, is_c2c=False)
        extras = self._extract_message_extras(message)

        self.stats_total_messages += 1
        self.stats_received_messages += 1
        if group_id:
            self.active_groups.add(group_id)

        nick_log = f"({sender_nick})" if sender_nick else ""
        extra_log = f" | 附件/扩展: {extras['summary_text']}" if extras["summary_text"] else ""
        logging.info(
            f"[{event_name}] 群消息 | 群ID: {group_id} | 发送者: {sender_openid}{nick_log} |"
            f" 内容: {content}{extra_log}"
        )

        # 回避“暂不能查看该消息内容”等占位消息：不加入聊天记录，不触发聊天
        unviewable = is_unviewable_message(content)
        if unviewable and not extras["images"] and not extras["voices"] and not extras["ark_summary"]:
            logging.info(
                f"[Filter] 忽略群聊不可查看占位消息，不加入聊天记录 | group={group_id} | user={sender_openid}"
            )
            self.save_bot_stats()
            return

        # 若存在实时群昵称且尚未保存过昵称，则同步写入 userinfo
        save_nick = None
        if sender_nick:
            try:
                if not self.data_mgr.get_nickname(sender_openid, is_group=False):
                    save_nick = sender_nick
            except Exception:
                save_nick = sender_nick

        # 缓存当前消息的 msg_idx -> 发送者，用于后续引用消息归属识别
        effective_text_for_cache = "" if unviewable else strip_qq_faces(content)
        if extras.get("msg_idx") and (effective_text_for_cache or extras["summary_text"]):
            self._cache_msg_idx(
                msg_idx=extras["msg_idx"],
                sender_id=sender_openid,
                sender_name=sender_nick or f"群友{sender_openid[-4:]}",
                content=effective_text_for_cache or extras["summary_text"],
                is_bot=False,
            )

        # 自动记录接收到的群聊消息（过滤纯 QQ 表情与“暂不能查看该消息内容”，保留附件摘要）
        cleaned_record = "" if unviewable else strip_qq_faces(content)
        record_parts = [p for p in (cleaned_record, extras["summary_text"]) if p]
        if record_parts:
            self.data_mgr.append_group_message(
                group_id=group_id,
                user_id=sender_openid,
                content=" ".join(record_parts),
                user_nickname=save_nick,
                role="user",
            )

        # 指令解析前处理：移除开头 @机器人 前缀
        cmd_content = "" if unviewable else content
        if cmd_content.startswith(TARGET_BOT_PREFIX):
            cmd_content = cmd_content[len(TARGET_BOT_PREFIX) :].strip()

        # 校验并归一化指令前缀，支持 #、/、/# 开头
        if cmd_content.startswith("/#"):
            cmd_content = "#" + cmd_content[2:].lstrip("#").strip()
        elif cmd_content.startswith(("#", "/")):
            cmd_content = "#" + cmd_content[1:].lstrip("#").strip()

        if cmd_content.startswith("#"):
            self.stats_processed_count += 1
            reply_result = await self.process_command(
                cmd_content, sender_openid, message, group_id, is_c2c=False
            )
            if reply_result is not None:
                try:
                    # 如果 process_command 返回的是字符串或者字典，统一正确发送 (如果是字符串，自动以 Markdown 格式 msg_type=2 发送以支持 ###、** 等元素)
                    if isinstance(reply_result, dict):
                        await self.send_reply(reply_result, group_id, msg_id, is_c2c=False)
                    else:
                        reply_text = str(reply_result)
                        if reply_text:
                            # 默认以 Markdown (msg_type=2) 发送，避免诸如 ###、---、** 等 Markdown 元素被过滤成纯文本或截断
                            await self.send_group_markdown_by_content(
                                group_openid=group_id,
                                content=reply_text,
                                msg_id=msg_id
                            )
                            self._record_bot_reply_text(group_id, reply_text)
                            # 自动记录机器人的文本回复
                            self.data_mgr.append_group_message(
                                group_id=group_id, user_id="BOT", content=reply_text, role="assistant"
                            )
                except Exception as e:
                    logging.error(f"指令回复失败: {e}")
        else:
            img_note, saved_imgs = await self._process_chat_images(
                extras, sender_openid, group_id=group_id, is_c2c=False
            )
            if img_note:
                self.data_mgr.append_group_message(
                    group_id=group_id, user_id=sender_openid, content=img_note, role="user"
                )

            raw_chat_text = "" if unviewable else content
            mention_info = self._parse_mentions_and_rewrite_content(
                message, raw_chat_text, group_id=group_id
            )
            rewritten_text = mention_info["rewritten_content"]
            clean_chat_text = strip_qq_faces(rewritten_text)

            if clean_chat_text and not is_unviewable_message(clean_chat_text):
                payload_parts = []
                quote_ctx = self._build_quote_context(extras, group_id, is_c2c=False)
                if quote_ctx:
                    payload_parts.append(quote_ctx)

                # 明确标注本条群聊消息的 @ 对象，防止模型把对别人说的话当成对自己说
                if mention_info["mentioned_others"] and not mention_info["mentioned_bot"]:
                    others_str = "、".join(mention_info["mentioned_others"])
                    payload_parts.append(
                        f"（提示：本条消息 @ 了群友「{others_str}」，并未 @ 你）"
                    )
                elif mention_info["mentioned_bot"]:
                    payload_parts.append("（提示：本条消息明确 @ 了你）")

                payload_parts.append(rewritten_text)
                if img_note:
                    payload_parts.append(img_note)

                chat_payload = "\n".join(payload_parts)
                await self._handle_chat_message(
                    chat_payload,
                    sender_openid,
                    msg_id,
                    group_id=group_id,
                    is_c2c=False,
                    sender_nickname=sender_nick,
                    images=saved_imgs,
                )
            elif img_note:
                # 纯图片消息：不直接唤起回复，静默缓存图片并加载到 chat 聊天记录中，供后续对话直接多模态查看
                chat_sys = getattr(self.more_cmd_sys, "chat_sys", None)
                if chat_sys:
                    await asyncio.to_thread(
                        chat_sys.append_passive_history,
                        img_note,
                        sender_openid,
                        group_id,
                        False,
                        sender_nick,
                        saved_imgs,
                    )
        self.save_bot_stats()

    async def _handle_c2c_msg(self, message: C2CMessage, event_name: str):
        if self._is_duplicate_message(message):
            return

        content = (getattr(message, "content", "") or "").strip()
        msg_id = getattr(message, "id", "") or ""
        author = getattr(message, "author", None)
        sender_openid = (
            getattr(author, "user_openid", "未知用户") if author else "未知用户"
        )
        sender_openid = str(sender_openid).upper()
        sender_nick = self._extract_author_nickname(message, is_c2c=True)
        extras = self._extract_message_extras(message)

        self.stats_total_messages += 1
        self.stats_received_messages += 1

        nick_log = f"({sender_nick})" if sender_nick else ""
        extra_log = f" | 附件/扩展: {extras['summary_text']}" if extras["summary_text"] else ""
        logging.info(
            f"[{event_name}] 单聊消息 | 发送者: {sender_openid}{nick_log} | 内容: {content}{extra_log}"
        )

        # 回避“暂不能查看该消息内容”等占位消息：不加入聊天记录，不触发聊天
        unviewable = is_unviewable_message(content)
        if unviewable and not extras["images"] and not extras["voices"] and not extras["ark_summary"]:
            logging.info(
                f"[Filter] 忽略单聊不可查看占位消息，不加入聊天记录 | user={sender_openid}"
            )
            self.save_bot_stats()
            return

        save_nick = None
        if sender_nick:
            try:
                if not self.data_mgr.get_nickname(sender_openid, is_group=False):
                    save_nick = sender_nick
            except Exception:
                save_nick = sender_nick

        effective_text_for_cache = "" if unviewable else strip_qq_faces(content)
        if extras.get("msg_idx") and (effective_text_for_cache or extras["summary_text"]):
            self._cache_msg_idx(
                msg_idx=extras["msg_idx"],
                sender_id=sender_openid,
                sender_name=sender_nick or sender_openid[-4:],
                content=effective_text_for_cache or extras["summary_text"],
                is_bot=False,
            )

        # 自动记录接收到的私聊消息（过滤纯 QQ 表情与“暂不能查看该消息内容”，保留附件摘要）
        cleaned_record = "" if unviewable else strip_qq_faces(content)
        record_parts = [p for p in (cleaned_record, extras["summary_text"]) if p]
        if record_parts:
            self.data_mgr.append_c2c_message(
                user_id=sender_openid,
                content=" ".join(record_parts),
                user_nickname=save_nick,
                role="user",
            )

        # 校验并归一化指令前缀，支持 #、/、/# 开头
        cmd_content = "" if unviewable else content
        if cmd_content.startswith("/#"):
            cmd_content = "#" + cmd_content[2:].lstrip("#").strip()
        elif cmd_content.startswith(("#", "/")):
            cmd_content = "#" + cmd_content[1:].lstrip("#").strip()

        if cmd_content.startswith("#"):
            self.stats_processed_count += 1
            reply_result = await self.process_command(
                cmd_content, sender_openid, message, "", is_c2c=True
            )
            if reply_result is not None:
                try:
                    if isinstance(reply_result, dict):
                        await self.send_reply(reply_result, sender_openid, msg_id, is_c2c=True)
                    else:
                        reply_text = str(reply_result)
                        if reply_text:
                            # 默认以 Markdown (msg_type=2) 发送单聊消息，避免诸如 ###、---、** 等 Markdown 元素被过滤成纯文本或截断
                            await self.send_c2c_markdown_by_content(
                                user_openid=sender_openid,
                                content=reply_text,
                                msg_id=msg_id
                            )
                            self._record_bot_reply_text(sender_openid, reply_text)
                            # 自动记录机器人的文本回复
                            self.data_mgr.append_c2c_message(
                                user_id=sender_openid, content=reply_text, role="assistant"
                            )
                except Exception as e:
                    logging.error(f"单聊指令回复失败: {e}")
        else:
            img_note, saved_imgs = await self._process_chat_images(
                extras, sender_openid, group_id="", is_c2c=True
            )
            if img_note:
                self.data_mgr.append_c2c_message(
                    user_id=sender_openid, content=img_note, role="user"
                )

            clean_chat_text = "" if unviewable else strip_qq_faces(content)
            if clean_chat_text and not is_unviewable_message(clean_chat_text):
                payload_parts = []
                quote_ctx = self._build_quote_context(extras, sender_openid, is_c2c=True)
                if quote_ctx:
                    payload_parts.append(quote_ctx)
                payload_parts.append(content)
                if img_note:
                    payload_parts.append(img_note)
                chat_payload = "\n".join(payload_parts)
                await self._handle_chat_message(
                    chat_payload,
                    sender_openid,
                    msg_id,
                    group_id="",
                    is_c2c=True,
                    sender_nickname=sender_nick,
                    images=saved_imgs,
                )
            elif img_note:
                # 纯图片消息：不直接唤起回复，静默缓存图片并加载到 chat 聊天记录中，供后续对话直接多模态查看
                chat_sys = getattr(self.more_cmd_sys, "chat_sys", None)
                if chat_sys:
                    await asyncio.to_thread(
                        chat_sys.append_passive_history,
                        img_note,
                        sender_openid,
                        "",
                        True,
                        sender_nick,
                        saved_imgs,
                    )
        self.save_bot_stats()

    async def on_c2c_message_create(self, message: C2CMessage):
        await self._handle_c2c_msg(message, "on_c2c_message_create")

    async def on_group_at_message_create(self, message: GroupMessage):
        await self._handle_group_msg(message, "on_group_at_message_create")

    async def on_group_message_create(self, message: GroupMessage):
        await self._handle_group_msg(message, "on_group_message_create")


# =========================================================================
# 程序入口
# =========================================================================
if __name__ == "__main__":
    intents = botpy.Intents(public_messages=True, direct_message=True)
    loop = asyncio.new_event_loop()
    asyncio.set_event_loop(loop)

    client = MyClient(intents=intents)
    client.run(appid=APP_ID, secret=APP_SECRET)