from flask import Blueprint, jsonify

PLUGIN_NAME = "示例QBot插件 (Example QBot Plugin)"
PLUGIN_VERSION = "1.0.0"

class ExampleQBotPluginHandler:
    def __init__(self):
        self.name = PLUGIN_NAME

    def handle(self, cmd: str, parts: list, sender_openid: str):
        """
        判断是否命中指令。
        如果命中（例如指令为 example 或 示例），返回回复内容（字符串或图文字典）。
        若未命中，返回 None。
        """
        lower_cmd = cmd.lower()
        if lower_cmd in ("example", "示例", "example_plugin"):
            query = " ".join(parts[1:]) if len(parts) > 1 else "无参数"
            return f"🤖 【{self.name}】收到您的指令！\\n• 输入命令: {cmd}\\n• 参数详情: {query}\\n• 发送者: {sender_openid}"
        return None

# 导出处理实例
handler_instance = ExampleQBotPluginHandler()
