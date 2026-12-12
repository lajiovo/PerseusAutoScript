import asyncio
import base64
from collections import OrderedDict
import os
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
from chat import strip_qq_faces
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
        # 5秒合并发送防抖缓冲区（按 session_key 独立管理）
        self._chat_buffers = {}
        self.chat_debounce_seconds = 2.0
        # 消息去重缓存（结合 msg_id + msg_seq + message_scene.ext.msg_idx）
        self._seen_msg_keys = OrderedDict()
        self._seen_msg_max_size = 1000
        self._seen_msg_ttl = 300.0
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
            if is_c2c:
                await self.send_c2c_markdown_by_content(
                    user_openid=target_id,
                    content=reply_content,
                    msg_id=msg_id,
                    keyboard=res.get("keyboard"),
                    msg_seq=msg_seq,
                )
            else:
                await self.send_group_markdown_by_content(
                    group_openid=target_id,
                    content=reply_content,
                    msg_id=msg_id,
                    keyboard=res.get("keyboard"),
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

            if is_c2c:
                await self.send_c2c_text(
                    user_openid=sender_openid,
                    content=reply_text,
                    msg_id=msg_id,
                )
                self.data_mgr.append_c2c_message(
                    user_id=sender_openid, content=reply_text, role="assistant"
                )
            else:
                await self.send_group_text(
                    group_openid=group_id,
                    content=reply_text,
                    msg_id=msg_id,
                )
                self.data_mgr.append_group_message(
                    group_id=group_id, user_id="BOT", content=reply_text, role="assistant"
                )
            self.save_bot_stats()
        except Exception as e:
            logging.error(f"[ChatDebounce] Chat 模式消息回复失败 (session={skey}): {e}")

    async def _handle_chat_message(
        self,
        content: str,
        sender_openid: str,
        msg_id: str,
        group_id: str = "",
        is_c2c: bool = False,
    ):
        """非指令消息在 chat 模式下过滤表情，并在 5s 内合并多条消息后一起转发给聊天模块"""
        if not content or not self.data_mgr.is_system_active():
            return

        # 过滤 QQ 表情标签（如 <faceType=3,...>），纯表情不加入聊天记录也不触发回复
        clean_content = strip_qq_faces(content)
        if not clean_content:
            logging.info(
                f"[ChatMode] 忽略纯表情消息 | is_c2c={is_c2c} | user={sender_openid} | group={group_id}"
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
        if buf:
            old_task = buf.get("task")
            if old_task and not old_task.done():
                old_task.cancel()
            gap = now_ts - float(buf.get("last_ts", now_ts))
            buf["messages"].append({"sender_openid": sender_openid, "text": clean_content})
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
                "messages": [{"sender_openid": sender_openid, "text": clean_content}],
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
    def _collect_msg_elements(cls, elements: list, depth: int = 0) -> list[str]:
        """递归提取 msg_elements（如 message_type=103 引用消息）中的文本与摘要"""
        if not isinstance(elements, list) or depth > 4:
            return []
        collected = []
        for elem in elements:
            if not isinstance(elem, dict):
                continue
            elem_content = strip_qq_faces(str(elem.get("content") or ""))
            if elem_content:
                collected.append(elem_content)
            elem_ark = cls._format_ark_summary(elem.get("ark_data") or {})
            if elem_ark:
                collected.append(elem_ark)
            elem_atts = elem.get("attachments") or []
            for raw_att in elem_atts:
                att = cls._normalize_attachment(raw_att)
                if att["asr_refer_text"]:
                    collected.append(f"[语音:{att['asr_refer_text']}]")
                elif att["content_type"].startswith("image/"):
                    collected.append(f"[图片:{att['filename'] or 'image'}]")
                elif att["filename"]:
                    collected.append(f"[附件:{att['filename']}]")
            nested = elem.get("msg_elements") or []
            if nested:
                collected.extend(cls._collect_msg_elements(nested, depth + 1))
        return collected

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

        msg_elements = getattr(message, "msg_elements", None) or []
        quote_items = self._collect_msg_elements(msg_elements)
        quote_summary = " / ".join(quote_items)
        if quote_summary:
            summary_parts.append(f"[引用消息:{quote_summary}]")

        return {
            "message_type": getattr(message, "message_type", 0),
            "scene_ext": self._parse_message_scene_ext(message),
            "images": images,
            "voices": voices,
            "videos": videos,
            "files": files,
            "ark_summary": ark_summary,
            "quote_summary": quote_summary,
            "summary_text": " ".join(summary_parts).strip(),
        }

    async def _process_chat_image_ocr(
        self,
        extras: dict,
        sender_openid: str,
        group_id: str = "",
        is_c2c: bool = False,
    ) -> str:
        """在 chat 模式下且 OP 开启图像识别开关时，对图片附件执行 OCR 并返回去乱码后的文本"""
        images = extras.get("images") or []
        if not images or not self.data_mgr.is_system_active():
            return ""

        chat_sys = getattr(self.more_cmd_sys, "chat_sys", None)
        if not chat_sys:
            return ""

        if not chat_sys.is_chat_active(sender_openid, group_id=group_id, is_c2c=is_c2c):
            return ""

        if not chat_sys.is_image_ocr_enabled():
            logging.info(
                f"[ChatOCR] OP 图像识别开关已关闭，跳过图片 OCR | is_c2c={is_c2c} | user={sender_openid} | group={group_id}"
            )
            return ""

        image_urls = [img["url"] for img in images if img.get("url")]
        if not image_urls:
            return ""

        logging.info(
            f"[ChatOCR] 开始识别聊天图片文字 | count={len(image_urls)} | is_c2c={is_c2c} | user={sender_openid} | group={group_id}"
        )
        ocr_text = await asyncio.to_thread(chat_sys.ocr_image_urls, image_urls)
        if not ocr_text:
            logging.info("[ChatOCR] 图片未识别到有效文字（或已作为乱码过滤）")
            return ""

        return f"[图片识别文字]: {ocr_text}"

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
        extras = self._extract_message_extras(message)

        self.stats_total_messages += 1
        self.stats_received_messages += 1
        if group_id:
            self.active_groups.add(group_id)

        extra_log = f" | 附件/扩展: {extras['summary_text']}" if extras["summary_text"] else ""
        logging.info(
            f"[{event_name}] 群消息 | 群ID: {group_id} | 发送者: {sender_openid} |"
            f" 内容: {content}{extra_log}"
        )

        # 自动记录接收到的群聊消息（过滤纯 QQ 表情，保留附件摘要）
        cleaned_record = strip_qq_faces(content)
        record_parts = [p for p in (cleaned_record, extras["summary_text"]) if p]
        if record_parts:
            self.data_mgr.append_group_message(
                group_id=group_id,
                user_id=sender_openid,
                content=" ".join(record_parts),
                role="user",
            )

        # 如果消息开头为 TARGET_BOT_PREFIX，移除 @ 后自动去除开头的多余空格
        if content.startswith(TARGET_BOT_PREFIX):
            content = content[len(TARGET_BOT_PREFIX) :].strip()

        # 校验并归一化指令前缀，支持 #、/、/# 开头
        if content.startswith("/#"):
            content = "#" + content[2:].lstrip("#").strip()
        elif content.startswith(("#", "/")):
            content = "#" + content[1:].lstrip("#").strip()

        if content.startswith("#"):
            self.stats_processed_count += 1
            reply_result = await self.process_command(
                content, sender_openid, message, group_id, is_c2c=False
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
                            # 自动记录机器人的文本回复
                            self.data_mgr.append_group_message(
                                group_id=group_id, user_id="BOT", content=reply_text, role="assistant"
                            )
                except Exception as e:
                    logging.error(f"指令回复失败: {e}")
        else:
            ocr_block = await self._process_chat_image_ocr(
                extras, sender_openid, group_id=group_id, is_c2c=False
            )
            if ocr_block:
                self.data_mgr.append_group_message(
                    group_id=group_id, user_id=sender_openid, content=ocr_block, role="user"
                )

            clean_chat_text = strip_qq_faces(content)
            if clean_chat_text:
                chat_payload = content
                if extras["quote_summary"]:
                    chat_payload = f"[引用消息: {extras['quote_summary']}]\n{chat_payload}"
                if ocr_block:
                    chat_payload = f"{chat_payload}\n{ocr_block}"
                await self._handle_chat_message(
                    chat_payload, sender_openid, msg_id, group_id=group_id, is_c2c=False
                )
            elif ocr_block:
                # 纯图片消息：不直接唤起回复，静默加载到 chat 聊天记录中
                chat_sys = getattr(self.more_cmd_sys, "chat_sys", None)
                if chat_sys:
                    await asyncio.to_thread(
                        chat_sys.append_passive_history,
                        ocr_block,
                        sender_openid,
                        group_id,
                        False,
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
        extras = self._extract_message_extras(message)

        self.stats_total_messages += 1
        self.stats_received_messages += 1

        extra_log = f" | 附件/扩展: {extras['summary_text']}" if extras["summary_text"] else ""
        logging.info(
            f"[{event_name}] 单聊消息 | 发送者: {sender_openid} | 内容: {content}{extra_log}"
        )

        # 自动记录接收到的私聊消息（过滤纯 QQ 表情，保留附件摘要）
        cleaned_record = strip_qq_faces(content)
        record_parts = [p for p in (cleaned_record, extras["summary_text"]) if p]
        if record_parts:
            self.data_mgr.append_c2c_message(
                user_id=sender_openid,
                content=" ".join(record_parts),
                role="user",
            )

        # 校验并归一化指令前缀，支持 #、/、/# 开头
        if content.startswith("/#"):
            content = "#" + content[2:].lstrip("#").strip()
        elif content.startswith(("#", "/")):
            content = "#" + content[1:].lstrip("#").strip()

        if content.startswith("#"):
            self.stats_processed_count += 1
            reply_result = await self.process_command(
                content, sender_openid, message, "", is_c2c=True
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
                            # 自动记录机器人的文本回复
                            self.data_mgr.append_c2c_message(
                                user_id=sender_openid, content=reply_text, role="assistant"
                            )
                except Exception as e:
                    logging.error(f"单聊指令回复失败: {e}")
        else:
            ocr_block = await self._process_chat_image_ocr(
                extras, sender_openid, group_id="", is_c2c=True
            )
            if ocr_block:
                self.data_mgr.append_c2c_message(
                    user_id=sender_openid, content=ocr_block, role="user"
                )

            clean_chat_text = strip_qq_faces(content)
            if clean_chat_text:
                chat_payload = content
                if extras["quote_summary"]:
                    chat_payload = f"[引用消息: {extras['quote_summary']}]\n{chat_payload}"
                if ocr_block:
                    chat_payload = f"{chat_payload}\n{ocr_block}"
                await self._handle_chat_message(
                    chat_payload, sender_openid, msg_id, group_id="", is_c2c=True
                )
            elif ocr_block:
                # 纯图片消息：不直接唤起回复，静默加载到 chat 聊天记录中
                chat_sys = getattr(self.more_cmd_sys, "chat_sys", None)
                if chat_sys:
                    await asyncio.to_thread(
                        chat_sys.append_passive_history,
                        ocr_block,
                        sender_openid,
                        "",
                        True,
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