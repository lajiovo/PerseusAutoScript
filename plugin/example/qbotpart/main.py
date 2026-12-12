import logging
from pathlib import Path

PLUGIN_NAME = "示例QBot插件 (Example QBot Plugin)"
PLUGIN_VERSION = "1.1.0"

logger = logging.getLogger("ExampleQBotPlugin")

# 项目根目录（用于演示本地图片发送）
PROJECT_ROOT = Path(__file__).resolve().parents[3]
DEFAULT_LOCAL_IMAGE = PROJECT_ROOT / "webassets" / "sakana.png"
DEFAULT_IMAGE_URL = ""


# =========================================================
# 辅助函数：参考 QBot/main.py 与 QBot/opcmd.py 消息结构规范
# =========================================================
def _make_button(
    label: str,
    action_data: str,
    is_url: bool = False,
    style: int = 1,
    enter: bool = True,
) -> dict:
    """构建标准 QQ 官方内嵌按钮"""
    if is_url:
        return {
            "render_data": {"label": label, "visited_label": label, "style": style},
            "action": {
                "type": 0,  # 网页跳转
                "permission": {"type": 2},
                "data": action_data,
            },
        }
    return {
        "render_data": {"label": label, "visited_label": label, "style": style},
        "action": {
            "type": 2,  # 填字并发送指令
            "permission": {"type": 2},
            "data": action_data,
            "enter": enter,
        },
    }


def _build_keyboard(button_rows: list) -> dict:
    """构建标准 Inline Keyboard 结构"""
    rows = []
    for row in button_rows:
        buttons = []
        for item in row:
            if isinstance(item, dict):
                buttons.append(item)
            elif isinstance(item, tuple) and len(item) >= 2:
                label, act = item[0], item[1]
                is_url = item[2] if len(item) > 2 and isinstance(item[2], bool) else False
                style = item[3] if len(item) > 3 else (0 if is_url else 1)
                buttons.append(_make_button(label, act, is_url=is_url, style=style))
        if buttons:
            rows.append({"buttons": buttons})
    return {"content": {"rows": rows}}


def _format_text(content: str) -> dict:
    """纯文本消息 (msg_type=0)"""
    return {"msg_type": 0, "content": content}


def _format_markdown(content: str, keyboard_rows: list = None) -> dict:
    """Markdown 消息 (msg_type=2)，可选附带内嵌键盘"""
    res = {"msg_type": 2, "content": content}
    if keyboard_rows:
        res["keyboard"] = _build_keyboard(keyboard_rows)
    return res


def _format_image(file_path_or_url: str, content: str = "") -> dict:
    """富媒体图片消息 (msg_type=7)，支持本地路径或网络 URL"""
    res = {"msg_type": 7, "content": content}
    if file_path_or_url.startswith(("http://", "https://")):
        res["url"] = file_path_or_url
    else:
        res["file_path"] = file_path_or_url
    return res


