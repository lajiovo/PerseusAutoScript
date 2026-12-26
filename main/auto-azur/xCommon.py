import os
import sys
import traceback
from pathlib import Path
from typing import Optional

# 确保 standalone 直接运行 main/auto-azur/*.py 时也能导入 main/ 下的 core / notify
_AUTO_AZUR_DIR = Path(__file__).resolve().parent
_MAIN_DIR = _AUTO_AZUR_DIR.parent
for _p in (str(_AUTO_AZUR_DIR), str(_MAIN_DIR)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

try:
    from core.xPerseusLogger import logger
except Exception:
    import logging

    logging.basicConfig(
        level=logging.DEBUG,
        format="%(asctime)s - [%(levelname)s] - %(message)s",
    )
    logger = logging.getLogger("auto_azur_fallback")
    if not hasattr(logger, "success"):
        logger.success = logger.info  # type: ignore[attr-defined]
    if not hasattr(logger, "trace"):
        logger.trace = logger.debug  # type: ignore[attr-defined]


try:
    from core.xConfig import get_config
except Exception:
    def get_config(key_path=None, default=None, config_path=None):
        return default


try:
    from notify.xBarkCustom import (
        PerseusErrorMsg,
        PerseusWarningMsg,
        PerseusNotifyMsg,
    )
except Exception:
    def PerseusErrorMsg(main: str, msg: str):
        logger.error(f"[NotifyFallback][ERROR] {main}: {msg}")
        return []

    def PerseusWarningMsg(main: str, msg: str):
        logger.warning(f"[NotifyFallback][WARNING] {main}: {msg}")
        return []

    def PerseusNotifyMsg(main: str, msg: str):
        logger.info(f"[NotifyFallback][NOTIFY] {main}: {msg}")
        return []


_DEBUG_MODE: bool = bool(
    get_config("auto_azur.debug", default=False)
    or os.environ.get("AUTO_AZUR_DEBUG", "").strip().lower() in ("1", "true", "yes")
)


def is_debug_mode(override: Optional[bool] = None) -> bool:
    """判断当前是否开启 auto-azur debug 模式。"""
    if override is not None:
        return bool(override)
    return _DEBUG_MODE


def set_debug_mode(enabled: bool) -> bool:
    """动态切换 auto-azur debug 模式，并同步 zMainLoopApi.debugmode（如已加载）。"""
    global _DEBUG_MODE
    _DEBUG_MODE = bool(enabled)
    z_main = sys.modules.get("zMainLoopApi")
    if z_main is not None and hasattr(z_main, "debugmode"):
        z_main.debugmode = _DEBUG_MODE
    logger.info(f"🔧 auto-azur debug 模式已{'开启' if _DEBUG_MODE else '关闭'}")
    return _DEBUG_MODE


def debug_log(message: str, *args, debug: Optional[bool] = None) -> None:
    """
    输出调试日志：
    - 始终通过 logger.debug 写入日志文件（xPerseusLogger 文件级别为 DEBUG）。
    - 当 debug 模式开启时，同步以 [DEBUG] 前缀输出到控制台（INFO 级别），方便实时排查。
    """
    formatted = message.format(*args) if args else str(message)
    logger.debug(formatted)
    if is_debug_mode(debug):
        logger.info(f"[DEBUG] {formatted}")


def push_markdown_msg(
    title: str,
    summary: str,
    *,
    level: str = "error",
    code: str = "",
    details: Optional[dict] = None,
    exc: Optional[BaseException] = None,
    extra_blocks: Optional[list[tuple[str, str, str]]] = None,
) -> None:
    """
    统一构造并推送 Markdown 格式的通知消息（参考 main/notify/xBarkCustom.py）。
    :param title: 消息标题
    :param summary: 摘要说明（支持 Markdown）
    :param level: 'error' | 'warning' | 'notify'
    :param code: 可选错误/状态码
    :param details: 可选键值明细，渲染为 Markdown 列表
    :param exc: 可选异常对象，自动附带 traceback 代码块
    :param extra_blocks: 可选附加代码块列表 [(标题, 语言, 内容), ...]
    """
    icon_map = {"error": "❌", "warning": "⚠️", "notify": "ℹ️"}
    icon = icon_map.get(level, "ℹ️")
    code_tag = f" `[#{code}]`" if code else ""
    parts = [f"{icon} **{title}**{code_tag}", "", summary.strip() if summary else ""]

    if details:
        detail_lines = [
            f"- **{k}**: `{v}`" if v not in (None, "") else f"- **{k}**: `-`"
            for k, v in details.items()
        ]
        parts.append("\n".join(detail_lines))

    if exc is not None:
        tb_str = "".join(traceback.format_exception(type(exc), exc, exc.__traceback__)).strip()
        if not tb_str or tb_str == "NoneType: None":
            tb_str = traceback.format_exc().strip()
        if tb_str and tb_str != "NoneType: None":
            if len(tb_str) > 1500:
                tb_str = tb_str[-1500:]
            parts.append(f"**异常堆栈:**\n```traceback\n{tb_str}\n```")

    if extra_blocks:
        for block_title, lang, content in extra_blocks:
            if content:
                parts.append(f"**{block_title}:**\n```{lang}\n{content.strip()}\n```")

    markdown_body = "\n\n".join(p for p in parts if p)
    sender = {
        "error": PerseusErrorMsg,
        "warning": PerseusWarningMsg,
        "notify": PerseusNotifyMsg,
    }.get(level, PerseusErrorMsg)

    try:
        sender(title, markdown_body)
    except Exception as send_err:
        logger.warning(f"推送 Markdown 消息失败 ({title}): {send_err}")


def collect_flask_request_dict(req) -> dict:
    """统一提取 Flask 请求中的 args / form / json 参数。"""
    data = {}
    data.update(req.args.to_dict())
    data.update(req.form.to_dict())
    if req.is_json:
        json_data = req.get_json(silent=True)
        if json_data and isinstance(json_data, dict):
            data.update(json_data)
    return data
