import requests
import json
import os

from config import zGemini
from plugin import get_qbot_plugins

class MoreCommandSystem:
    """
    实现对刚才新解析的资源及任务状态内容的数据读取和指令处理（例如通过命令或API查询资源监控与任务状态）。
    """
    def __init__(self, data_mgr=None):
        self.data_mgr = data_mgr
        # 默认本地 OnePush 服务端口为 25566，可通过配置调整
        self.api_base_url = "http://127.0.0.1:25566"
        # 加载 QBot 插件列表（包含字典昵称和处理实例）
        self.qbot_plugins = get_qbot_plugins(self.data_mgr)

    def handle_command(self, cmd: str, parts: list, sender_openid: str):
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
