import io
import json
import logging
import os
import re
import threading
import time
import urllib.request
from datetime import datetime
from typing import Any

from config import chat_api, zConfig

# 兼容别名：指向独立后的 QBot/chat-api
zGemini = chat_api

_logger = logging.getLogger("QBot.chat")

# 默认上下文最大保留条数（user + assistant 合计）
MAX_CHAT_HISTORY = 200
# 自动/手动压缩后保留的最近消息条数
KEEP_RECENT_AFTER_COMPRESS = 20
# 触发额度上限后的冷却时间（秒）
QUOTA_COOLDOWN_SECONDS = 60
# 长期记忆最大保留条数
MAX_LONG_TERM_MEMORIES = 50
# 默认心情与好感度
DEFAULT_MOOD = "平静"
DEFAULT_AFFECTION = 50
# 主动打招呼默认间隔范围（分钟）：最小 60 分钟（1小时），最大 2880 分钟（48小时），默认 360 分钟（6小时）
MIN_GREET_MINUTES = 60
MAX_GREET_MINUTES = 2880
DEFAULT_GREET_MINUTES = 360

_KEYBOARD_TAG_RE = re.compile(r"(?:```(?:json)?\s*)?<keyboard>(.*?)</keyboard>(?:\s*```)?", re.IGNORECASE | re.DOTALL)
_NEXT_GREET_MIN_RE = re.compile(r"<next_greet_minutes>\s*(\d+)\s*</next_greet_minutes>", re.IGNORECASE)
_NEXT_GREET_HOUR_RE = re.compile(r"<next_greet_hours>\s*(\d+(?:\.\d+)?)\s*</next_greet_hours>", re.IGNORECASE)
_MARKDOWN_HINT_RE = re.compile(r"(\*\*[^*\n]+\*\*|```|`[^`\n]+`|^>\s|^#{1,4}\s)", re.MULTILINE)


def _normalize_keyboard_rows(raw_rows: Any) -> list[list[tuple[str, str]]]:
    """宽容解析 AI 输出的按钮结构（支持二维数组、一维数组、字符串 '文案|数据' 或字典），返回规范二维按钮列表"""
    if not isinstance(raw_rows, list) or not raw_rows:
        return []

    def _extract_btn(btn: Any) -> tuple[str, str] | None:
        label, data = "", ""
        if isinstance(btn, str):
            if "|" in btn:
                label, data = btn.split("|", 1)
            else:
                label, data = btn, btn
        elif isinstance(btn, dict):
            label = str(
                btn.get("label")
                or btn.get("text")
                or btn.get("title")
                or btn.get("name")
                or ""
            )
            data = str(
                btn.get("data")
                or btn.get("value")
                or btn.get("cmd")
                or btn.get("command")
                or btn.get("send")
                or label
            )
        elif isinstance(btn, (list, tuple)) and len(btn) >= 2:
            label, data = str(btn[0] or ""), str(btn[1] or "")
        label = label.strip()[:20]
        data = data.strip()[:100]
        if label and data:
            return (label, data)
        return None

    # 若模型输出了一维数组（如 [{"label": ...}, ...] 或 ["A|a", "B|b"]），自动按每行 3 个切分
    is_2d = any(isinstance(item, list) for item in raw_rows)
    if not is_2d:
        flat_btns = [b for b in (_extract_btn(x) for x in raw_rows[:9]) if b]
        return [flat_btns[i : i + 3] for i in range(0, len(flat_btns), 3)][:3]

    button_rows: list[list[tuple[str, str]]] = []
    for row in raw_rows[:3]:
        if isinstance(row, list):
            clean_row = [b for b in (_extract_btn(x) for x in row[:3]) if b]
            if clean_row:
                button_rows.append(clean_row)
        else:
            single = _extract_btn(row)
            if single:
                button_rows.append([single])
    return button_rows


def parse_ai_reply_markup(
    raw_text: str, structured_data: dict[str, Any] | None = None
) -> dict[str, Any]:
    """解析 AI 回复（优先读取结构化 JSON 字段，兼容旧版 <keyboard>/<next_greet_minutes> 标签），返回净化后的正文与富媒体结构"""
    text = str((structured_data.get("reply") if isinstance(structured_data, dict) else None) or raw_text or "").strip()
    keyboard = None
    next_greet_minutes = None
    mood = None
    affection_delta = None

    if isinstance(structured_data, dict):
        if structured_data.get("mood"):
            mood = str(structured_data["mood"]).strip()[:20]
        if structured_data.get("affection_delta") is not None:
            try:
                affection_delta = max(-3, min(3, int(structured_data["affection_delta"])))
            except (ValueError, TypeError):
                affection_delta = None
        if structured_data.get("next_greet_minutes") is not None:
            try:
                next_greet_minutes = max(
                    MIN_GREET_MINUTES,
                    min(MAX_GREET_MINUTES, int(structured_data["next_greet_minutes"])),
                )
            except (ValueError, TypeError):
                next_greet_minutes = None
        if structured_data.get("keyboard"):
            btn_rows = _normalize_keyboard_rows(structured_data["keyboard"])
            if btn_rows:
                keyboard = _build_keyboard(btn_rows)

    # 1. 兜底提取并清除可能残留在正文中的下次打招呼时间标签
    m_min = _NEXT_GREET_MIN_RE.search(text)
    if m_min:
        if next_greet_minutes is None:
            try:
                next_greet_minutes = max(MIN_GREET_MINUTES, min(MAX_GREET_MINUTES, int(m_min.group(1))))
            except Exception:
                next_greet_minutes = None
        text = _NEXT_GREET_MIN_RE.sub("", text)

    m_hr = _NEXT_GREET_HOUR_RE.search(text)
    if m_hr:
        if next_greet_minutes is None:
            try:
                mins = int(float(m_hr.group(1)) * 60)
                next_greet_minutes = max(MIN_GREET_MINUTES, min(MAX_GREET_MINUTES, mins))
            except Exception:
                next_greet_minutes = None
        text = _NEXT_GREET_HOUR_RE.sub("", text)

    # 2. 兜底提取并清除正文中的 <keyboard> 标签
    m_kb = _KEYBOARD_TAG_RE.search(text)
    if m_kb:
        raw_kb = m_kb.group(1).strip()
        text = _KEYBOARD_TAG_RE.sub("", text)
        if keyboard is None:
            # 清理可能包裹在内的 markdown 代码块
            raw_kb_clean = re.sub(r"^```(?:json)?\s*|\s*```$", "", raw_kb, flags=re.IGNORECASE).strip()
            try:
                parsed_rows = json.loads(raw_kb_clean)
                btn_rows = _normalize_keyboard_rows(parsed_rows)
                if btn_rows:
                    keyboard = _build_keyboard(btn_rows)
            except Exception as e:
                _logger.warning(f"[ChatMarkup] 解析 AI <keyboard> 标签失败，已忽略: {e}")

    text = text.strip()
    has_md = bool(keyboard) or bool(_MARKDOWN_HINT_RE.search(text))
    return {
        "text": text,
        "msg_type": 2 if has_md else 0,
        "keyboard": keyboard,
        "next_greet_minutes": next_greet_minutes,
        "mood": mood,
        "affection_delta": affection_delta,
    }


def _build_error_reply_with_keyboard(err_text: str, error_type: str | None = None) -> dict[str, Any]:
    """针对限额、超时、对话限制等错误构造带重试与切换模型按钮的 msg_type=2 回复"""
    title_map = {
        "quota_exceeded": "⏳ **对话额度/频率受限 (429)**",
        "timeout": "⌛ **请求响应超时**",
        "dialog_restricted": "🚧 **触发对话限制**",
        "empty_response": "🫧 **模型返回空内容**",
        "server_busy": "🔄 **服务暂时高负载 (503)**",
        "network_error": "📡 **网络连接波动**",
        "auth_error": "🔑 **服务认证异常**",
    }
    title = title_map.get(error_type or "", "⚠️ **对话请求失败**")
    md_content = f"{title}\n{err_text}\n\n💡 可点击下方按钮重试或切换模型线路："
    kb = [
        [("🔄重试", "#chat retry"), ("🔀切换模型", "#chat model list")],
    ]
    res = _format_md(md_content, kb)
    res["ok"] = False
    res["text"] = md_content
    res["usage"] = None
    res["error_type"] = error_type
    return res


def affection_to_label(score: int) -> str:
    """将好感度数值（0~100）映射为关系阶段描述"""
    val = max(0, min(100, int(score)))
    if val < 20:
        return "陌生"
    if val < 40:
        return "刚认识"
    if val < 60:
        return "熟悉"
    if val < 80:
        return "亲近"
    return "羁绊"


def _format_ts_prefix(ts_iso: str) -> str:
    """将 ISO 时间字符串格式化为 [YYYY-MM-DD HH:MM] 前缀"""
    s = str(ts_iso or "").strip()
    if len(s) >= 16:
        return f"[{s[:16].replace('T', ' ')}] "
    return ""
# 单张/单条消息图片 OCR 最大保留字符数
MAX_OCR_TEXT_LEN = 800
# 单条消息最多进行 OCR 的图片数量
MAX_OCR_IMAGES_PER_MSG = 4
# 图片下载最大体积（10MB）
MAX_OCR_IMAGE_BYTES = 10 * 1024 * 1024

# 匹配 QQ 表情标签，例如 <faceType=3,faceId="532",ext="..."> 和 <faceType=6,faceId="0",ext="...">
QQ_FACE_PATTERN = re.compile(r"<faceType=\d+[^>]*>", re.IGNORECASE)
# QQ 平台不可查看占位消息（不加入聊天记录，不触发聊天回复）
UNVIEWABLE_MSG_PATTERNS = (
    "暂不能查看该消息内容",
    "暂不支持查看该消息",
    "当前版本暂不支持查看",
    "该消息暂不支持查看",
)


def is_unviewable_message(text: str) -> bool:
    """判断是否为 QQ 平台推送的“暂不能查看该消息内容”等占位消息"""
    if not text:
        return False
    stripped = strip_qq_faces(str(text)).strip("[]【】()（） \t\r\n")
    if not stripped:
        return False
    return any(stripped == pat or pat in stripped and len(stripped) <= len(pat) + 6 for pat in UNVIEWABLE_MSG_PATTERNS)
# OCR 有效字符集：常用中文、英文字母、数字、常见中英文标点
_OCR_VALID_CHAR_RE = re.compile(
    r"[\u4e00-\u9fffA-Za-z0-9，。！？、；：（）【】《》“”‘’—…,.!?:;()\[\]\"'/%+\-_=@#&*￥$]"
)
_OCR_CJK_RE = re.compile(r"[\u4e00-\u9fff]")
_OCR_ALNUM_WORD_RE = re.compile(r"[A-Za-z0-9]{2,}")
_OCR_NOISE_RUN_RE = re.compile(r"[|~^`\\¦¬¤§¨°±²³µ¶·¸¹º»¼½¾¿]{2,}")
_OCR_CTRL_RE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f\u200b-\u200f\ufeff\ufffd]")


def _clean_ocr_line(text: str, avg_conf: float = 80.0) -> str:
    """对单行 OCR 文本去噪与乱码过滤，若判定为乱码返回空字符串"""
    if not text:
        return ""
    s = _OCR_CTRL_RE.sub("", str(text))
    s = _OCR_NOISE_RUN_RE.sub(" ", s)
    s = re.sub(r"[ \t]+", " ", s).strip()
    # 剥离首尾常见识别噪点符号
    s = s.strip("|~^`\\¦¬¤§¨°±·_ ")
    if not s:
        return ""

    non_space = re.sub(r"\s+", "", s)
    if not non_space:
        return ""

    valid_chars = _OCR_VALID_CHAR_RE.findall(non_space)
    valid_ratio = len(valid_chars) / len(non_space)
    if valid_ratio < 0.55:
        return ""

    cjk_count = len(_OCR_CJK_RE.findall(non_space))
    alnum_words = _OCR_ALNUM_WORD_RE.findall(s)

    # 既没有中文也没有长度>=2的英文/数字词，大概率是噪点碎片
    if cjk_count == 0 and not alnum_words:
        return ""

    # 仅 1~2 个字符且置信度偏低时，通常是图片背景误识别
    if len(non_space) <= 2 and avg_conf < 55.0:
        return ""

    # 标点/符号占比过高（超过 60%）视为乱码
    core_count = cjk_count + len(re.findall(r"[A-Za-z0-9]", non_space))
    if core_count == 0 or (core_count / len(non_space)) < 0.4:
        return ""

    return s


def clean_ocr_text(raw_text: str, default_conf: float = 80.0) -> str:
    """对多行 OCR 原始文本执行乱码过滤与长度截断"""
    if not raw_text:
        return ""
    cleaned_lines = []
    for raw_line in str(raw_text).splitlines():
        line = _clean_ocr_line(raw_line, avg_conf=default_conf)
        if line:
            cleaned_lines.append(line)
    merged = "\n".join(cleaned_lines).strip()
    if len(merged) > MAX_OCR_TEXT_LEN:
        merged = merged[:MAX_OCR_TEXT_LEN] + "..."
    return merged


def _join_ocr_line_tokens(sorted_line: list[dict[str, Any]]) -> str:
    """按位置拼接同行词块：中文之间不加多余空格，英文/数字词之间保留空格"""
    parts: list[str] = []
    for item in sorted_line:
        tok = item["text"]
        if not parts:
            parts.append(tok)
            continue
        prev = parts[-1]
        if prev[-1].isascii() and prev[-1].isalnum() and tok[0].isascii() and tok[0].isalnum():
            parts.append(" " + tok)
        else:
            parts.append(tok)
    return "".join(parts)