def _format_card(title: str, desc: str, pic_url: str, jump_url: str) -> dict:
    """图文卡片消息 (msg_type=8)"""
    return {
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


class ExampleQBotPluginHandler:
    def __init__(self, data_mgr=None):
        self.name = PLUGIN_NAME
        self.data_mgr = data_mgr

    def _menu_keyboard(self) -> list:
        return [
            [
                ("📝 Markdown 示例", "#example md"),
                ("⌨️ Keyboard 示例", "#example kb"),
            ],
            [
                ("🖼️ 图片示例", "#example img"),
                ("💬 纯文本示例", "#example text"),
            ],
        ]

    def handle(self, cmd: str, parts: list, sender_openid: str):
        """
        判断是否命中示例插件指令，演示 QBot/main.py 支持的各类消息回复格式：
        - #example / #示例               : Markdown + 内嵌键盘主菜单
        - #example md / markdown         : Markdown 富文本 (msg_type=2)
        - #example kb / keyboard         : Markdown + Inline Keyboard (msg_type=2)
        - #example img / image [路径/URL]: 富媒体图片 (msg_type=7)
        - #example card                  : 图文卡片 (msg_type=8)
        - #example text                  : 纯文本 (msg_type=0)
        """
        lower_cmd = cmd.strip().lstrip("#").lower()
        if lower_cmd not in ("example", "示例", "example_plugin"):
            return None

        sub_action = parts[1].lower() if len(parts) > 1 else "menu"
        extra_args = parts[2:] if len(parts) > 2 else []

        logger.info(
            "[ExamplePlugin] 收到指令 | sender=%s | cmd=%s | sub=%s | args=%s",
            sender_openid,
            cmd,
            sub_action,
            extra_args,
        )

        # 1. Markdown 示例 (msg_type=2)
        if sub_action in ("md", "markdown"):
            md_content = (
                f"### 📝 {self.name} — Markdown 示例\n"
                "---\n"
                "- **粗体文本** 与 *斜体文本*\n"
                "- 行内代码：`msg_type = 2`\n"
                f"- 发送者：`{sender_openid}`\n"
                "- > 引用说明：返回 `{\"msg_type\": 2, \"content\": \"...\"}` 即可发送 Markdown 消息。"
            )
            return _format_markdown(
                md_content,
                keyboard_rows=[[("🔙 返回示例菜单", "#example")]],
            )

        # 2. Inline Keyboard 示例 (msg_type=2 + keyboard)
        if sub_action in ("kb", "keyboard", "btn"):
            kb_content = (
                f"### ⌨️ {self.name} — Keyboard 示例\n"
                "---\n"
                "下方演示两种按钮类型：\n"
                "- **指令按钮** (`type=2`)：点击直接发送对应指令\n"
                "- **链接按钮** (`type=0`)：点击跳转网页"
            )
            kb_rows = [
                [
                    ("📝 看 Markdown", "#example md"),
                    ("🖼️ 看图片", "#example img"),
                ],
                [
                    ("🌐 打开项目主页", "https://github.com", True, 0),
                    ("🔙 返回菜单", "#example"),
                ],
            ]
            return _format_markdown(kb_content, keyboard_rows=kb_rows)

        # 3. 富媒体图片示例 (msg_type=7)
        if sub_action in ("img", "image", "pic"):
            target = " ".join(extra_args).strip()
            if not target:
                if DEFAULT_LOCAL_IMAGE.is_file():
                    target = str(DEFAULT_LOCAL_IMAGE)
                else:
                    target = DEFAULT_IMAGE_URL

            logger.info("[ExamplePlugin] 发送图片示例: %s", target)
            return _format_image(
                target,
                content=f"🖼️ 【{self.name}】富媒体图片示例 (msg_type=7)",
            )

        # 4. 图文卡片示例 (msg_type=8)
        if sub_action == "card":
            return _format_card(
                title=f"{self.name} 图文卡片",
                desc="演示 msg_type=8 图文卡片消息结构",
                pic_url=DEFAULT_IMAGE_URL,
                jump_url="https://github.com",
            )

        # 5. 纯文本示例 (msg_type=0)
        if sub_action in ("text", "txt"):
            query = " ".join(extra_args) if extra_args else "无额外参数"
            return _format_text(
                f"💬 【{self.name}】纯文本示例 (msg_type=0)\n"
                f"• 输入命令: {cmd}\n"
                f"• 附加参数: {query}\n"
                f"• 发送者: {sender_openid}"
            )

        # 默认：主菜单 (Markdown + Keyboard)
        menu_md = (
            f"### 🤖 {self.name} v{PLUGIN_VERSION}\n"
            "---\n"
            "支持以下消息格式演示，点击下方按钮即可体验：\n"
            "- `#example md` — Markdown 富文本 (`msg_type=2`)\n"
            "- `#example kb` — Inline Keyboard 内嵌键盘\n"
            "- `#example img [路径/URL]` — 富媒体图片 (`msg_type=7`)\n"
            "- `#example card` — 图文卡片 (`msg_type=8`)\n"
            "- `#example text` — 纯文本 (`msg_type=0`)"
        )
        return _format_markdown(menu_md, keyboard_rows=self._menu_keyboard())


def get_handler(data_mgr=None):
    return ExampleQBotPluginHandler(data_mgr=data_mgr)


# 导出处理实例
handler_instance = ExampleQBotPluginHandler()
