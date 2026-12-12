import requests
import json
import os

from config import zGemini
from chat import ChatSystem
from plugin import get_qbot_plugins

class MoreCommandSystem:
    """
    实现对刚才新解析的资源及任务状态内容的数据读取和指令处理（例如通过命令或API查询资源监控与任务状态）。
    """
    def __init__(self, data_mgr=None, chat_sys=None):
        self.data_mgr = data_mgr
        # 默认本地 OnePush 服务端口为 25566，可通过配置调整
        self.api_base_url = "http://127.0.0.1:25566"
        # 聊天系统实例（支持外部共享实例，便于 main.py 非指令消息共用状态）
        self.chat_sys = chat_sys if chat_sys is not None else ChatSystem(self.data_mgr)
        # 加载 QBot 插件列表（包含字典昵称和处理实例）
        self.qbot_plugins = get_qbot_plugins(self.data_mgr)

    def handle_command(
        self,
        cmd: str,
        parts: list,
        sender_openid: str,
        group_id: str = "",
        is_c2c: bool = False,
    ):
        """
        前置指令分发。如果匹配到相关指令（如 ap、ziyuan、task、tasks、监控、状态、ask 等），
        则处理并返回结果（支持字符串或返回带 msg_type 的 dict）。
        如果未匹配到相关指令，则返回 None，由 QBot 继续按原样分发给 game.py。
        """
        # 1. 优先遍历加载的 QBot 插件列表，逐个调用其处理实例判断是否命中并回复
        for p_item in self.qbot_plugins:
            handler = p_item.get("handler")
            try:
                # 兼容支持 handle 方法或直接可调用的实例
                if hasattr(handler, "handle") and callable(handler.handle):
                    res = handler.handle(cmd, parts, sender_openid)
                elif callable(handler):
                    res = handler(cmd, parts, sender_openid)
                else:
                    res = None

                if res is not None:
                    return res
            except Exception as e:
                import zPerseusLogger
                zPerseusLogger.logger.error(f"QBot 插件 [{p_item.get('name')}] 处理指令异常: {e}")

        lower_cmd = cmd.lower()
        
        # 查询已导入插件指令：plugins, 插件列表
        if lower_cmd in ("plugins", "插件列表", "qbot_plugins"):
            return self._get_plugins_status()
        
        # 资源监控相关指令：ap, ziyuan, 监控, 资源
        if lower_cmd in ("ap", "ziyuan", "监控", "资源"):
            return self._get_resource_status()
            
        # 任务状态相关指令：task, tasks, 任务, 状态
        if lower_cmd in ("task", "tasks", "任务", "状态"):
            return self._get_task_status()

        # 综合统计相关指令：统计, status, botstatus, stats
        if lower_cmd in ("统计", "status", "botstatus", "stats"):
            return self._get_comprehensive_stats()

        # 截图查看相关指令：截图, screenshot, shot, pic
        if lower_cmd in ("截图", "screenshot", "shot", "pic"):
            return self._get_screenshot()

        # AI 问答指令：ask
        if lower_cmd == "ask":
            query = " ".join(parts[1:]) if len(parts) > 1 else ""
            return self._handle_ask(query, sender_openid)

        # AI 聊天与养鱼指令：chat / 聊天（调用 QBot/chat.py）
        if lower_cmd in ("chat", "聊天"):
            return self.chat_sys.handle_command(
                parts, sender_openid, group_id=group_id, is_c2c=is_c2c
            )
            
        # 未匹配到相关指令
        return None

    def _get_plugins_status(self):
        """返回当前已成功加载的 QBot 插件列表"""
        try:
            if not self.qbot_plugins:
                return "🧩 【QBot 插件列表】\n当前暂无成功加载的扩展插件。"
            
            lines = ["🧩 【已加载的 QBot 插件列表】"]
            for idx, p in enumerate(self.qbot_plugins, 1):
                name = p.get("name", "未知插件")
                folder = p.get("folder", "未知目录")
                lines.append(f"{idx}. {name} (目录: `{folder}`)")
            return "\n".join(lines)
        except Exception as e:
            return f"❌ 获取已加载插件列表异常: {str(e)}"

    def _get_screenshot(self):
        """请求本地 /main/ap/get3 获取最新截图，下载并返回图文消息结构 (msg_type=7)"""
        try:
            url = f"{self.api_base_url}/main/ap/get3"
            resp = requests.get(url, timeout=5)
            if resp.status_code == 200:
                data = resp.json()
                if data.get("exists"):
                    screenshot_url = f"{self.api_base_url}{data.get('screenshot_url')}"
                    updated_at = data.get("updated_at", "未知时间")
                    
                    img_resp = requests.get(screenshot_url, timeout=10)
                    if img_resp.status_code == 200:
                        os.makedirs("temp_images", exist_ok=True)
                        import hashlib
                        file_hash = hashlib.md5(img_resp.content).hexdigest()
                        file_path = os.path.join("temp_images", f"shot_{file_hash}.png")
                        with open(file_path, "wb") as f:
                            f.write(img_resp.content)
                        
                        return {
                            "msg_type": 7,
                            "file_path": file_path,
                            "content": f"🖼️ 【Alas 实时运行截图】(更新于 {updated_at})"
                        }
                return "🖼️ 暂无可用截图缓存。"
            else:
                return f"❌ 获取截图状态失败 (HTTP {resp.status_code})"
        except Exception as e:
            return f"❌ 获取截图异常: {str(e)}"

    def _get_comprehensive_stats(self):
        """请求本地 /main/stats/get 获取 zOnepush 与 QBot 的综合统计数据并格式化展示"""
        try:
            url = f"{self.api_base_url}/main/stats/get"
            resp = requests.get(url, timeout=5)
            if resp.status_code == 200:
                data = resp.json()
                z_stats = data.get("zOnepush", {})
                b_stats = data.get("qbot", {})

                lines = ["📈 【综合统计与运行状态】"]
                lines.append(f"• 自动化检查次数: {z_stats.get('auto_check_count', 0)} 次")
                lines.append(f"• Push 处理次数: {z_stats.get('push_handle_count', 0)} 次")
                lines.append(f"• 累计运行时长: {z_stats.get('total_runtime_hours', 0)} 小时 ({z_stats.get('total_runtime_seconds', 0)}秒)")

                if b_stats and b_stats.get("status") == "success":
                    lines.append(f"\n🤖 【Bot 运行统计】")
                    lines.append(f"• 消息总通量: {b_stats.get('total_messages', 0)} 条")
                    lines.append(f"• 回复量: {b_stats.get('reply_count', 0)} 条")
                    lines.append(f"• 处理量: {b_stats.get('processed_count', 0)} 次")
                    lines.append(f"• 活跃群聊数: {b_stats.get('active_groups_count', 0)} 个")
                else:
                    lines.append(f"\n🤖 【Bot 运行统计】: 离线或未连接")

                return "\n".join(lines)
            else:
                return f"❌ 获取综合统计失败 (HTTP {resp.status_code})"
        except Exception as e:
            return f"❌ 获取综合统计异常: {str(e)}"

    def _get_resource_status(self):
        """请求本地 /main/ap/get 获取资源监控数据并格式化展示"""
        try:
            url = f"{self.api_base_url}/main/ap/get"
            resp = requests.get(url, timeout=5)
            if resp.status_code == 200:
                data = resp.json()
                ap_data = data.get("data") or data
                resources = ap_data.get("resources", [])
                updated_at = ap_data.get("updated_at") or ap_data.get("timestamp") or "未知时间"
                
                if not resources:
                    return f"📊 【资源监控状态】\n暂无资源监控数据。\n更新时间: {updated_at}"
                
                lines = [f"📊 【资源监控状态】(更新于 {updated_at})"]
                for item in resources:
                    name = item.get("name", "未知资源")
                    current = item.get("current") if item.get("current") is not None else item.get("amount", "0")
                    max_val = item.get("max")
                    time_str = item.get("formatted_time") or item.get("time_str") or "刚刚"
                    val_str = f"{current}/{max_val}" if max_val else str(current)
                    lines.append(f"• {name}: {val_str} ({time_str})")
                
                return "\n".join(lines)
            else:
                return f"❌ 获取资源监控失败 (HTTP {resp.status_code})"
        except Exception as e:
            return f"❌ 获取资源监控异常: {str(e)}"

    def _get_task_status(self):
        """请求本地 /main/ap/get2 获取任务状态数据并格式化展示"""
        try:
            url = f"{self.api_base_url}/main/ap/get2"
            resp = requests.get(url, timeout=5)
            if resp.status_code == 200:
                data = resp.json()
                t_data = data.get("data") or data
                tasks = t_data.get("tasks", [])
                groups = t_data.get("groups", {})
                
                running = groups.get("running") or t_data.get("running") or [t for t in tasks if t.get("status") == "running"]
                queued = groups.get("pending") or groups.get("queued") or t_data.get("queued") or [t for t in tasks if t.get("status") in ("pending", "queued")]
                waiting = groups.get("waiting") or t_data.get("waiting") or [t for t in tasks if t.get("status") == "waiting"]
                
                updated_at = t_data.get("updated_at") or t_data.get("timestamp") or "未知时间"
                
                lines = [f"⚙️ 【任务状态总览】(更新于 {updated_at})"]
                
                for title, queue, icon in [("运行中", running, "🚀"), ("队列中", queued, "📦"), ("等待中", waiting, "⏳")]:
                    lines.append(f"\n{icon} {title} ({len(queue)}):")
                    if queue:
                        for t in queue:
                            t_name = t.get("name") or t.get("title") or "未知任务"
                            t_time = t.get("formatted_time") or t.get("time_str") or "无时间"
                            lines.append(f"  - {t_name} [{t_time}]")
                    else:
                        lines.append("  (无)")
                    
                return "\n".join(lines)
            else:
                return f"❌ 获取任务状态失败 (HTTP {resp.status_code})"
        except Exception as e:
            return f"❌ 获取任务状态异常: {str(e)}"

    def _handle_ask(self, query: str, sender_openid: str):
        """处理 #ask 指令，检查用户额度、扣减额度，调用 zGemini 模块，并将返回文本转为参照优质样例的高级、清晰 Markdown 格式输出"""
        if not query.strip():
            return "💡 请在 #ask 后面输入您想要询问的问题或内容，例如：`#ask 你好`"
        
        # 1. 额度与白名单检查
        opsetting = {}

    def _handle_sche(self, parts: list):
        """处理以 sche 开头的定时调度指令，支持 markdown 与 keyboard"""
        sub_cmd = parts[1].lower() if len(parts) > 1 else "query"
        
        try:
            if sub_cmd in ("query", "status", "config", "list"):
                url = f"{self.api_base_url}/sche/query"
                resp = requests.get(url, timeout=5)
                if resp.status_code == 200:
                    res_json = resp.json()
                    data = res_json.get("data", {})
                    spec_periods = data.get("specific_periods", [])
                    weekly = data.get("weekly", {})
                    
                    lines = ["### 📅 【定时调度配置与状态】"]
                    temp_pause = data.get("temp_pause_until")
                    temp_run = data.get("temp_run_until")
                    if temp_pause:
                        lines.append(f"⚠️ **【当前临时暂停中】** 截止至: `{temp_pause}`")
                    elif temp_run:
                        lines.append(f"🚀 **【当前临时运行中】** 截止至: `{temp_run}`")
                    lines.append("")
                    lines.append("#### 📌 1. 具体时间段任务 (Specific Periods):")
                    if spec_periods:
                        for idx, p in enumerate(spec_periods):
                            start = p.get("start", "")
                            end = p.get("end", "")
                            desc = p.get("description", "")
                            lines.append(f"- **[{idx}]** `{start}` ~ `{end}` {f'({desc})' if desc else ''}")
                    else:
                        lines.append("- *(暂无具体时间段任务)*")
                        
                    lines.append("")
                    lines.append("#### 🔄 2. 周循环每日安排 (Weekly Loops):")
                    day_map = {
                        "monday": "周一", "tuesday": "周二", "wednesday": "周三", 
                        "thursday": "周四", "friday": "周五", "saturday": "周六", "sunday": "周日"
                    }
                    for d_en, d_cn in day_map.items():
                        ranges = weekly.get(d_en, [])
                        ranges_str = ", ".join([f"`{r}`" for r in ranges]) if ranges else "*(休/无)*"
                        lines.append(f"- **{d_cn}**: {ranges_str}")
                        
                    content = "\n".join(lines)
                    kb = [
                        [("⏸️ 临时暂停30分", "#sche pause 30"), ("▶️ 临时运行1小时", "#sche run 60")],
                        [("♻️ 取消临时状态", "#sche cancel"), ("🔄 刷新", "#sche query")],
                        [("🚀 开启", "#sche start"), ("🛑 停止", "#sche stop"), ("🗑️ 清空", "#sche clear")]
                    ]
                    return _format_msg_type_2(content, kb)
                else:
                    return _format_msg_type_2(f"❌ 获取调度配置失败 (HTTP {resp.status_code})")
                    
            elif sub_cmd == "start":
                url = f"{self.api_base_url}/main/sch/start"
                resp = requests.get(url, timeout=5)
                if resp.status_code == 200:
                    return _format_msg_type_2("✅ **定时调度已成功启用并启动检查！**", [[("📅 查看配置", "#sche query"), ("🛑 停止调度", "#sche stop")]])
                else:
                    return _format_msg_type_2(f"❌ 启动定时调度失败 (HTTP {resp.status_code})")
                    
            elif sub_cmd == "stop":
                url = f"{self.api_base_url}/main/sch/stop"
                resp = requests.get(url, timeout=5)
                if resp.status_code == 200:
                    return _format_msg_type_2("🛑 **定时调度已停止！**", [[("📅 查看配置", "#sche query"), ("🚀 开启调度", "#sche start")]])
                else:
                    return _format_msg_type_2(f"❌ 停止定时调度失败 (HTTP {resp.status_code})")
                    
            elif sub_cmd == "clear":
                url = f"{self.api_base_url}/sche/clear"
                resp = requests.post(url, timeout=5)
                if resp.status_code == 200:
                    return _format_msg_type_2("🗑️ **已成功清空所有具体时间段任务！**", [[("📅 查看配置", "#sche query")]])
                else:
                    return _format_msg_type_2(f"❌ 清空失败 (HTTP {resp.status_code})")
                    
            elif sub_cmd == "add":
                if len(parts) >= 4:
                    date_val = parts[2]
                    timerange_val = parts[3]
                    desc_val = " ".join(parts[4:]) if len(parts) > 4 else ""
                    payload = {
                        "date": date_val,
                        "time_range": timerange_val,
                        "description": desc_val
                    }
                    url = f"{self.api_base_url}/sche/specific/add"
                    resp = requests.post(url, json=payload, timeout=5)
                    if resp.status_code == 200:
                        return _format_msg_type_2(f"✅ **成功添加具体时间段任务！**\n- 日期: `{date_val}`\n- 时间: `{timerange_val}`\n- 描述: `{desc_val or '无'}`", [[("📅 查看配置", "#sche query")]])
                    else:
                        return _format_msg_type_2(f"❌ 添加失败: {resp.text}")
                else:
                    return _format_msg_type_2("⚠️ **参数不足**\n正确用法：`#sche add <YYYY-MM-DD> <HH:MM-HH:MM> [描述]`\n例如：`#sche add 2026-12-06 10:00-12:00 临时测试`")
                    
            elif sub_cmd == "pause":
                mins = 60
                if len(parts) > 2:
                    try:
                        mins = float(parts[2])
                    except Exception:
                        pass
                url = f"{self.api_base_url}/sche/pause"
                resp = requests.post(url, json={"minutes": mins}, timeout=5)
                if resp.status_code == 200:
                    return _format_msg_type_2(f"⏸️ **已成功临时暂停调度 {mins} 分钟！**", [[("📅 查看配置", "#sche query"), ("♻️ 取消状态", "#sche cancel")]])
                else:
                    return _format_msg_type_2(f"❌ 临时暂停失败 (HTTP {resp.status_code})")

            elif sub_cmd == "run":
                mins = 60
                if len(parts) > 2:
                    try:
                        mins = float(parts[2])
                    except Exception:
                        pass
                url = f"{self.api_base_url}/sche/run"
                resp = requests.post(url, json={"minutes": mins}, timeout=5)
                if resp.status_code == 200:
                    return _format_msg_type_2(f"🚀 **已成功临时运行调度 {mins} 分钟！**", [[("📅 查看配置", "#sche query"), ("♻️ 取消状态", "#sche cancel")]])
                else:
                    return _format_msg_type_2(f"❌ 临时运行失败 (HTTP {resp.status_code})")

            elif sub_cmd in ("cancel", "resume", "reset"):
                url = f"{self.api_base_url}/sche/cancel"
                resp = requests.post(url, timeout=5)
                if resp.status_code == 200:
                    return _format_msg_type_2("✅ **已成功取消临时状态，恢复正常调度！**", [[("📅 查看配置", "#sche query")]])
                else:
                    return _format_msg_type_2(f"❌ 取消临时状态失败 (HTTP {resp.status_code})")

            else:
                help_content = """### 🤖 调度系统 (Sche) 指令帮助
- `#sche` 或 `#sche query`：查询当前调度配置与状态
- `#sche start`：开启定时调度
- `#sche stop`：停止定时调度
- `#sche pause [分钟]`：临时暂停调度指定分钟（默认60分）
- `#sche run [分钟]`：临时运行调度指定分钟（默认60分）
- `#sche cancel`：取消临时暂停或运行状态
- `#sche add <日期> <时间段> [描述]`：添加具体时间段任务（例：`#sche add 2026-12-06 10:00-12:00 任务A`）
- `#sche clear`：清空所有具体时间段任务
- `#sche help`：显示此帮助说明"""
                kb = [
                    [("⏸️ 临时暂停30分", "#sche pause 30"), ("▶️ 临时运行1小时", "#sche run 60")],
                    [("♻️ 取消临时状态", "#sche cancel"), ("📅 查询配置", "#sche query")],
                    [("🚀 开启", "#sche start"), ("🛑 停止", "#sche stop"), ("🗑️ 清空", "#sche clear")]
                ]
                return _format_msg_type_2(help_content, kb)
                
        except Exception as e:
            return _format_msg_type_2(f"❌ 调用调度 API 异常: `{str(e)}`")

def _make_button(label: str, data: str, is_url: bool = False, style: int = 1):
    return {
        "render_data": {
            "label": label,
            "style": style,
            "type": 0 if not is_url else 1,
        },
        "action": {
            "type": 2 if not is_url else 0,
            "permission": {"type": 2},
            "data": data,
            "enter": True,
        },
    }

def _build_keyboard(button_rows: list) -> dict:
    rows = []
    for row in button_rows:
        buttons = []
        for b in row:
            if isinstance(b, dict):
                buttons.append(b)
            elif isinstance(b, tuple) and len(b) >= 2:
                label, act = b[0], b[1]
                is_url = b[2] if len(b) > 2 and isinstance(b[2], bool) else False
                style = b[3] if len(b) > 3 else (1 if not is_url else 0)
                buttons.append(_make_button(label, act, is_url, style))
        rows.append({"buttons": buttons})
    return {"content": {"rows": rows}}

def _format_msg_type_2(content: str, keyboard_rows: list = None) -> dict:
    res = {"msg_type": 2, "content": content}
    if keyboard_rows:
        res["keyboard"] = _build_keyboard(keyboard_rows)
    return res