def _parse_and_merge_ocr_data(data: dict, min_conf: float = 35.0) -> list[tuple[str, float]]:
    """参考 main/zAlasOCR.py 的行聚类逻辑，解析 pytesseract image_to_data 结果并过滤低置信度乱码词块"""
    items = []
    texts = data.get("text") or []
    confs = data.get("conf") or []
    lefts = data.get("left") or []
    tops = data.get("top") or []
    widths = data.get("width") or []
    heights = data.get("height") or []

    for i in range(len(texts)):
        text = str(texts[i]).strip()
        if not text:
            continue
        try:
            conf = float(confs[i])
        except (ValueError, TypeError):
            conf = -1.0
        if conf < min_conf:
            continue
        items.append(
            {
                "text": text,
                "x": int(lefts[i]),
                "y": int(tops[i]),
                "w": int(widths[i]),
                "h": int(heights[i]),
                "conf": conf,
            }
        )

    if not items:
        return []

    items.sort(key=lambda item: item["y"])

    lines: list[list[dict[str, Any]]] = []
    current_line = [items[0]]
    for item in items[1:]:
        ref_y = current_line[0]["y"]
        ref_h = max(it["h"] for it in current_line)
        y_thresh = max(18, int(ref_h * 0.7))
        if abs(item["y"] - ref_y) < y_thresh:
            current_line.append(item)
        else:
            lines.append(current_line)
            current_line = [item]
    lines.append(current_line)

    merged_lines: list[tuple[str, float]] = []
    for line_items in lines:
        sorted_line = sorted(line_items, key=lambda item: item["x"])
        merged_text = _join_ocr_line_tokens(sorted_line)
        avg_conf = sum(it["conf"] for it in sorted_line) / len(sorted_line)
        merged_lines.append((merged_text, avg_conf))
    return merged_lines


def ocr_image_bytes(img_bytes: bytes, lang: str = "chi_sim+eng") -> str:
    """参考 main/zAlasOCR.py 调用 pytesseract 识别图片文字并自动去除乱码"""
    if not img_bytes:
        return ""
    try:
        import pytesseract
        from PIL import Image
    except Exception as e:
        _logger.error(f"[ChatOCR] 缺少 pytesseract 或 PIL 依赖，无法执行图片识别: {e}")
        return ""

    try:
        tesseract_cmd = zConfig.get_config("alasocr.tesseract_cmd")
        if tesseract_cmd:
            pytesseract.pytesseract.tesseract_cmd = tesseract_cmd
    except Exception as e:
        _logger.warning(f"[ChatOCR] 读取 alasocr.tesseract_cmd 失败，使用默认 PATH: {e}")

    try:
        with Image.open(io.BytesIO(img_bytes)) as img:
            try:
                img.seek(0)
            except Exception:
                pass
            rgb_img = img.convert("RGB")
            w, h = rgb_img.size
            if w <= 0 or h <= 0:
                return ""
            # 过小图片适当放大提升识别率，过大图片缩放避免耗时过长
            if w < 300 or h < 100:
                rgb_img = rgb_img.resize((w * 2, h * 2), Image.Resampling.LANCZOS)
            elif max(w, h) > 2400:
                scale = 2400.0 / max(w, h)
                rgb_img = rgb_img.resize(
                    (max(1, int(w * scale)), max(1, int(h * scale))),
                    Image.Resampling.LANCZOS,
                )

            try:
                data = pytesseract.image_to_data(
                    rgb_img,
                    lang=lang,
                    output_type=pytesseract.Output.DICT,
                )
            except Exception:
                data = pytesseract.image_to_data(
                    rgb_img,
                    lang="eng",
                    output_type=pytesseract.Output.DICT,
                )

        merged_lines = _parse_and_merge_ocr_data(data, min_conf=35.0)
        cleaned_lines = []
        for line_text, avg_conf in merged_lines:
            cleaned = _clean_ocr_line(line_text, avg_conf=avg_conf)
            if cleaned:
                cleaned_lines.append(cleaned)

        result = "\n".join(cleaned_lines).strip()
        if len(result) > MAX_OCR_TEXT_LEN:
            result = result[:MAX_OCR_TEXT_LEN] + "..."
        return result
    except Exception as e:
        _logger.error(f"[ChatOCR] 图片 OCR 识别异常: {e}")
        return ""


def ocr_image_from_url(url: str, timeout: int = 10) -> str:
    """下载附件图片并执行 OCR 文字识别（备用回退方案）"""
    if not url or not (url.startswith("http://") or url.startswith("https://")):
        return ""
    try:
        req = urllib.request.Request(
            url,
            headers={"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64)"},
        )
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            img_bytes = resp.read(MAX_OCR_IMAGE_BYTES + 1)
        if len(img_bytes) > MAX_OCR_IMAGE_BYTES:
            _logger.warning(f"[ChatOCR] 图片超过大小限制 ({MAX_OCR_IMAGE_BYTES} bytes)，跳过 OCR")
            return ""
        text = ocr_image_bytes(img_bytes)
        _logger.info(f"[ChatOCR] URL 识别完成 | len={len(text)} | preview={text[:60]!r}")
        return text
    except Exception as e:
        _logger.error(f"[ChatOCR] 下载图片失败: {e}")
        return ""


def _detect_image_mime(img_bytes: bytes, fallback_mime: str = "image/jpeg") -> str:
    """根据图片魔数推断真实 MIME 类型"""
    if img_bytes.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png"
    if img_bytes.startswith(b"\xff\xd8\xff"):
        return "image/jpeg"
    if img_bytes.startswith((b"GIF87a", b"GIF89a")):
        return "image/gif"
    if len(img_bytes) >= 12 and img_bytes[:4] == b"RIFF" and img_bytes[8:12] == b"WEBP":
        return "image/webp"
    fb = (fallback_mime or "").split(";")[0].strip().lower()
    if fb.startswith("image/"):
        return fb
    return "image/jpeg"


def download_image_from_url(
    url: str, content_type_hint: str = "", timeout: int = 12
) -> dict[str, Any] | None:
    """下载附件图片供多模态模型直接读取（超大图片自动压缩以降低延迟与 token 消耗）"""
    if not url or not (url.startswith("http://") or url.startswith("https://")):
        return None
    try:
        req = urllib.request.Request(
            url,
            headers={"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64)"},
        )
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            header_ct = resp.headers.get("Content-Type", "") if getattr(resp, "headers", None) else ""
            img_bytes = resp.read(MAX_OCR_IMAGE_BYTES + 1)
        if not img_bytes or len(img_bytes) > MAX_OCR_IMAGE_BYTES:
            _logger.warning(f"[ChatVision] 图片为空或超过大小限制 ({MAX_OCR_IMAGE_BYTES} bytes)，跳过")
            return None

        mime_type = _detect_image_mime(img_bytes, content_type_hint or header_ct)

        # 若图片大于 1.8MB 或分辨率过大，借助 PIL 自动缩放并转为 JPEG 压缩
        if len(img_bytes) > 1800 * 1024 and mime_type != "image/gif":
            try:
                from PIL import Image

                with Image.open(io.BytesIO(img_bytes)) as pil_img:
                    max_side = 1600
                    w, h = pil_img.size
                    if max(w, h) > max_side:
                        scale = max_side / float(max(w, h))
                        pil_img = pil_img.resize(
                            (max(1, int(w * scale)), max(1, int(h * scale))),
                            Image.Resampling.LANCZOS,
                        )
                    buf = io.BytesIO()
                    pil_img.convert("RGB").save(buf, format="JPEG", quality=85)
                    img_bytes = buf.getvalue()
                    mime_type = "image/jpeg"
            except Exception:
                pass

        _logger.info(
            f"[ChatVision] 下载图片成功 | mime={mime_type} | size={len(img_bytes)} bytes"
        )
        return {"bytes": img_bytes, "mime_type": mime_type}
    except Exception as e:
        _logger.error(f"[ChatVision] 下载图片失败: {e}")
        return None


def strip_qq_faces(text: str) -> str:
    """移除消息中的 QQ 表情标签（<faceType=...>），返回净化后的纯文本"""
    if not text:
        return ""
    cleaned = QQ_FACE_PATTERN.sub("", text)
    # 合并多余空格并去除首尾空白
    cleaned = re.sub(r"[ \t]+", " ", cleaned).strip()
    return cleaned


def normalize_id(raw_id: Any) -> str:
    """规范化用户/群 OpenID，去除 <@...> 包装并统一大写"""
    if raw_id is None:
        return ""
    s = str(raw_id).strip()
    if s.startswith("<@") and s.endswith(">"):
        s = s[2:-1].strip()
    return s.upper()


def get_chat_config(data_mgr) -> dict[str, Any]:
    """从 opsetting 读取全局聊天开关与白名单配置"""
    default_cfg = {
        "c2c_enabled": False,
        "group_enabled": False,
        "allowed_users": [],
        "allowed_groups": [],
        "allow_all_users": False,
        "allow_all_groups": False,
        "image_ocr_enabled": True,
    }
    if not data_mgr or not hasattr(data_mgr, "get_opsetting"):
        return default_cfg
    try:
        opsetting = data_mgr.get_opsetting() or {}
    except Exception:
        opsetting = {}
    saved = opsetting.get("chat_config")
    if isinstance(saved, dict):
        merged = dict(default_cfg)
        merged.update(saved)
        merged["allowed_users"] = [
            normalize_id(u) for u in (merged.get("allowed_users") or []) if normalize_id(u)
        ]
        merged["allowed_groups"] = [
            normalize_id(g) for g in (merged.get("allowed_groups") or []) if normalize_id(g)
        ]
        return merged
    return default_cfg


def save_chat_config(data_mgr, chat_cfg: dict[str, Any]) -> None:
    """将聊天权限配置持久化到 opsetting"""
    if not data_mgr or not hasattr(data_mgr, "get_opsetting"):
        return
    opsetting = data_mgr.get_opsetting() or {}
    opsetting["chat_config"] = chat_cfg
    data_mgr.set_opsetting(opsetting)


def _make_button(label: str, data: str, style: int = 1, btn_id: str = "") -> dict:
    btn = {
        "render_data": {"label": label, "visited_label": label, "style": style},
        "action": {
            "type": 2,
            "permission": {"type": 2},
            "data": data,
            "enter": True,
        },
    }
    if btn_id:
        btn["id"] = str(btn_id)
    return btn


def _build_keyboard(button_rows: list) -> dict:
    rows = []
    idx = 0
    for row in button_rows:
        buttons = []
        for b in row:
            idx += 1
            if isinstance(b, dict):
                btn_copy = dict(b)
                if "render_data" in btn_copy and isinstance(btn_copy["render_data"], dict):
                    rd = dict(btn_copy["render_data"])
                    rd.pop("type", None)
                    btn_copy["render_data"] = rd
                btn_copy.setdefault("id", str(idx))
                buttons.append(btn_copy)
            elif isinstance(b, tuple) and len(b) >= 2:
                label, act = b[0], b[1]
                style = b[2] if len(b) > 2 else 1
                buttons.append(_make_button(label, act, style, btn_id=str(idx)))
        if buttons:
            rows.append({"buttons": buttons})
    return {"content": {"rows": rows}}


def _format_md(content: str, keyboard_rows: list | None = None) -> dict:
    res: dict[str, Any] = {"msg_type": 2, "content": content}
    if keyboard_rows:
        res["keyboard"] = _build_keyboard(keyboard_rows)
    return res


class ChatSystem:
    """QBot 聊天系统：每个群聊与私聊拥有独立的鱼（独立人设、200条上下文、手动/自动压缩与长期记忆、Token统计）"""

    def __init__(self, data_mgr=None):
        self.data_mgr = data_mgr
        self._lock = threading.Lock()
        self._sessions: dict[str, dict[str, Any]] = {}
        self.chat_dir = self._resolve_chat_dir()
        os.makedirs(self.chat_dir, exist_ok=True)
        _logger.info(f"[ChatSystem] 初始化完成 | 存储目录: {self.chat_dir} | 默认上下文上限: {MAX_CHAT_HISTORY}")

    def _resolve_chat_dir(self) -> str:
        if self.data_mgr and getattr(self.data_mgr, "data_dir", None):
            return os.path.join(self.data_mgr.data_dir, "chat")
        return os.path.join(os.path.dirname(__file__), "botdata", "chat")

    def get_session_key(self, sender_openid: str, group_id: str, is_c2c: bool) -> str:
        """每个私聊用户与每个群聊各自独立一条鱼"""
        if is_c2c or not group_id:
            return f"c2c_{normalize_id(sender_openid)}"
        return f"group_{normalize_id(group_id)}"

    def _session_path(self, session_key: str) -> str:
        safe_key = "".join(c for c in session_key if c.isalnum() or c in ("_", "-"))
        return os.path.join(self.chat_dir, f"{safe_key}.json")

    def _default_session(self) -> dict[str, Any]:
        default_preset = zGemini.PRESET_PERSONAS["default"]
        return {
            "active": False,
            "auto_compress": True,
            "max_history": MAX_CHAT_HISTORY,
            "persona": {
                "preset": "default",
                "name": default_preset["name"],
                "custom_persona": "",
                "background": "",
                "reference": "",
                "user_call": "",
                "memories": [],
            },
            "user_names": {},
            "history_summary": "",
            "history": [],
            "last_usage": None,
            "total_usage": {
                "prompt_tokens": 0,
                "candidates_tokens": 0,
                "thoughts_tokens": 0,
                "cached_tokens": 0,
                "total_tokens": 0,
                "calls": 0,
            },
            "mood": DEFAULT_MOOD,
            "affection": DEFAULT_AFFECTION,
            "forced_scene": "",
            "model": "default",
            "thinking_level": "default",
            "search_enabled": True,
            "structured_output": True,
            "pending_retry": None,
            "greeting_enabled": True,
            "next_greet_at": 0.0,
            "last_greet_at": 0.0,
            "last_user_active_at": 0.0,
            "quota_cooldown_until": 0,
        }

    def _load_session(self, session_key: str) -> dict[str, Any]:
        with self._lock:
            if session_key in self._sessions:
                return self._sessions[session_key]

            path = self._session_path(session_key)
            session = self._default_session()
            if os.path.exists(path):
                try:
                    with open(path, "r", encoding="utf-8") as f:
                        loaded = json.load(f)
                    if isinstance(loaded, dict):
                        session.update(loaded)
                        base_persona = self._default_session()["persona"]
                        if isinstance(loaded.get("persona"), dict):
                            for k in base_persona:
                                if k in loaded["persona"]:
                                    base_persona[k] = loaded["persona"][k]
                        session["persona"] = base_persona

                        base_total = self._default_session()["total_usage"]
                        if isinstance(loaded.get("total_usage"), dict):
                            base_total.update(loaded["total_usage"])
                        session["total_usage"] = base_total

                        if not isinstance(session.get("user_names"), dict):
                            session["user_names"] = {}
                        if not isinstance(session.get("history"), list):
                            session["history"] = []
                        if not str(session.get("mood") or "").strip():
                            session["mood"] = DEFAULT_MOOD
                        try:
                            session["affection"] = max(
                                0, min(100, int(session.get("affection", DEFAULT_AFFECTION)))
                            )
                        except (ValueError, TypeError):
                            session["affection"] = DEFAULT_AFFECTION
                        if not isinstance(session.get("forced_scene"), str):
                            session["forced_scene"] = ""
                        if not str(session.get("model") or "").strip():
                            session["model"] = "default"
                        if not zGemini.normalize_thinking_level(session.get("thinking_level")):
                            session["thinking_level"] = "default"
                        if "search_enabled" not in session:
                            session["search_enabled"] = True
                        if "structured_output" not in session:
                            session["structured_output"] = True
                        if "greeting_enabled" not in session:
                            session["greeting_enabled"] = True
                        for ts_key in ("next_greet_at", "last_greet_at", "last_user_active_at"):
                            try:
                                session[ts_key] = float(session.get(ts_key, 0.0) or 0.0)
                            except (ValueError, TypeError):
                                session[ts_key] = 0.0
                except Exception as e:
                    _logger.error(f"[ChatSystem] 加载会话文件失败 ({session_key}): {e}")

            self._sessions[session_key] = session
            return session

    def _append_context_note(
        self, session_key: str, session: dict[str, Any], note_text: str, sender_openid: str = "SYSTEM"
    ) -> None:
        """将状态/场景变化记录进当前会话历史上下文中，方便模型感知与后续摘要回忆"""
        note = str(note_text or "").strip()
        if not note:
            return
        history = list(session.get("history", []))
        history.append(
            {
                "role": "user",
                "content": note,
                "sender": normalize_id(sender_openid) or "SYSTEM",
                "timestamp": datetime.now().isoformat(),
                "passive": True,
            }
        )
        max_hist = int(session.get("max_history", MAX_CHAT_HISTORY) or MAX_CHAT_HISTORY)
        if len(history) > max_hist and not session.get("auto_compress", True):
            history = history[-max_hist:]
        session["history"] = history
        self._save_session(session_key, session)

    def _save_session(self, session_key: str, session: dict[str, Any]) -> None:
        with self._lock:
            self._sessions[session_key] = session
            path = self._session_path(session_key)
            try:
                os.makedirs(os.path.dirname(path), exist_ok=True)
                with open(path, "w", encoding="utf-8") as f:
                    json.dump(session, f, ensure_ascii=False, indent=2)
            except Exception as e:
                _logger.error(f"[ChatSystem] 保存会话文件失败 ({session_key}): {e}")

    def _record_usage(self, session: dict[str, Any], usage: dict[str, int] | None) -> None:
        if not usage:
            return
        session["last_usage"] = usage
        total_u = session.setdefault(
            "total_usage",
            {
                "prompt_tokens": 0,
                "candidates_tokens": 0,
                "thoughts_tokens": 0,
                "cached_tokens": 0,
                "total_tokens": 0,
                "calls": 0,
            },
        )
        total_u["prompt_tokens"] += int(usage.get("prompt_tokens", 0) or 0)
        total_u["candidates_tokens"] += int(usage.get("candidates_tokens", 0) or 0)
        total_u["thoughts_tokens"] += int(usage.get("thoughts_tokens", 0) or 0)
        total_u["cached_tokens"] += int(usage.get("cached_tokens", 0) or 0)
        total_u["total_tokens"] += int(usage.get("total_tokens", 0) or 0)
        total_u["calls"] += 1

    def _is_op(self, sender_openid: str) -> bool:
        if not self.data_mgr:
            return False
        uid = normalize_id(sender_openid)
        try:
            opsetting = self.data_mgr.get_opsetting() or {}
            op_list = [normalize_id(x) for x in opsetting.get("op_list", [])]
            return uid in op_list
        except Exception:
            return False

    def get_user_display_name(
        self, session: dict[str, Any], sender_openid: str, fallback_nickname: str = ""
    ) -> str:
        """获取用户显示名字（优先当前会话 #chat myname 自定义名，其次事件实时群昵称/昵称，最后全局 userinfo）"""
        uid = normalize_id(sender_openid)
        user_names = session.get("user_names") or {}
        if uid in user_names and str(user_names[uid]).strip():
            return str(user_names[uid]).strip()
        if fallback_nickname and str(fallback_nickname).strip():
            return str(fallback_nickname).strip()
        if self.data_mgr and hasattr(self.data_mgr, "get_nickname"):
            nick = self.data_mgr.get_nickname(uid, is_group=False)
            if nick and str(nick).strip():
                return str(nick).strip()
        return ""

    def set_user_display_name(
        self, session_key: str, session: dict[str, Any], sender_openid: str, new_name: str
    ) -> str:
        """设置用户自定义名字（同步写入当前会话与全局 userinfo）"""
        uid = normalize_id(sender_openid)
        clean_name = new_name.strip()[:24]
        session.setdefault("user_names", {})[uid] = clean_name
        self._save_session(session_key, session)
        if self.data_mgr and hasattr(self.data_mgr, "set_user_info"):
            try:
                self.data_mgr.set_user_info(uid, {"nickname": clean_name})
            except Exception as e:
                _logger.warning(f"[ChatSystem] 同步用户自定义名字到 userinfo 失败 ({uid}): {e}")
        _logger.info(f"[ChatSystem] 用户自定义名字 | session={session_key} | user={uid} | name={clean_name}")
        return clean_name

    def can_use_chat(
        self, sender_openid: str, group_id: str = "", is_c2c: bool = False
    ) -> tuple[bool, str]:
        """校验当前用户/群聊是否被 OP 允许使用聊天功能"""
        cfg = get_chat_config(self.data_mgr)
        uid = normalize_id(sender_openid)
        gid = normalize_id(group_id)
        is_op = self._is_op(uid)

        if is_c2c or not gid:
            if not cfg.get("c2c_enabled", False):
                return (
                    False,
                    "🔒 私聊聊天功能暂未开启，请联系管理员通过 `#op chat c2c on` 开启。",
                )
            if not (
                is_op
                or cfg.get("allow_all_users", False)
                or uid in cfg.get("allowed_users", [])
            ):
                return (
                    False,
                    "🔒 你暂未获得私聊聊天权限，请联系管理员将你加入可聊名单。",
                )
            return True, ""

        if not cfg.get("group_enabled", False):
            return (
                False,
                "🔒 群聊聊天功能暂未开启，请联系管理员通过 `#op chat group on` 开启。",
            )
        if not (
            cfg.get("allow_all_groups", False)
            or gid in cfg.get("allowed_groups", [])
        ):
            return (
                False,
                "🔒 当前群暂未开放聊天功能，请联系管理员授权本群。",
            )
        return True, ""

    def is_chat_active(
        self, sender_openid: str, group_id: str = "", is_c2c: bool = False
    ) -> bool:
        """判断当前会话是否已开启 chat 模式且满足 OP 权限配置"""
        allowed, _ = self.can_use_chat(sender_openid, group_id=group_id, is_c2c=is_c2c)
        if not allowed:
            return False
        skey = self.get_session_key(sender_openid, group_id, is_c2c)
        session = self._load_session(skey)
        return bool(session.get("active", False))

    def is_image_ocr_enabled(self) -> bool:
        """查询 OP 图像识别(OCR)总开关是否开启"""
        cfg = get_chat_config(self.data_mgr)
        return bool(cfg.get("image_ocr_enabled", True))

    def ocr_image_urls(self, image_urls: list[str]) -> str:
        """对一批图片 URL 执行 OCR 并合并有效文字（自动过滤乱码）"""
        if not image_urls:
            return ""
        results = []
        for idx, url in enumerate(image_urls[:MAX_OCR_IMAGES_PER_MSG], 1):
            text = ocr_image_from_url(url)
            if text:
                if len(image_urls) > 1:
                    results.append(f"[图{idx}] {text}")
                else:
                    results.append(text)
        merged = "\n".join(results).strip()
        if len(merged) > MAX_OCR_TEXT_LEN:
            merged = merged[:MAX_OCR_TEXT_LEN] + "..."
        return merged

    def download_and_cache_images(
        self,
        image_attachments: list[dict[str, Any]],
        sender_openid: str,
        group_id: str = "",
        is_c2c: bool = False,
    ) -> list[dict[str, str]]:
        """下载附件图片并缓存到本地会话图片目录，返回 [{"path": ..., "mime_type": ...}] 供多模态模型直接读取"""
        if not image_attachments:
            return []
        skey = self.get_session_key(sender_openid, group_id, is_c2c)
        safe_skey = re.sub(r"[^A-Za-z0-9_\-]", "_", skey)
        img_dir = os.path.join(self.chat_dir, "images", safe_skey)
        os.makedirs(img_dir, exist_ok=True)

        ext_map = {
            "image/png": ".png",
            "image/jpeg": ".jpg",
            "image/gif": ".gif",
            "image/webp": ".webp",
        }
        saved_items: list[dict[str, str]] = []
        ts_prefix = int(time.time() * 1000)
        for idx, att in enumerate(image_attachments[:MAX_OCR_IMAGES_PER_MSG], 1):
            url = str(att.get("url") or "").strip() if isinstance(att, dict) else str(att or "").strip()
            ct_hint = str(att.get("content_type") or "") if isinstance(att, dict) else ""
            if not url:
                continue
            dl = download_image_from_url(url, content_type_hint=ct_hint)
            if not dl:
                continue
            ext = ext_map.get(dl["mime_type"], ".jpg")
            fname = f"{ts_prefix}_{idx}{ext}"
            fpath = os.path.join(img_dir, fname)
            try:
                with open(fpath, "wb") as f:
                    f.write(dl["bytes"])
                saved_items.append({"path": fpath, "mime_type": dl["mime_type"]})
            except Exception as e:
                _logger.error(f"[ChatVision] 保存图片缓存失败: {e}")

        # 仅保留最近 12 张缓存图片，防止磁盘无限增长
        try:
            all_files = sorted(
                (os.path.join(img_dir, fn) for fn in os.listdir(img_dir)),
                key=lambda p: os.path.getmtime(p),
            )
            for old_f in all_files[:-12]:
                try:
                    os.remove(old_f)
                except Exception:
                    pass
        except Exception:
            pass

        return saved_items

    @staticmethod
    def _load_image_parts(image_refs: list[dict[str, Any]], limit: int = 4) -> list[dict[str, Any]]:
        """从本地缓存路径或内存字典加载可用于 zGemini.chat_gemini 的图片字节列表"""
        loaded: list[dict[str, Any]] = []
        for ref in image_refs or []:
            if len(loaded) >= limit:
                break
            if not isinstance(ref, dict):
                continue
            if isinstance(ref.get("bytes"), (bytes, bytearray)) and ref["bytes"]:
                loaded.append(
                    {
                        "bytes": bytes(ref["bytes"]),
                        "mime_type": str(ref.get("mime_type") or "image/jpeg"),
                    }
                )
                continue
            fpath = str(ref.get("path") or "").strip()
            if fpath and os.path.isfile(fpath):
                try:
                    with open(fpath, "rb") as f:
                        raw = f.read(MAX_OCR_IMAGE_BYTES + 1)
                    if raw and len(raw) <= MAX_OCR_IMAGE_BYTES:
                        loaded.append(
                            {
                                "bytes": raw,
                                "mime_type": str(ref.get("mime_type") or _detect_image_mime(raw)),
                            }
                        )
                except Exception as e:
                    _logger.warning(f"[ChatVision] 读取缓存图片失败 ({fpath}): {e}")
        return loaded

    def append_passive_history(
        self,
        content: str,
        sender_openid: str,
        group_id: str = "",
        is_c2c: bool = False,
        sender_nickname: str = "",
        images: list[dict[str, str]] | None = None,
    ) -> bool:
        """将内容（及可选多模态图片引用）静默写入当前 chat 会话的历史记录中（不触发 AI 回复）"""
        clean_content = strip_qq_faces(content)
        if not clean_content or is_unviewable_message(clean_content):
            return False
        if not self.is_chat_active(sender_openid, group_id=group_id, is_c2c=is_c2c):
            return False

        skey = self.get_session_key(sender_openid, group_id, is_c2c)
        session = self._load_session(skey)
        uid = normalize_id(sender_openid)

        if not is_c2c and group_id:
            display_name = self.get_user_display_name(
                session, uid, fallback_nickname=sender_nickname
            )
            speaker = display_name if display_name else f"群友{uid[-4:]}"
            formatted = f"[{speaker}]: {clean_content}"
        else:
            formatted = clean_content

        history = list(session.get("history", []))
        entry: dict[str, Any] = {
            "role": "user",
            "content": formatted,
            "sender": uid,
            "timestamp": datetime.now().isoformat(),
            "passive": True,
        }
        if images:
            entry["images"] = list(images[:MAX_OCR_IMAGES_PER_MSG])
        history.append(entry)
        max_hist = int(session.get("max_history", MAX_CHAT_HISTORY) or MAX_CHAT_HISTORY)
        if len(history) > max_hist and not session.get("auto_compress", True):
            history = history[-max_hist:]
        session["history"] = history
        self._save_session(skey, session)
        _logger.info(
            f"[ChatSystem] 静默写入聊天记录（不唤起回复） | session={skey} | images={len(images or [])} | history_len={len(history)} | preview={clean_content[:60]!r}"
        )
        return True

    # =========================================================================
    # 上下文压缩与长期记忆提取（支持手动与自动触发）
    # =========================================================================
    def compress_session(
        self,
        session_key: str,
        session: dict[str, Any],
        keep_recent: int = KEEP_RECENT_AFTER_COMPRESS,
        trigger: str = "manual",
    ) -> dict[str, Any]:
        """调用 API 压缩较早的上下文历史并提取长期记忆"""
        history = list(session.get("history", []))
        if len(history) <= keep_recent and trigger == "auto":
            return {"ok": False, "skipped": True, "reason": "history_too_short"}

        if not history:
            return {
                "ok": False,
                "text": "当前没有可压缩的对话记录。",
                "compressed_count": 0,
                "new_memories": [],
                "usage": None,
            }

        # 手动压缩时如果记录条数较少，压缩除最近 4 条以外的全部内容（若不足 4 条则全量压缩）
        if trigger == "manual":
            effective_keep = min(keep_recent, max(0, len(history) - 2)) if len(history) > 4 else 0
        else:
            effective_keep = keep_recent

        to_compress = history[: len(history) - effective_keep] if effective_keep > 0 else history
        remaining = history[len(history) - effective_keep :] if effective_keep > 0 else []

        if not to_compress:
            return {
                "ok": False,
                "text": "当前上下文记录过少，暂不需要压缩。",
                "compressed_count": 0,
                "new_memories": [],
                "usage": None,
            }

        persona = session["persona"]
        existing_memories = list(persona.get("memories", []))
        prev_summary = session.get("history_summary", "")

        _logger.info(
            f"[ChatSystem] 触发上下文压缩 ({trigger}) | session={session_key} | compress={len(to_compress)} | keep={len(remaining)}"
        )

        res = zGemini.compress_memory_gemini(
            history_messages=to_compress,
            existing_memories=existing_memories,
            previous_summary=prev_summary,
            model=zGemini.resolve_model_id(session.get("model")),
        )

        if not res.get("ok"):
            if res.get("error_type") == "quota_exceeded":
                session["quota_cooldown_until"] = time.time() + QUOTA_COOLDOWN_SECONDS
                self._save_session(session_key, session)
            _logger.warning(
                f"[ChatSystem] 上下文压缩失败 ({trigger}) | session={session_key} | err={res.get('error_type')}"
            )
            return {
                "ok": False,
                "text": res.get("text", "上下文压缩失败，请稍后再试~"),
                "compressed_count": 0,
                "new_memories": [],
                "usage": None,
                "error_type": res.get("error_type"),
            }

        prev_summary_clean = str(prev_summary or "").strip()
        summary_chunk = str(res.get("summary_chunk") or "").strip()
        if summary_chunk:
            new_summary = (
                f"{prev_summary_clean}\n{summary_chunk}"
                if prev_summary_clean
                else summary_chunk
            )
        else:
            raw_sum = str(res.get("summary") or "").strip()
            if prev_summary_clean and raw_sum and not raw_sum.startswith(prev_summary_clean):
                new_summary = f"{prev_summary_clean}\n{raw_sum}"
                summary_chunk = raw_sum
            else:
                new_summary = raw_sum or prev_summary_clean
                summary_chunk = raw_sum[len(prev_summary_clean) :].strip() if raw_sum.startswith(prev_summary_clean) else raw_sum

        extracted_memories = res.get("new_memories") or []
        usage = res.get("usage")

        # 去重合并长期记忆
        added_memories = []
        existing_set = set(existing_memories)
        for mem in extracted_memories:
            if mem and mem not in existing_set:
                existing_memories.append(mem)
                existing_set.add(mem)
                added_memories.append(mem)

        if len(existing_memories) > MAX_LONG_TERM_MEMORIES:
            existing_memories = existing_memories[-MAX_LONG_TERM_MEMORIES:]

        persona["memories"] = existing_memories
        session["history_summary"] = new_summary
        session["history"] = remaining
        self._record_usage(session, usage)
        self._save_session(session_key, session)

        _logger.info(
            f"[ChatSystem] 上下文压缩完成 ({trigger}) | session={session_key} | compressed={len(to_compress)} | remain={len(remaining)} | added_memories={len(added_memories)} | usage={zGemini.format_usage_text(usage)}"
        )

        return {
            "ok": True,
            "summary": new_summary,
            "summary_chunk": summary_chunk,
            "compressed_count": len(to_compress),
            "remaining_count": len(remaining),
            "new_memories": added_memories,
            "usage": usage,
        }

    # =========================================================================
    # 对话回复核心逻辑（支持单条或 5s 合并后的多条消息）
    # =========================================================================
    def chat_reply(
        self,
        user_text: str | None = None,
        sender_openid: str = "",
        group_id: str = "",
        is_c2c: bool = False,
        batched_messages: list[dict[str, Any]] | None = None,
        bypass_cooldown: bool = False,
        prebuilt_user_content: str | None = None,
        images: list[dict[str, Any]] | None = None,
    ) -> dict[str, Any]:
        """将非指令文本（或合并消息批次+多模态图片）交由底层模型回复，支持联网搜索、结构化输出、Markdown/Keyboard、错误重试与模型切换"""
        allowed, reason = self.can_use_chat(
            sender_openid, group_id=group_id, is_c2c=is_c2c
        )
        if not allowed:
            _logger.info(
                f"[ChatSystem] 拒绝未授权对话 | is_c2c={is_c2c} | user={normalize_id(sender_openid)} | group={normalize_id(group_id)}"
            )
            return {"ok": False, "text": reason, "usage": None}

        skey = self.get_session_key(sender_openid, group_id, is_c2c)
        session = self._load_session(skey)
        is_group = (not is_c2c) and bool(group_id)

        # 收集本轮携带的多模态图片引用（来自 batched_messages 或 images 参数）
        turn_image_refs: list[dict[str, Any]] = list(images or [])

        # 整理本次待发送的用户输入（自动过滤 QQ 表情标签与不可查看占位消息）
        raw_items: list[dict[str, Any]] = []
        if prebuilt_user_content is not None:
            user_content = str(prebuilt_user_content).strip()
            c2c_user_name = "" if is_group else self.get_user_display_name(session, sender_openid)
            if not user_content and not turn_image_refs:
                return {"ok": False, "text": "", "usage": None, "skipped": True}
        else:
            if batched_messages:
                for item in batched_messages:
                    cleaned = strip_qq_faces(item.get("text", ""))
                    item_imgs = item.get("images") or []
                    if item_imgs:
                        turn_image_refs.extend(item_imgs)
                    if cleaned and not is_unviewable_message(cleaned):
                        raw_items.append(
                            {
                                "sender_openid": item.get("sender_openid") or sender_openid,
                                "sender_nickname": item.get("sender_nickname") or "",
                                "text": cleaned,
                            }
                        )
            elif user_text:
                cleaned = strip_qq_faces(user_text)
                if cleaned and not is_unviewable_message(cleaned):
                    raw_items.append(
                        {
                            "sender_openid": sender_openid,
                            "sender_nickname": "",
                            "text": cleaned,
                        }
                    )

            if not raw_items:
                _logger.info(f"[ChatSystem] 过滤纯表情/空消息/不可查看消息，跳过回复 | session={skey}")
                return {"ok": False, "text": "", "usage": None, "skipped": True}

            # 格式化本轮用户输入
            if is_group:
                formatted_lines = []
                for item in raw_items:
                    uid = normalize_id(item["sender_openid"])
                    display_name = self.get_user_display_name(
                        session, uid, fallback_nickname=item.get("sender_nickname", "")
                    )
                    speaker = display_name if display_name else f"群友{uid[-4:]}"
                    formatted_lines.append(f"[{speaker}]: {item['text']}")
                user_content = "\n".join(formatted_lines)
                c2c_user_name = ""
            else:
                user_content = "\n".join([item["text"] for item in raw_items])
                fallback_nick = raw_items[-1].get("sender_nickname", "") if raw_items else ""
                c2c_user_name = self.get_user_display_name(
                    session, sender_openid, fallback_nickname=fallback_nick
                )

        now_ts = time.time()
        cooldown_until = float(session.get("quota_cooldown_until", 0) or 0)
        if not bypass_cooldown and now_ts < cooldown_until:
            remain = int(cooldown_until - now_ts) + 1
            session["pending_retry"] = {
                "user_content": user_content,
                "sender_openid": normalize_id(sender_openid),
                "group_id": normalize_id(group_id),
                "is_c2c": bool(is_c2c),
                "images": turn_image_refs[:MAX_OCR_IMAGES_PER_MSG],
                "timestamp": datetime.now().isoformat(),
            }
            self._save_session(skey, session)
            _logger.info(f"[ChatSystem] 会话处于额度冷却中 | session={skey} | remain={remain}s")
            return _build_error_reply_with_keyboard(
                f"刚刚聊太累啦，还在回气中（约 {remain} 秒后恢复，也可直接点击重试或切换模型~）",
                error_type="quota_exceeded",
            )

        max_hist = int(session.get("max_history", MAX_CHAT_HISTORY) or MAX_CHAT_HISTORY)
        history = list(session.get("history", []))

        # 检查是否需要自动压缩上下文（达到 200 条上限时自动触发）
        if session.get("auto_compress", True) and len(history) >= max_hist:
            comp_res = self.compress_session(
                skey, session, keep_recent=KEEP_RECENT_AFTER_COMPRESS, trigger="auto"
            )
            if comp_res.get("ok"):
                history = list(session.get("history", []))
            else:
                # 压缩失败时降级裁剪，避免上下文无限增长
                history = history[-max_hist:]

        # 将历史记录转为 API 消息（同时为最近几条带图片的历史消息附带多模态图片字节，总量上限 4 张）
        recent_slice = history[-max_hist:]
        vision_enabled = self.is_image_ocr_enabled()
        remaining_img_budget = MAX_OCR_IMAGES_PER_MSG if vision_enabled else 0
        # 优先把图片额度留给本轮附带的图片
        turn_img_parts = (
            self._load_image_parts(turn_image_refs, limit=remaining_img_budget)
            if remaining_img_budget > 0
            else []
        )
        remaining_img_budget = max(0, remaining_img_budget - len(turn_img_parts))

        # 找出最近 6 条历史里带有图片缓存的索引（通常是刚发完纯图片接着发文字提问）
        hist_img_map: dict[int, list[dict[str, Any]]] = {}
        if remaining_img_budget > 0 and recent_slice:
            tail_start = max(0, len(recent_slice) - 6)
            for idx in range(len(recent_slice) - 1, tail_start - 1, -1):
                if remaining_img_budget <= 0:
                    break
                m_imgs = recent_slice[idx].get("images") or []
                if m_imgs:
                    parts = self._load_image_parts(m_imgs, limit=remaining_img_budget)
                    if parts:
                        hist_img_map[idx] = parts
                        remaining_img_budget -= len(parts)

        messages_for_api: list[dict[str, Any]] = []
        for idx, m in enumerate(recent_slice):
            role = m.get("role", "user")
            content = m.get("content", "")
            if role == "user":
                ts_prefix = _format_ts_prefix(m.get("timestamp", ""))
                entry_api: dict[str, Any] = {"role": role, "content": f"{ts_prefix}{content}"}
                if idx in hist_img_map:
                    entry_api["images"] = hist_img_map[idx]
                messages_for_api.append(entry_api)
            else:
                messages_for_api.append({"role": role, "content": content})

        now_dt = datetime.now()
        current_time_str = zGemini.format_current_time_context(now_dt)
        latest_msg_entry: dict[str, Any] = {
            "role": "user",
            "content": (
                f"【最新消息 | {now_dt.strftime('%Y-%m-%d %H:%M')}】"
                f"（请重点直接回应以下最新发言，历史消息仅作背景参考）\n{user_content}"
            ),
        }
        if turn_img_parts:
            latest_msg_entry["images"] = turn_img_parts
        messages_for_api.append(latest_msg_entry)

        persona_cfg = session.get("persona", {})
        cur_mood = str(session.get("mood") or DEFAULT_MOOD)
        cur_affection = max(0, min(100, int(session.get("affection", DEFAULT_AFFECTION))))
        cur_scene = str(session.get("forced_scene") or "")
        effective_model = zGemini.resolve_model_id(session.get("model"))
        cur_thinking = zGemini.normalize_thinking_level(session.get("thinking_level")) or "default"
        use_search = bool(session.get("search_enabled", True))
        use_struct = bool(session.get("structured_output", True))
        system_instruction = zGemini.build_system_instruction(
            persona_cfg=persona_cfg,
            user_name=c2c_user_name,
            history_summary=session.get("history_summary", ""),
            is_group=is_group,
            current_time=current_time_str,
            mood=cur_mood,
            affection=cur_affection,
            affection_label=affection_to_label(cur_affection),
            forced_scene=cur_scene,
            structured_output=use_struct,
            enable_search=use_search,
        )

        _logger.info(
            f"[ChatSystem] 发起对话 | session={skey} | model={effective_model} | thinking={cur_thinking} | search={use_search} | struct={use_struct} | imgs={len(turn_img_parts)}+{sum(len(v) for v in hist_img_map.values())} | batch_size={len(raw_items) or 1} | history_len={len(history)} | mood={cur_mood} | affection={cur_affection} | scene={cur_scene or '自由'} | input_len={len(user_content)}"
        )

        result = zGemini.chat_gemini(
            messages=messages_for_api,
            system_instruction=system_instruction,
            model=effective_model,
            thinking_level=cur_thinking,
            enable_search=use_search,
            structured_output=use_struct,
        )

        if result.get("ok"):
            parsed = parse_ai_reply_markup(
                result.get("text", ""), structured_data=result.get("structured")
            )
            reply_text = parsed["text"]
            usage = result.get("usage")
            now_iso = now_dt.isoformat()

            user_hist_entry: dict[str, Any] = {
                "role": "user",
                "content": user_content,
                "sender": normalize_id(sender_openid),
                "timestamp": now_iso,
            }
            if turn_image_refs:
                user_hist_entry["images"] = [
                    {"path": r["path"], "mime_type": r.get("mime_type", "image/jpeg")}
                    for r in turn_image_refs[:MAX_OCR_IMAGES_PER_MSG]
                    if isinstance(r, dict) and r.get("path")
                ]
            history.append(user_hist_entry)
            history.append(
                {
                    "role": "assistant",
                    "content": reply_text,
                    "sender": "BOT",
                    "timestamp": now_iso,
                }
            )

            # 写入历史、应用结构化心情/好感度微调、清空待重试缓存并更新活跃/打招呼时间
            session["history"] = history
            if parsed.get("mood"):
                session["mood"] = parsed["mood"]
            aff_delta = parsed.get("affection_delta")
            if aff_delta is None:
                aff_delta = 1
            session["affection"] = max(0, min(100, cur_affection + aff_delta))
            session["pending_retry"] = None
            session["quota_cooldown_until"] = 0
            session["last_user_active_at"] = now_ts
            if session.get("greeting_enabled", True):
                if parsed.get("next_greet_minutes"):
                    session["next_greet_at"] = now_ts + parsed["next_greet_minutes"] * 60
                elif float(session.get("next_greet_at", 0.0) or 0.0) <= now_ts:
                    session["next_greet_at"] = now_ts + DEFAULT_GREET_MINUTES * 60
            self._record_usage(session, usage)

            # 若本轮写入后超过上限且未开启自动压缩，做硬裁剪保护
            if len(session["history"]) > max_hist and not session.get("auto_compress", True):
                session["history"] = session["history"][-max_hist:]

            self._save_session(skey, session)
            if result.get("auto_recovered"):
                _logger.info(
                    f"[ChatSystem] 本轮已通过备用模型自动恢复 | session={skey} | used_model={result.get('used_model')}"
                )
            _logger.info(
                f"[ChatSystem] 对话完成 | session={skey} | msg_type={parsed['msg_type']} | has_kb={bool(parsed['keyboard'])} | mood={session['mood']} | aff={session['affection']} | reply_len={len(reply_text)} | history_len={len(session['history'])} | usage={zGemini.format_usage_text(usage)}"
            )
            res_dict: dict[str, Any] = {
                "ok": True,
                "text": reply_text,
                "content": reply_text,
                "msg_type": parsed["msg_type"],
                "usage": usage,
                "grounding": result.get("grounding"),
            }
            if parsed["keyboard"]:
                res_dict["keyboard"] = parsed["keyboard"]
            return res_dict

        # 错误处理：记录待重试消息，返回带 keyboard 的提示
        err_type = result.get("error_type")
        if err_type == "quota_exceeded":
            session["quota_cooldown_until"] = time.time() + QUOTA_COOLDOWN_SECONDS
            _logger.warning(
                f"[ChatSystem] 触发 API 额度上限，进入 {QUOTA_COOLDOWN_SECONDS}s 冷却 | session={skey}"
            )
        session["pending_retry"] = {
            "user_content": user_content,
            "sender_openid": normalize_id(sender_openid),
            "group_id": normalize_id(group_id),
            "is_c2c": bool(is_c2c),
            "images": [
                {"path": r["path"], "mime_type": r.get("mime_type", "image/jpeg")}
                for r in turn_image_refs[:MAX_OCR_IMAGES_PER_MSG]
                if isinstance(r, dict) and r.get("path")
            ],
            "timestamp": datetime.now().isoformat(),
        }
        self._save_session(skey, session)

        return _build_error_reply_with_keyboard(
            result.get("text", "刚刚走神了一下，可以点下方按钮重试或切换模型~"),
            error_type=err_type,
        )

    # =========================================================================
    # 主动打招呼（由 AI 自主决定下次打招呼时间，请求失败则放弃）
    # =========================================================================
    def _parse_session_key(self, session_key: str) -> tuple[bool, str]:
        """从 session_key 解析 (is_c2c, target_id)"""
        if session_key.startswith("c2c_"):
            return True, session_key[4:]
        if session_key.startswith("group_"):
            return False, session_key[6:]
        return True, session_key

    def get_due_greeting_sessions(self, now_ts: float | None = None) -> list[str]:
        """扫描已持久化与内存中的活跃会话，找出到达主动打招呼时间的 session_key 列表"""
        now = float(now_ts if now_ts is not None else time.time())
        keys = set(self._sessions.keys())
        try:
            if os.path.isdir(self.chat_dir):
                for fname in os.listdir(self.chat_dir):
                    if fname.endswith(".json"):
                        keys.add(fname[:-5])
        except Exception as e:
            _logger.warning(f"[ChatGreet] 扫描会话目录失败: {e}")

        due: list[str] = []
        for skey in sorted(keys):
            session = self._load_session(skey)
            if not session.get("active", False):
                continue
            if not session.get("greeting_enabled", True):
                continue
            next_at = float(session.get("next_greet_at", 0.0) or 0.0)
            if next_at > 0 and now >= next_at:
                due.append(skey)
        return due

    def generate_proactive_greeting(
        self, session_key: str, force: bool = False
    ) -> dict[str, Any]:
        """生成一条主动打招呼消息，并由 AI 决定下次打招呼的时间；请求失败则直接放弃"""
        is_c2c, target_id = self._parse_session_key(session_key)
        sender_openid = target_id if is_c2c else ""
        group_id = "" if is_c2c else target_id

        allowed, reason = self.can_use_chat(
            sender_openid=sender_openid, group_id=group_id, is_c2c=is_c2c
        )
        if not allowed:
            return {"ok": False, "abandoned": True, "reason": reason}

        session = self._load_session(session_key)
        if not force and (
            not session.get("active", False) or not session.get("greeting_enabled", True)
        ):
            return {"ok": False, "abandoned": True, "reason": "inactive_or_disabled"}

        now_ts = time.time()
        now_dt = datetime.now()
        current_time_str = zGemini.format_current_time_context(now_dt)
        is_group = not is_c2c
        c2c_user_name = "" if is_group else self.get_user_display_name(session, target_id)

        max_hist = int(session.get("max_history", MAX_CHAT_HISTORY) or MAX_CHAT_HISTORY)
        history = list(session.get("history", []))
        recent_for_api = []
        for m in history[-min(30, max_hist) :]:
            role = m.get("role", "user")
            content = m.get("content", "")
            if role == "user":
                recent_for_api.append({"role": role, "content": f"{_format_ts_prefix(m.get('timestamp', ''))}{content}"})
            else:
                recent_for_api.append({"role": role, "content": content})

        greet_trigger = (
            f"【系统触发：主动打招呼 | 当前时间 {current_time_str}】\n"
            "现在有一段时间没聊了，请顺着当前现实时间（比如早安/饭点/摸鱼/深夜等）、你现在的心情、好感度和当前场景，"
            "发一句轻松自然、不尴尬、不刻意的主动打招呼或随口分享一个小念头（1~2 句即可，像朋友突然冒个泡）。\n"
            "同时，请你在回复最末尾附加标签 `<next_greet_minutes>整数</next_greet_minutes>`，"
            f"由你自主决定下一次主动打招呼的间隔分钟数（范围 {MIN_GREET_MINUTES}~{MAX_GREET_MINUTES}，例如白天常聊可设 180~360，深夜可设 480~720 避开睡觉时间）。"
        )
        recent_for_api.append({"role": "user", "content": greet_trigger})

        persona_cfg = session.get("persona", {})
        cur_mood = str(session.get("mood") or DEFAULT_MOOD)
        cur_affection = max(0, min(100, int(session.get("affection", DEFAULT_AFFECTION))))
        cur_scene = str(session.get("forced_scene") or "")
        effective_model = zGemini.resolve_model_id(session.get("model"))
        cur_thinking = zGemini.normalize_thinking_level(session.get("thinking_level")) or "default"
        use_search = bool(session.get("search_enabled", True))
        use_struct = bool(session.get("structured_output", True))
        system_instruction = zGemini.build_system_instruction(
            persona_cfg=persona_cfg,
            user_name=c2c_user_name,
            history_summary=session.get("history_summary", ""),
            is_group=is_group,
            current_time=current_time_str,
            mood=cur_mood,
            affection=cur_affection,
            affection_label=affection_to_label(cur_affection),
            forced_scene=cur_scene,
            structured_output=use_struct,
            enable_search=use_search,
        )

        _logger.info(
            f"[ChatGreet] 触发主动打招呼请求 | session={session_key} | model={effective_model} | thinking={cur_thinking} | search={use_search} | struct={use_struct}"
        )
        result = zGemini.chat_gemini(
            messages=recent_for_api,
            system_instruction=system_instruction,
            model=effective_model,
            thinking_level=cur_thinking,
            enable_search=use_search,
            structured_output=use_struct,
        )

        if not result.get("ok"):
            # 请求失败则放弃本次打招呼，延后下次检查避免死循环
            session["next_greet_at"] = now_ts + DEFAULT_GREET_MINUTES * 60
            self._save_session(session_key, session)
            _logger.warning(
                f"[ChatGreet] 主动打招呼请求失败，已放弃本次打招呼 | session={session_key} | err={result.get('error_type')}"
            )
            return {
                "ok": False,
                "abandoned": True,
                "error_type": result.get("error_type"),
            }

        parsed = parse_ai_reply_markup(
            result.get("text", ""), structured_data=result.get("structured")
        )
        reply_text = parsed["text"]
        if not reply_text:
            session["next_greet_at"] = now_ts + DEFAULT_GREET_MINUTES * 60
            self._save_session(session_key, session)
            _logger.warning(f"[ChatGreet] 主动打招呼返回空内容，已放弃 | session={session_key}")
            return {"ok": False, "abandoned": True}

        next_mins = parsed["next_greet_minutes"] or DEFAULT_GREET_MINUTES
        session["last_greet_at"] = now_ts
        session["next_greet_at"] = now_ts + next_mins * 60
        history.append(
            {
                "role": "assistant",
                "content": reply_text,
                "sender": "BOT",
                "timestamp": now_dt.isoformat(),
                "proactive_greeting": True,
            }
        )
        session["history"] = history
        self._record_usage(session, result.get("usage"))
        self._save_session(session_key, session)

        _logger.info(
            f"[ChatGreet] 主动打招呼生成成功 | session={session_key} | next_in={next_mins}min | preview={reply_text[:40]!r}"
        )
        res_dict: dict[str, Any] = {
            "ok": True,
            "text": reply_text,
            "content": reply_text,
            "msg_type": parsed["msg_type"],
            "is_c2c": is_c2c,
            "target_id": target_id,
            "next_greet_minutes": next_mins,
            "usage": result.get("usage"),
        }
        if parsed["keyboard"]:
            res_dict["keyboard"] = parsed["keyboard"]
        return res_dict

    # =========================================================================
    # #chat 指令分发处理
    # =========================================================================
    def handle_command(
        self,
        parts: list[str],
        sender_openid: str,
        group_id: str = "",
        is_c2c: bool = False,
    ) -> dict | str:
        """处理 #chat 开头的所有子指令"""
        sub = parts[1].lower() if len(parts) > 1 else "status"
        skey = self.get_session_key(sender_openid, group_id, is_c2c)
        session = self._load_session(skey)
        _logger.info(
            f"[ChatSystem] 收到 #chat 指令 | session={skey} | user={normalize_id(sender_openid)} | sub={sub}"
        )

        # 1. #chat start
        if sub in ("start", "on", "开启"):
            allowed, reason = self.can_use_chat(
                sender_openid, group_id=group_id, is_c2c=is_c2c
            )
            if not allowed:
                return _format_md(reason)

            session["active"] = True
            if session.get("greeting_enabled", True) and float(session.get("next_greet_at", 0.0) or 0.0) <= time.time():
                session["next_greet_at"] = time.time() + DEFAULT_GREET_MINUTES * 60
            self._save_session(skey, session)

            persona = session["persona"]
            role_name = persona.get("name", "小肥鱼")
            scope_text = "私聊" if (is_c2c or not group_id) else "当前群聊"
            content = (
                f"🐟 **已开启{scope_text}聊天模式！**\n"
                f"• 当前独立角色：**{role_name}**（上下文上限 `{session.get('max_history', MAX_CHAT_HISTORY)}` 条）\n"
                "• 直接发送非指令消息即可聊天（5 秒内连续发言会自动合并发送，纯表情不计入记录）\n"
                "• 发送 `#chat myname <你的名字>` 可自定义你自己的名字\n"
                "• 发送 `#chat stop` 可随时退出聊天模式"
            )
            kb = [
                [("🎭切换人设", "#chat persona list"), ("🧠记忆管理", "#chat memory list")],
                [("🗜️压缩记忆", "#chat compress"), ("🛑停止聊天", "#chat stop")],
            ]
            return _format_md(content, kb)

        # 2. #chat stop
        if sub in ("stop", "off", "停止", "关闭"):
            session["active"] = False
            self._save_session(skey, session)
            content = "🛑 **已停止当前聊天模式。**\n普通消息将不再自动回复，随时可发送 `#chat start` 重新开启。"
            kb = [[("🚀重新开启", "#chat start"), ("📊聊天状态", "#chat status")]]
            return _format_md(content, kb)

        # 3. #chat status / #chat
        if sub in ("status", "info", "状态"):
            return self._render_status(session, sender_openid, group_id, is_c2c)

        # 4. #chat myname / #chat name / #chat 名字 / #chat 昵称（用户自定义自己的名字）
        if sub in ("myname", "name", "名字", "昵称"):
            new_name = " ".join(parts[2:]).strip()
            if not new_name:
                cur_name = self.get_user_display_name(session, sender_openid) or "未设置"
                return _format_md(
                    f"🏷️ **你的当前自定义名字**：`{cur_name}`\n"
                    "发送 `#chat myname <你的名字>` 即可修改，例如：`#chat myname 指挥官`"
                )
            saved_name = self.set_user_display_name(skey, session, sender_openid, new_name)
            return _format_md(f"✅ 已将你的名字设置为：**{saved_name}**")

        # 5. #chat compress / #chat 压缩（手动调用 API 压缩上下文并提取长期记忆）
        if sub in ("compress", "压缩", "总结"):
            allowed, reason = self.can_use_chat(
                sender_openid, group_id=group_id, is_c2c=is_c2c
            )
            if not allowed:
                return _format_md(reason)

            comp_res = self.compress_session(
                skey, session, keep_recent=KEEP_RECENT_AFTER_COMPRESS, trigger="manual"
            )
            if not comp_res.get("ok"):
                return _format_md(f"⚠️ {comp_res.get('text', '压缩失败')}")

            new_mems = comp_res.get("new_memories") or []
            mem_block = (
                "\n".join([f"  - {m}" for m in new_mems])
                if new_mems
                else "  *(本次未提取到新的长期记忆)*"
            )
            summary_display = comp_res.get("summary_chunk") or comp_res.get("summary", "")
            content = (
                "🗜️ **【上下文压缩完成（已追加到摘要）】**\n"
                f"• 已压缩记录：`{comp_res.get('compressed_count', 0)}` 条 | 保留近期记录：`{comp_res.get('remaining_count', 0)}` 条\n"
                f"• 本次 Token 消耗：`{zGemini.format_usage_text(comp_res.get('usage'))}`\n"
                f"• 新提取的长期记忆（{len(new_mems)} 条）：\n{mem_block}\n"
                f"• 本次追加摘要：\n> {summary_display}"
            )
            return _format_md(content, [[("🧠记忆列表", "#chat memory list"), ("📊聊天状态", "#chat status")]])

        # 6. #chat auto_compress on/off（开关自动压缩）
        if sub in ("auto_compress", "autocompress", "自动压缩"):
            flag = parts[2].lower() if len(parts) > 2 else ""
            if flag in ("on", "true", "1", "开启"):
                session["auto_compress"] = True
                self._save_session(skey, session)
                return _format_md("🟢 **已开启自动压缩**：上下文达到上限时将自动压缩并提取长期记忆。")
            if flag in ("off", "false", "0", "关闭"):
                session["auto_compress"] = False
                self._save_session(skey, session)
                return _format_md("🔴 **已关闭自动压缩**：上下文达到上限时将直接滑动裁剪旧记录。")
            cur = "🟢 开启" if session.get("auto_compress", True) else "🔴 关闭"
            return _format_md(f"🗜️ 当前自动压缩状态：{cur}\n用法：`#chat auto_compress on` 或 `#chat auto_compress off`")

        # 7. #chat clear / #chat reset
        if sub in ("clear", "reset", "清空", "重置"):
            session["history"] = []
            session["history_summary"] = ""
            if len(parts) > 2 and parts[2].lower() == "all":
                default_p = zGemini.PRESET_PERSONAS["default"]
                session["persona"]["preset"] = "default"
                session["persona"]["name"] = default_p["name"]
                session["persona"]["custom_persona"] = ""
                session["persona"]["user_call"] = ""
                self._save_session(skey, session)
                return _format_md(
                    "♻️ **已清空对话上下文与摘要，并重置人设为默认配置**（长期记忆已保留）。",
                    [[("📊状态", "#chat status"), ("🚀开启聊天", "#chat start")]],
                )
            self._save_session(skey, session)
            return _format_md(
                "🧹 **已清空当前对话上下文与历史摘要**（长期记忆已保留），可以开启新话题啦！",
                [[("📊状态", "#chat status"), ("🚀开启聊天", "#chat start")]],
            )

        # 8. #chat token
        if sub in ("token", "tokens", "消耗"):
            last_u = session.get("last_usage") or zGemini.get_last_token_usage()
            total_u = session.get("total_usage", {})
            last_str = zGemini.format_usage_text(last_u)
            content = (
                "🪙 **【Token 消耗查询】**\n"
                f"• 最近单次消耗：`{last_str}`\n"
                f"• 累计调用次数：`{total_u.get('calls', 0)}` 次\n"
                f"• 累计输入 Token：`{total_u.get('prompt_tokens', 0)}`\n"
                f"• 累计输出 Token：`{total_u.get('candidates_tokens', 0)}`\n"
                f"• 累计总计 Token：`{total_u.get('total_tokens', 0)}`"
            )
            return _format_md(content, [[("📊聊天状态", "#chat status"), ("🔄刷新", "#chat token")]])

        # 9. #chat persona / #chat 人设
        if sub in ("persona", "人设", "role"):
            return self._handle_persona_cmd(parts[2:], skey, session)

        # 10. #chat memory / #chat 记忆
        if sub in ("memory", "mem", "记忆", "印象"):
            return self._handle_memory_cmd(parts[2:], skey, session)

        # 10.5 #chat mood / #chat 心情
        if sub in ("mood", "心情"):
            arg_str = " ".join(parts[2:]).strip()
            if not arg_str:
                cur_mood = session.get("mood") or DEFAULT_MOOD
                return _format_md(
                    f"🎭 **当前心情**：`{cur_mood}`\n"
                    "发送 `#chat mood <心情>` 可设置心情（如：`#chat mood 开心`、`#chat mood 慵懒`），发送 `#chat mood reset` 恢复默认。",
                    [[("😊开心", "#chat mood 开心"), ("😌平静", "#chat mood 平静"), ("😴慵懒", "#chat mood 慵懒")]],
                )
            if arg_str.lower() in ("reset", "default", "重置", "默认"):
                new_mood = DEFAULT_MOOD
            else:
                new_mood = arg_str[:20]
            session["mood"] = new_mood
            self._append_context_note(
                skey, session, f"[状态变化：当前心情变为「{new_mood}」]", sender_openid
            )
            _logger.info(f"[ChatSystem] 切换心情 | session={skey} | mood={new_mood}")
            return _format_md(f"✅ 已将当前心情设为：**{new_mood}**（已记入聊天上下文）")

        # 10.6 #chat affection / #chat 好感 / #chat 好感度
        if sub in ("affection", "like", "好感", "好感度"):
            arg_str = parts[2].strip() if len(parts) > 2 else ""
            cur_aff = int(session.get("affection", DEFAULT_AFFECTION))
            if not arg_str:
                return _format_md(
                    f"💖 **当前好感度**：`{cur_aff}/100`（关系阶段：**{affection_to_label(cur_aff)}**）\n"
                    "发送 `#chat affection <0-100>` 可调整数值，发送 `#chat affection reset` 重置为 50。"
                )
            if arg_str.lower() in ("reset", "default", "重置", "默认"):
                new_aff = DEFAULT_AFFECTION
            elif arg_str.lstrip("+-").isdigit():
                val = int(arg_str)
                if arg_str.startswith(("+", "-")):
                    new_aff = max(0, min(100, cur_aff + val))
                else:
                    new_aff = max(0, min(100, val))
            else:
                return _format_md("⚠️ 请输入 0~100 的整数或 `+5`/`-5`，例如：`#chat affection 75`")
            session["affection"] = new_aff
            label = affection_to_label(new_aff)
            self._append_context_note(
                skey, session, f"[状态变化：当前好感度变为 {new_aff}/100（{label}）]", sender_openid
            )
            _logger.info(f"[ChatSystem] 调整好感度 | session={skey} | affection={new_aff}")
            return _format_md(f"💖 已将好感度调整为：**{new_aff}/100**（{label}，已记入聊天上下文）")

        # 10.7 #chat scene / #chat 场景（强制切换场景，支持取消）
        if sub in ("scene", "场景"):
            scene_arg = " ".join(parts[2:]).strip()
            if not scene_arg:
                cur_scene = session.get("forced_scene") or ""
                if cur_scene:
                    return _format_md(
                        f"🎬 **当前强制场景（已锁定）**：\n> {cur_scene}\n\n"
                        "发送 `#chat scene <新场景>` 切换，或发送 `#chat scene off` 取消强制场景。",
                        [[("🔓取消强制场景", "#chat scene off"), ("📊聊天状态", "#chat status")]],
                    )
                return _format_md(
                    "🎬 **当前场景模式**：自由/灵活日常场景（未锁定）\n"
                    "发送 `#chat scene <场景描述>` 可强制切换场景，例如：`#chat scene 深夜海边散步`",
                    [[("📊聊天状态", "#chat status")]],
                )
            if scene_arg.lower() in ("off", "cancel", "clear", "none", "reset", "取消", "关闭", "自由", "默认"):
                session["forced_scene"] = ""
                self._append_context_note(
                    skey, session, "[场景切换已取消：恢复自由灵活日常场景]", sender_openid
                )
                _logger.info(f"[ChatSystem] 取消强制场景 | session={skey}")
                return _format_md(
                    "🔓 **已取消强制场景**，恢复自由灵活的日常场景模式（已记入聊天上下文）。",
                    [[("📊聊天状态", "#chat status")]],
                )
            new_scene = scene_arg[:120]
            session["forced_scene"] = new_scene
            self._append_context_note(
                skey, session, f"[强制场景切换：当前场景已切换为「{new_scene}」]", sender_openid
            )
            _logger.info(f"[ChatSystem] 强制切换场景 | session={skey} | scene={new_scene}")
            return _format_md(
                f"🎬 **已强制切换场景**：\n> {new_scene}\n\n（已记入聊天上下文，随时可发送 `#chat scene off` 取消）",
                [[("🔓取消强制场景", "#chat scene off"), ("📊聊天状态", "#chat status")]],
            )

        # 10.8 #chat retry / #chat 重试（重试上次因限额/超时/限制失败的消息）
        if sub in ("retry", "重试"):
            pending = session.get("pending_retry")
            if not isinstance(pending, dict) or not pending.get("user_content"):
                return _format_md("ℹ️ 当前没有待重试的失败消息哦~")
            _logger.info(f"[ChatSystem] 执行 #chat retry | session={skey}")
            res = self.chat_reply(
                sender_openid=pending.get("sender_openid") or sender_openid,
                group_id=pending.get("group_id") or group_id,
                is_c2c=bool(pending.get("is_c2c", is_c2c)),
                bypass_cooldown=True,
                prebuilt_user_content=pending["user_content"],
                images=pending.get("images") or None,
            )
            if isinstance(res, dict) and (res.get("msg_type") == 2 or res.get("keyboard")):
                return res
            return res.get("text", "") if isinstance(res, dict) else str(res)

        # 10.9 #chat model / #chat 模型（列出与切换可用模型，默认 MODEL）
        if sub in ("model", "models", "模型", "线路"):
            return self._handle_model_cmd(parts[2:], skey, session)

        # 10.95 #chat think / #chat 思考（切换思考强度）
        if sub in ("think", "thinking", "effort", "思考", "思考强度"):
            return self._handle_thinking_cmd(parts[2:], skey, session)

        # 10.96 #chat search / #chat 联网（联网搜索开关）
        if sub in ("search", "web", "联网", "搜索", "联网搜索"):
            s_act = parts[2].lower() if len(parts) > 2 else "status"
            if s_act in ("on", "start", "1", "true", "开启"):
                session["search_enabled"] = True
                self._save_session(skey, session)
                return _format_md("🌐 **已开启联网搜索！** 需要查询实时资讯、天气、新闻或外部事实时将自动联网检索。")
            if s_act in ("off", "stop", "0", "false", "关闭"):
                session["search_enabled"] = False
                self._save_session(skey, session)
                return _format_md("🔴 **已关闭联网搜索。**")
            enabled = bool(session.get("search_enabled", True))
            kb = [[("🔴关闭联网" if enabled else "🟢开启联网", "#chat search off" if enabled else "#chat search on"), ("📊聊天状态", "#chat status")]]
            return _format_md(
                f"🌐 **【联网搜索状态】**\n"
                f"• 当前状态：{'🟢 已开启' if enabled else '🔴 已关闭'}\n"
                "• 用法：`#chat search on` / `#chat search off`",
                kb,
            )

        # 10.97 #chat struct / #chat json / #chat 结构化（AI 结构化 JSON 输出开关）
        if sub in ("struct", "structured", "json", "结构化", "结构化输出"):
            j_act = parts[2].lower() if len(parts) > 2 else "status"
            if j_act in ("on", "start", "1", "true", "开启"):
                session["structured_output"] = True
                self._save_session(skey, session)
                return _format_md("🧩 **已开启 AI 结构化输出！** 回复、心情/好感微调、快捷按钮与打招呼计划将通过 JSON Schema 稳定输出。")
            if j_act in ("off", "stop", "0", "false", "关闭"):
                session["structured_output"] = False
                self._save_session(skey, session)
                return _format_md("🔴 **已关闭 AI 结构化输出**（切换为纯文本自由回复模式）。")
            enabled = bool(session.get("structured_output", True))
            kb = [[("🔴关闭结构化" if enabled else "🟢开启结构化", "#chat struct off" if enabled else "#chat struct on"), ("📊聊天状态", "#chat status")]]
            return _format_md(
                f"🧩 **【结构化输出状态】**\n"
                f"• 当前状态：{'🟢 已开启' if enabled else '🔴 已关闭'}\n"
                "• 能力：稳定分离正文、动态心情/好感度微调、按钮与下次打招呼时间\n"
                "• 用法：`#chat struct on` / `#chat struct off`",
                kb,
            )

        # 10.10 #chat greet / #chat 打招呼（主动打招呼开关与状态）
        if sub in ("greet", "greeting", "打招呼", "问候"):
            g_act = parts[2].lower() if len(parts) > 2 else "status"
            if g_act in ("on", "start", "1", "true", "开启"):
                session["greeting_enabled"] = True
                if float(session.get("next_greet_at", 0.0) or 0.0) <= time.time():
                    session["next_greet_at"] = time.time() + DEFAULT_GREET_MINUTES * 60
                self._save_session(skey, session)
                return _format_md("🟢 **已开启主动打招呼！** 下次打招呼时间将由 AI 结合当前时间与聊天气氛自主决定。")
            if g_act in ("off", "stop", "0", "false", "关闭"):
                session["greeting_enabled"] = False
                self._save_session(skey, session)
                return _format_md("🔴 **已关闭主动打招呼。**")
            if g_act in ("now", "test", "立即"):
                res = self.generate_proactive_greeting(skey, force=True)
                if not res.get("ok"):
                    return _format_md("⚠️ 本次主动打招呼请求失败，已自动放弃。")
                if res.get("msg_type") == 2 or res.get("keyboard"):
                    return res
                return res.get("text", "")
            enabled = bool(session.get("greeting_enabled", True))
            next_at = float(session.get("next_greet_at", 0.0) or 0.0)
            next_str = (
                datetime.fromtimestamp(next_at).strftime("%Y-%m-%d %H:%M")
                if next_at > 0
                else "待安排"
            )
            kb = [
                [
                    ("🔴关打招呼" if enabled else "🟢开打招呼", "#chat greet off" if enabled else "#chat greet on"),
                    ("👋现在打招呼", "#chat greet now"),
                ]
            ]
            return _format_md(
                f"👋 **【主动打招呼状态】**\n"
                f"• 开关状态：{'🟢 已开启' if enabled else '🔴 已关闭'}\n"
                f"• 下次预计时间：`{next_str}`（由 AI 自主决定，请求失败自动放弃）\n"
                "• 用法：`#chat greet on/off` 或 `#chat greet now`",
                kb,
            )

        # 11. #chat help
        if sub in ("help", "?", "帮助"):
            return self._render_help()

        # 其他情况：将 #chat 后面的内容直接作为一句话聊一聊
        direct_text = " ".join(parts[1:]).strip()
        if direct_text:
            res = self.chat_reply(
                user_text=direct_text,
                sender_openid=sender_openid,
                group_id=group_id,
                is_c2c=is_c2c,
            )
            if isinstance(res, dict) and (res.get("msg_type") == 2 or res.get("keyboard")):
                return res
            return res.get("text", "")

        return self._render_help()

    def _render_status(
        self, session: dict, sender_openid: str, group_id: str, is_c2c: bool
    ) -> dict:
        allowed, reason = self.can_use_chat(
            sender_openid, group_id=group_id, is_c2c=is_c2c
        )
        active = bool(session.get("active", False))
        persona = session["persona"]
        last_u = session.get("last_usage")
        total_u = session.get("total_usage", {})
        max_hist = int(session.get("max_history", MAX_CHAT_HISTORY) or MAX_CHAT_HISTORY)
        mode_badge = "🟢 已开启" if active else "⚪ 未开启"
        perm_badge = "✅ 已授权" if allowed else f"❌ 未授权 ({reason})"
        auto_comp_badge = "🟢 开启" if session.get("auto_compress", True) else "🔴 关闭"
        custom_flag = (
            "自定义人设"
            if persona.get("custom_persona")
            else f"预设: {persona.get('preset', 'default')}"
        )
        my_name = self.get_user_display_name(session, sender_openid) or "未设置"
        scope_label = "私聊独立鱼" if (is_c2c or not group_id) else "群聊独立鱼"
        cur_mood = session.get("mood") or DEFAULT_MOOD
        cur_aff = int(session.get("affection", DEFAULT_AFFECTION))
        cur_scene = session.get("forced_scene") or "自由/灵活日常"
        cur_model = zGemini.get_model_display_name(session.get("model"))
        cur_thinking = zGemini.get_thinking_display_name(session.get("thinking_level"))
        search_badge = "🟢 开启" if session.get("search_enabled", True) else "🔴 关闭"
        struct_badge = "🟢 开启" if session.get("structured_output", True) else "🔴 关闭"
        vision_badge = "🟢 多模态直传" if self.is_image_ocr_enabled() else "🔴 已关闭"
        greet_on = bool(session.get("greeting_enabled", True))
        next_greet_at = float(session.get("next_greet_at", 0.0) or 0.0)
        greet_str = (
            f"🟢 开启 (下次: {datetime.fromtimestamp(next_greet_at).strftime('%m-%d %H:%M')})"
            if (greet_on and next_greet_at > 0)
            else ("🟢 开启" if greet_on else "🔴 关闭")
        )

        content = (
            f"💬 **【聊天状态 · {scope_label}】**\n"
            f"• 聊天开关：{mode_badge}\n"
            f"• 权限状态：{perm_badge}\n"
            f"• 角色名字：**{persona.get('name', '小肥鱼')}** ({custom_flag})\n"
            f"• 当前模型：`{cur_model}`（`#chat model` 切换）\n"
            f"• 思考强度：`{cur_thinking}`（`#chat think` 切换）\n"
            f"• 联网搜索：{search_badge} | 结构化输出：{struct_badge} | 识图：{vision_badge}\n"
            f"• 心情与好感：`{cur_mood}` | 好感度 `{cur_aff}/100` ({affection_to_label(cur_aff)})\n"
            f"• 当前场景：`{cur_scene}`\n"
            f"• 主动打招呼：{greet_str}\n"
            f"• 你的名字：`{my_name}`（`#chat myname <名字>` 修改）\n"
            f"• 上下文记录：`{len(session.get('history', []))}/{max_hist}` 条 | 自动压缩：{auto_comp_badge}\n"
            f"• 长期记忆：`{len(persona.get('memories', []))}` 条 | 历史摘要：{'有' if session.get('history_summary') else '无'}\n"
            f"• 最近单次 Token：`{zGemini.format_usage_text(last_u)}`\n"
            f"• 累计总计 Token：`{total_u.get('total_tokens', 0)}`"
        )
        toggle_btn = ("🛑停止聊天", "#chat stop") if active else ("🚀开启聊天", "#chat start")
        kb = [
            [toggle_btn, ("🔀切换模型", "#chat model list"), ("🧠思考强度", "#chat think")],
            [("🗜️手动压缩", "#chat compress"), ("🎭人设管理", "#chat persona list"), ("❓帮助", "#chat help")],
        ]
        return _format_md(content, kb)

    def _handle_model_cmd(
        self, m_args: list[str], skey: str, session: dict
    ) -> dict:
        action = m_args[0].lower() if m_args else "list"
        cur_resolved = zGemini.resolve_model_id(session.get("model"))
        cur_thinking = zGemini.get_thinking_display_name(session.get("thinking_level"))
        has_pending = bool(
            isinstance(session.get("pending_retry"), dict)
            and session["pending_retry"].get("user_content")
        )

        # 快捷入口：#chat model think <强度>
        if action in ("think", "thinking", "effort", "思考"):
            return self._handle_thinking_cmd(m_args[1:], skey, session)

        if action in ("list", "ls", "列表", "status", "refresh", "刷新"):
            force_refresh = action in ("refresh", "刷新")
            info = zGemini.list_available_models(force_refresh=force_refresh)
            models = info.get("models") or zGemini.get_fallback_models()
            from_api = bool(info.get("from_api", False))
            source_tag = "实时 API 列表" if from_api else "内置可用列表"

            lines = [
                f"🔀 **【可用模型列表（{source_tag}）】**",
                f"• 当前模型：`{zGemini.get_model_display_name(session.get('model'))}`",
                f"• 默认 MODEL：`{zGemini.DEFAULT_MODEL}`",
                f"• 思考强度：`{cur_thinking}`（`#chat think` 设置）",
                "-----------------------------------",
            ]
            max_show = 20
            shown_models = models[:max_show]
            for idx, mid in enumerate(shown_models, start=1):
                tags = []
                if mid == zGemini.DEFAULT_MODEL:
                    tags.append("默认")
                if mid == cur_resolved:
                    tags.append("✅")
                suffix = f" ({' '.join(tags)})" if tags else ""
                lines.append(f"{idx}. `{mid}`{suffix}")
            if len(models) > max_show:
                lines.append(f"… 共 {len(models)} 个可用模型，其余可直接输入完整模型 ID 切换")

            lines.append(
                "\n💡 发送 `#chat model <模型ID或序号>`、`#chat model default` 恢复默认，或 `#chat model refresh` 刷新列表"
            )

            # 快捷按钮（前 4 个模型 + 刷新/思考强度）
            quick_btns = []
            for mid in shown_models[:4]:
                short_label = mid.replace("gemini-", "")
                if len(short_label) > 16:
                    short_label = short_label[:15] + "…"
                quick_btns.append((short_label, f"#chat model use {mid}"))
            kb = []
            if quick_btns:
                kb.append(quick_btns[:2])
                if len(quick_btns) > 2:
                    kb.append(quick_btns[2:4])
            ctrl_row = [("🔄刷新列表", "#chat model refresh"), ("🧠思考强度", "#chat think")]
            if has_pending:
                ctrl_row.insert(0, ("🔄重试上次消息", "#chat retry"))
            kb.append(ctrl_row)
            return _format_md("\n".join(lines), kb)

        if action in ("default", "reset", "恢复默认", "默认"):
            session["model"] = "default"
            session["quota_cooldown_until"] = 0
            self._save_session(skey, session)
            disp = zGemini.get_model_display_name(session["model"])
            _logger.info(f"[ChatSystem] 恢复默认模型 | session={skey} | model={zGemini.DEFAULT_MODEL}")
            kb_row = (
                [("🔄立即重试", "#chat retry"), ("📊聊天状态", "#chat status")]
                if has_pending
                else [("🧠思考强度", "#chat think"), ("📊聊天状态", "#chat status")]
            )
            return _format_md(f"✅ 已恢复为默认模型：**`{disp}`**", [kb_row])

        target_key = ""
        if action in ("use", "select", "set", "custom", "切换", "自定义"):
            target_key = m_args[1].strip() if len(m_args) > 1 else ""
        else:
            target_key = m_args[0].strip()

        if not target_key:
            return _format_md("⚠️ 请指定要切换的模型 ID 或序号，例：`#chat model gemini-2.5-flash` 或 `#chat model list`")

        # 支持按列表序号切换（如 #chat model 2）
        if target_key.isdigit():
            idx = int(target_key) - 1
            info = zGemini.list_available_models(force_refresh=False)
            models = info.get("models") or zGemini.get_fallback_models()
            if 0 <= idx < len(models):
                target_key = models[idx]
            else:
                return _format_md(f"⚠️ 序号无效，当前列表共有 {len(models)} 个模型，请先查看 `#chat model list`。")

        if target_key.lower() == "default" or target_key == zGemini.DEFAULT_MODEL:
            session["model"] = "default"
        else:
            session["model"] = zGemini.resolve_model_id(target_key)

        # 切换模型后清空额度冷却，便于用户直接点击重试
        session["quota_cooldown_until"] = 0
        self._save_session(skey, session)
        disp = zGemini.get_model_display_name(session["model"])
        _logger.info(f"[ChatSystem] 切换模型 | session={skey} | model={zGemini.resolve_model_id(session['model'])}")
        kb_row = (
            [("🔄立即重试", "#chat retry"), ("🧠思考强度", "#chat think")]
            if has_pending
            else [("🧠思考强度", "#chat think"), ("📊聊天状态", "#chat status")]
        )
        return _format_md(f"✅ 已切换模型为：**`{disp}`**", [kb_row])

    def _handle_thinking_cmd(
        self, t_args: list[str], skey: str, session: dict
    ) -> dict:
        cur_level = zGemini.normalize_thinking_level(session.get("thinking_level")) or "default"
        has_pending = bool(
            isinstance(session.get("pending_retry"), dict)
            and session["pending_retry"].get("user_content")
        )

        if not t_args or t_args[0].lower() in ("list", "ls", "status", "列表"):
            lines = [
                "🧠 **【思考强度设置】**",
                f"• 当前模型：`{zGemini.get_model_display_name(session.get('model'))}`",
                f"• 当前思考强度：`{zGemini.get_thinking_display_name(cur_level)}`",
                "-----------------------------------",
            ]
            btns = []
            for key, info in zGemini.THINKING_LEVELS.items():
                mark = " ✅" if key == cur_level else ""
                lines.append(f"• `{key}` - **{info['label']}**：{info['desc']}{mark}")
                btns.append((f"{info['label']}({key})", f"#chat think {key}"))
            lines.append("\n💡 发送 `#chat think <default/off/minimal/low/medium/high>` 切换")
            kb = [btns[:3], btns[3:6]]
            if has_pending:
                kb.append([("🔄重试上次消息", "#chat retry"), ("🔀切换模型", "#chat model list")])
            return _format_md("\n".join(lines), kb)

        raw_target = t_args[0].strip()
        if raw_target.lower() in ("set", "use", "切换") and len(t_args) > 1:
            raw_target = t_args[1].strip()

        norm = zGemini.normalize_thinking_level(raw_target)
        if not norm:
            valid = " / ".join(zGemini.THINKING_LEVELS.keys())
            return _format_md(f"⚠️ 不支持的思考强度 `{raw_target}`，可选：`{valid}`（或中文：默认/关闭/极低/低/中/高）。")

        session["thinking_level"] = norm
        self._save_session(skey, session)
        disp = zGemini.get_thinking_display_name(norm)
        _logger.info(f"[ChatSystem] 切换思考强度 | session={skey} | thinking_level={norm}")
        kb_row = (
            [("🔄立即重试", "#chat retry"), ("🔀切换模型", "#chat model list")]
            if has_pending
            else [("🔀切换模型", "#chat model list"), ("📊聊天状态", "#chat status")]
        )
        return _format_md(f"🧠 已将思考强度切换为：**`{disp}`**", [kb_row])

    def _handle_persona_cmd(
        self, p_args: list[str], skey: str, session: dict
    ) -> dict:
        action = p_args[0].lower() if p_args else "list"
        persona = session["persona"]
        presets_map = zGemini.get_preset_personas() if hasattr(zGemini, "get_preset_personas") else zGemini.PRESET_PERSONAS

        if action in ("list", "ls", "列表"):
            lines = ["🎭 **【预设人设列表】**"]
            btn_row = []
            for key, info in presets_map.items():
                mark = (
                    " ✅"
                    if (not persona.get("custom_persona") and persona.get("preset") == key)
                    else ""
                )
                lines.append(f"• `{key}` - **{info['name']}**（{info['title']}）{mark}")
                if len(btn_row) < 6:
                    btn_row.append((info["name"], f"#chat persona use {key}"))
            lines.append("")
            lines.append("💡 **自定义指令：**")
            lines.append("• `#chat persona use <预设名>` - 切换预设")
            lines.append("• `#chat persona ref [预设名]` - 查看交往背景与人设参考")
            lines.append("• `#chat persona bg set <内容>` - 自定义交往背景")
            lines.append("• `#chat persona ref set <内容>` - 自定义人设参考")
            lines.append("• `#chat persona set <人设描述>` - 自定义人设")
            lines.append("• `#chat persona name <角色名>` - 修改角色名字")
            lines.append("• `#chat persona call <称呼>` - 设置对你的称呼")
            kb = [btn_row[:3]]
            if len(btn_row) > 3:
                kb.append(btn_row[3:6])
            return _format_md("\n".join(lines), kb)

        if action in ("bg", "background", "背景"):
            sub_bg = p_args[1].lower() if len(p_args) > 1 else ""
            if sub_bg == "set":
                bg_val = " ".join(p_args[2:]).strip()
                if not bg_val:
                    return _format_md("⚠️ 请提供交往背景内容，例：`#chat persona bg set 你们是大学同班同学，经常一起熬夜打游戏`")
                persona["background"] = bg_val[:800]
                self._save_session(skey, session)
                return _format_md(f"✅ **已保存自定义交往背景！**\n> {persona['background']}")
            if sub_bg in ("clear", "reset", "清空"):
                persona["background"] = ""
                self._save_session(skey, session)
                return _format_md("✅ 已清空自定义交往背景（将恢复使用预设背景）。")
            target_key = persona.get("preset", "default")
            info = presets_map.get(target_key) or presets_map.get("default") or {}
            cur_bg = persona.get("background") or info.get("background") or "（暂无交往背景）"
            return _format_md(f"💞 **【当前交往背景：{persona.get('name', target_key)}】**\n> {cur_bg}")

        if action in ("ref", "reference", "参考"):
            sub_ref = p_args[1].lower() if len(p_args) > 1 else ""
            if sub_ref == "set":
                ref_val = " ".join(p_args[2:]).strip()
                if not ref_val:
                    return _format_md("⚠️ 请提供人设参考内容，例：`#chat persona ref set 口癖是句尾加喵`")
                persona["reference"] = ref_val[:600]
                self._save_session(skey, session)
                return _format_md(f"✅ **已保存自定义人设参考！**\n> {persona['reference']}")
            if sub_ref in ("clear", "reset", "清空"):
                persona["reference"] = ""
                self._save_session(skey, session)
                return _format_md("✅ 已清空自定义人设参考（将恢复使用预设参考）。")

            target_key = sub_ref if sub_ref in presets_map else persona.get("preset", "default")
            info = presets_map.get(target_key) or presets_map.get("default") or {}
            bg_txt = (persona.get("background") if not sub_ref and persona.get("background") else info.get("background")) or "（暂无预设背景）"
            ref_txt = (persona.get("reference") if not sub_ref and persona.get("reference") else info.get("reference")) or "（暂无预设参考）"
            return _format_md(
                f"📖 **【人设参考：{info.get('name', target_key)}（{info.get('title', target_key)}）】**\n"
                f"{info.get('persona', '')}\n\n"
                f"💞 **交往背景：**\n> {bg_txt}\n\n"
                f"💬 **说话风格与例句参考：**\n> {ref_txt}"
            )

        if action in ("use", "select", "切换"):
            key = p_args[1].lower() if len(p_args) > 1 else ""
            if key not in presets_map:
                return _format_md(
                    f"⚠️ 未找到预设人设 `{key}`，可选：`{', '.join(presets_map.keys())}`"
                )
            info = presets_map[key]
            persona["preset"] = key
            persona["name"] = info["name"]
            persona["custom_persona"] = ""
            persona["background"] = ""
            persona["reference"] = ""
            self._save_session(skey, session)
            _logger.info(f"[ChatSystem] 切换预设人设 | session={skey} | preset={key}")
            ref_hint = f"\n📖 **人设参考**：\n> {info.get('reference')}" if info.get("reference") else ""
            return _format_md(
                f"✅ 已切换人设为 **{info['name']}**（{info['title']}）！{ref_hint}",
                [[("📊聊天状态", "#chat status"), ("🚀开启聊天", "#chat start")]],
            )

        if action in ("set", "custom", "自定义"):
            desc = " ".join(p_args[1:]).strip()
            if not desc:
                return _format_md(
                    "⚠️ 请提供自定义人设描述，例：`#chat persona set 你是一个毒舌但热心的编程学姐`"
                )
            persona["custom_persona"] = desc
            self._save_session(skey, session)
            _logger.info(f"[ChatSystem] 设置自定义人设 | session={skey} | len={len(desc)}")
            return _format_md(
                f"✅ **自定义人设已保存！**\n> {desc}",
                [[("📊聊天状态", "#chat status"), ("🧹清空上下文", "#chat clear")]],
            )

        if action in ("name", "名字"):
            new_name = " ".join(p_args[1:]).strip()
            if not new_name:
                return _format_md("⚠️ 请提供角色名字，例：`#chat persona name 小鱼干`")
            persona["name"] = new_name[:20]
            self._save_session(skey, session)
            _logger.info(f"[ChatSystem] 修改角色名字 | session={skey} | name={persona['name']}")
            return _format_md(f"✅ 已将角色名字修改为：**{persona['name']}**")

        if action in ("call", "称呼"):
            new_call = " ".join(p_args[1:]).strip()
            if not new_call:
                return _format_md("⚠️ 请提供称呼，例：`#chat persona call 指挥官`")
            persona["user_call"] = new_call[:20]
            self._save_session(skey, session)
            _logger.info(f"[ChatSystem] 修改称呼 | session={skey} | call={persona['user_call']}")
            return _format_md(f"✅ 以后我会称呼你为：**{persona['user_call']}**")

        return _format_md("⚠️ 未知人设子指令，请发送 `#chat persona list` 查看用法。")

    def _handle_memory_cmd(
        self, m_args: list[str], skey: str, session: dict
    ) -> dict:
        action = m_args[0].lower() if m_args else "list"
        persona = session["persona"]
        memories = persona.setdefault("memories", [])

        if action in ("list", "ls", "列表"):
            summary = session.get("history_summary", "")
            lines = ["🧠 **【长期记忆与摘要】**"]
            if summary:
                lines.append(f"📝 **历史压缩摘要**：\n> {summary}\n")
            if memories:
                lines.append(f"📌 **长期记忆列表（{len(memories)} 条）**：")
                for idx, item in enumerate(memories, 1):
                    lines.append(f"{idx}. {item}")
            else:
                lines.append("当前还没有记录任何长期记忆。可使用 `#chat memory add <内容>` 添加，或使用 `#chat compress` 自动提取！")
            lines.append("\n💡 可使用 `#chat memory add <内容>` / `#chat memory del <序号>` / `#chat memory clear` 管理。")
            return _format_md(
                "\n".join(lines),
                [[("🗜️压缩提取记忆", "#chat compress"), ("📊聊天状态", "#chat status")]],
            )

        if action in ("add", "添加"):
            text = " ".join(m_args[1:]).strip()
            if not text:
                return _format_md("⚠️ 请输入要记住的内容，例：`#chat memory add 我喜欢喝生椰拿铁`")
            memories.append(text[:120])
            if len(memories) > MAX_LONG_TERM_MEMORIES:
                del memories[:-MAX_LONG_TERM_MEMORIES]
            self._save_session(skey, session)
            _logger.info(f"[ChatSystem] 手动添加记忆 | session={skey} | total={len(memories)}")
            return _format_md(f"✅ 已记住：`{text[:120]}`（当前共 {len(memories)} 条记忆）")

        if action in ("del", "remove", "rm", "删除"):
            if len(m_args) < 2 or not m_args[1].isdigit():
                return _format_md("⚠️ 请提供要删除的记忆序号，例：`#chat memory del 1`")
            idx = int(m_args[1]) - 1
            if idx < 0 or idx >= len(memories):
                return _format_md(f"⚠️ 序号无效，当前共有 {len(memories)} 条记忆。")
            removed = memories.pop(idx)
            self._save_session(skey, session)
            _logger.info(f"[ChatSystem] 删除记忆 | session={skey} | removed={removed}")
            return _format_md(f"🗑️ 已遗忘记忆：`{removed}`")

        if action in ("clear", "清空"):
            persona["memories"] = []
            self._save_session(skey, session)
            _logger.info(f"[ChatSystem] 清空长期记忆 | session={skey}")
            return _format_md("🧹 已清空所有长期记忆。")

        return _format_md("⚠️ 未知记忆子指令，可用：`list` / `add` / `del` / `clear`")

    def _render_help(self) -> dict:
        content = (
            "💬 **【聊天指令帮助（每群/私聊独立鱼）】**\n"
            "• `#chat start` / `#chat stop` - 开启 / 停止聊天模式\n"
            "• `#chat status` - 查看聊天状态、人设、上下文与 Token 消耗\n"
            "• `#chat myname <名字>` - 自定义你自己的名字\n"
            "• `#chat retry` - 重试上次因限额/超时/限制失败的对话\n"
            "• `#chat model [list/refresh/<模型ID或序号>/default]` - 列出并切换可用模型\n"
            "• `#chat think [default/off/minimal/low/medium/high]` - 设置思考强度\n"
            "• `#chat search [on/off]` - 开启 / 关闭联网搜索\n"
            "• `#chat struct [on/off]` - 开启 / 关闭 AI 结构化输出\n"
            "• `#chat greet [on/off/now]` - 主动打招呼开关与状态\n"
            "• `#chat mood <心情/reset>` - 查看或设置角色心情\n"
            "• `#chat affection <0-100/reset>` - 查看或调整好感度\n"
            "• `#chat scene <场景/off>` - 强制切换场景或取消锁定\n"
            "• `#chat persona list` - 查看并切换预设人设\n"
            "• `#chat persona set <描述>` - 自定义角色人设\n"
            "• `#chat persona name <角色名>` / `call <称呼>` - 自定义角色名与称呼\n"
            "• `#chat compress` - 手动调用 API 压缩上下文并提取长期记忆\n"
            "• `#chat auto_compress on/off` - 开启/关闭满 200 条自动压缩\n"
            "• `#chat memory list/add/del/clear` - 查看与管理长期记忆\n"
            "• `#chat clear` / `#chat reset all` - 清空上下文 / 重置人设\n"
            "• `#chat token` - 查询最近单次与累计 Token 消耗"
        )
        kb = [
            [("🚀开启聊天", "#chat start"), ("🛑停止聊天", "#chat stop")],
            [("🎭人设列表", "#chat persona list"), ("🗜️压缩记忆", "#chat compress")],
        ]
        return _format_md(content, kb)
