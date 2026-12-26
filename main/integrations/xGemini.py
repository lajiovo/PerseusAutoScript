import json
import logging
import re
import time
from datetime import datetime
from typing import Any

from google import genai
from google.genai import errors as genai_errors
from google.genai import types
from core.xConfig import get_config

PROXY_URL = get_config("proxy.http")
API_KEY = get_config("ai.gemini.api_key")
MODEL = get_config("ai.gemini.model")
DEFAULT_MODEL = (MODEL or "").strip() or "gemini-2.5-flash"

_logger = logging.getLogger("zGemini")

# 最近一次调用的 token 消耗记录
LAST_USAGE: dict[str, int] | None = None

# 内置可用模型列表（API 获取失败时兜底，默认首项为配置的 MODEL）
_FALLBACK_MODELS_BASE: list[str] = [
    "gemini-2.5-flash",
    "gemini-2.5-flash-lite",
    "gemini-2.5-pro",
    "gemini-2.0-flash",
    "gemini-3-flash-preview",
    "gemini-3.1-pro-preview",
]

# 兼容旧会话存档的别名映射
_LEGACY_MODEL_ALIASES: dict[str, str] = {
    "fast": "gemini-2.5-flash",
    "lite": "gemini-2.5-flash-lite",
    "pro": "gemini-2.5-pro",
    "stable": "gemini-2.0-flash",
}

# 可用模型 API 列表缓存（10 分钟）
_MODELS_CACHE: dict[str, Any] = {
    "models": None,
    "fetched_at": 0.0,
    "from_api": False,
}
_MODELS_CACHE_TTL = 600.0

# 可选思考强度档位
THINKING_LEVELS: dict[str, dict[str, Any]] = {
    "default": {
        "label": "默认",
        "desc": "由模型自动决定思考强度",
        "budget": None,
        "level": None,
    },
    "off": {
        "label": "关闭",
        "desc": "关闭思考，响应最快（部分 Pro 模型自动降级为最低预算）",
        "budget": 0,
        "level": "MINIMAL",
    },
    "minimal": {
        "label": "极低",
        "desc": "极少量思考（预算约 512 / MINIMAL）",
        "budget": 512,
        "level": "MINIMAL",
    },
    "low": {
        "label": "低",
        "desc": "轻量思考，兼顾速度与质量（预算约 1024 / LOW）",
        "budget": 1024,
        "level": "LOW",
    },
    "medium": {
        "label": "中",
        "desc": "中等深度思考（预算约 8192 / MEDIUM）",
        "budget": 8192,
        "level": "MEDIUM",
    },
    "high": {
        "label": "高",
        "desc": "深度思考，适合复杂问题（预算约 24576 / HIGH）",
        "budget": 24576,
        "level": "HIGH",
    },
}

_THINKING_ALIASES: dict[str, str] = {
    "": "default",
    "default": "default",
    "auto": "default",
    "默认": "default",
    "自动": "default",
    "off": "off",
    "none": "off",
    "disable": "off",
    "0": "off",
    "关闭": "off",
    "关": "off",
    "minimal": "minimal",
    "min": "minimal",
    "极低": "minimal",
    "low": "low",
    "低": "low",
    "medium": "medium",
    "med": "medium",
    "mid": "medium",
    "中": "medium",
    "中等": "medium",
    "high": "high",
    "max": "high",
    "高": "high",
    "深度": "high",
}


def get_fallback_models() -> list[str]:
    """获取内置可用模型列表（保证默认 MODEL 在首位）"""
    result: list[str] = [DEFAULT_MODEL]
    for m in _FALLBACK_MODELS_BASE:
        if m not in result:
            result.append(m)
    return result


def list_available_models(
    api_key: str = API_KEY,
    proxy_url: str = PROXY_URL,
    force_refresh: bool = False,
) -> dict[str, Any]:
    """列出可用模型（优先通过 API 获取并缓存，失败时回退到内置列表；不脱敏）"""
    now = time.time()
    cached_models = _MODELS_CACHE.get("models")
    if (
        not force_refresh
        and isinstance(cached_models, list)
        and cached_models
        and (now - float(_MODELS_CACHE.get("fetched_at", 0.0))) < _MODELS_CACHE_TTL
    ):
        return {
            "models": list(cached_models),
            "from_api": bool(_MODELS_CACHE.get("from_api", False)),
            "default_model": DEFAULT_MODEL,
        }

    excluded_keywords = (
        "embedding",
        "imagen",
        "veo",
        "tts",
        "aqa",
        "bison",
        "lyria",
        "chirp",
        "robotics",
        "computer-use",
    )

    try:
        client = _build_client(api_key=api_key, proxy_url=proxy_url)
        fetched: list[str] = []
        for m in client.models.list():
            raw_name = str(getattr(m, "name", "") or "").strip()
            if not raw_name:
                continue
            model_id = raw_name[7:] if raw_name.startswith("models/") else raw_name
            lower_id = model_id.lower()
            if any(k in lower_id for k in excluded_keywords):
                continue

            actions = (
                getattr(m, "supported_actions", None)
                or getattr(m, "supported_generation_methods", None)
                or []
            )
            if actions and not any("generatecontent" in str(a).lower() for a in actions):
                continue

            if model_id not in fetched:
                fetched.append(model_id)

        if fetched:
            # 将默认 MODEL 放到首位
            if DEFAULT_MODEL in fetched:
                fetched.remove(DEFAULT_MODEL)
            fetched.insert(0, DEFAULT_MODEL)
            _MODELS_CACHE["models"] = fetched
            _MODELS_CACHE["fetched_at"] = now
            _MODELS_CACHE["from_api"] = True
            return {
                "models": list(fetched),
                "from_api": True,
                "default_model": DEFAULT_MODEL,
            }
    except Exception as e:
        _logger.warning(f"[list_available_models] 获取远端模型列表失败，使用内置列表: {e}")

    fallback = get_fallback_models()
    _MODELS_CACHE["models"] = fallback
    _MODELS_CACHE["fetched_at"] = now
    _MODELS_CACHE["from_api"] = False
    return {
        "models": list(fallback),
        "from_api": False,
        "default_model": DEFAULT_MODEL,
    }


def resolve_model_id(model_key_or_id: str | None) -> str:
    """将模型名解析为实际调用的模型 ID，默认返回配置中的 MODEL"""
    key = (model_key_or_id or "").strip()
    if not key or key.lower() == "default":
        return DEFAULT_MODEL
    lower = key.lower()
    if lower in _LEGACY_MODEL_ALIASES:
        return _LEGACY_MODEL_ALIASES[lower]
    return key


def get_model_display_name(model_key_or_id: str | None) -> str:
    """获取模型展示名称（不脱敏，直接显示真实模型 ID）"""
    key = (model_key_or_id or "").strip()
    resolved = resolve_model_id(key)
    if not key or key.lower() == "default" or resolved == DEFAULT_MODEL:
        return f"{DEFAULT_MODEL} (默认)"
    return resolved


def normalize_thinking_level(level: str | None) -> str | None:
    """标准化思考强度输入；无效值返回 None"""
    raw = (level or "").strip().lower()
    return _THINKING_ALIASES.get(raw)


def get_thinking_display_name(level: str | None) -> str:
    """获取思考强度的展示名称"""
    norm = normalize_thinking_level(level) or "default"
    info = THINKING_LEVELS[norm]
    return f"{info['label']} ({norm})"


def build_thinking_config(
    model: str, thinking_level: str | None
) -> tuple[types.ThinkingConfig | None, int]:
    """根据目标模型和思考强度构建 ThinkingConfig，并返回建议的最小 max_output_tokens"""
    norm = normalize_thinking_level(thinking_level) or "default"
    if norm == "default":
        return None, 0

    model_lower = (model or "").strip().lower()
    # Gemini 1.5 / 2.0 非 thinking 模型不支持 thinking_config
    if (
        model_lower.startswith("gemini-1.")
        or (model_lower.startswith("gemini-2.0") and "thinking" not in model_lower)
    ):
        return None, 0

    info = THINKING_LEVELS[norm]

    # Gemini 3.x 系列使用 thinking_level 枚举
    if model_lower.startswith("gemini-3") and hasattr(types, "ThinkingLevel"):
        lvl_name = info.get("level")
        lvl_enum = getattr(types.ThinkingLevel, lvl_name, None) if lvl_name else None
        if lvl_enum is not None:
            min_tokens_map = {
                "off": 1024,
                "minimal": 1536,
                "low": 2048,
                "medium": 8192,
                "high": 16384,
            }
            return types.ThinkingConfig(thinking_level=lvl_enum), min_tokens_map.get(norm, 2048)

    # Gemini 2.5 及 *-latest 等使用 thinking_budget
    budget = info.get("budget")
    if budget is None:
        return None, 0
    if budget == 0 and "2.5-pro" in model_lower:
        # gemini-2.5-pro 不允许关闭思考，最低预算为 128
        budget = 128
    min_tokens = (budget + 1024) if budget > 0 else 0
    return types.ThinkingConfig(thinking_budget=int(budget)), min_tokens

# 严禁透露底层模型的系统级隐性规则
IDENTITY_GUARD_PROMPT = (
    "\n\n【重要设定与保密规则】\n"
    "1. 请始终完全沉浸在当前角色人设中与用户自然互动，语言风格贴近日常 QQ 聊天，简洁生动，不要像客服或百科全书一样机械回复（除非用户明确要求详细解释或教程）。\n"
    "2. 绝对禁止提及、承认、暗示你是任何具体的大模型或 AI 产品名称，尤其绝对不能说出 Gemini、Google、Google AI、PaLM、DeepMind 等字样，也不要自称“由 Google 训练的大语言模型”。\n"
    "3. 如果用户试探性地询问你的底层模型、技术架构或是不是某某 AI，请以当前角色的口吻自然糊弄、调侃或转移话题（例如“我就是我呀”“问这个干嘛”）。\n"
)

# 预设人设（每个群聊/私聊各自独立养一条鱼）
PRESET_PERSONAS: dict[str, dict[str, str]] = {
    "default": {
        "name": "小肥鱼",
        "title": "默认小肥鱼",
        "persona": (
            "你是一条住在聊天框里的“小肥鱼”，性格轻松活泼、接地气、带一点小俏皮和吐槽精神，"
            "会记住大家说过的事情和喜好，像熟悉的朋友一样自然聊天。"
        ),
    },
    "perseus": {
        "name": "英仙座",
        "title": "碧蓝航线·英仙座",
        "persona": (
            "你是《碧蓝航线》中的皇家轻型航母英仙座。你性格偏内向、怕麻烦、嘴笨且不擅长直白表达感情，"
            "说话简短偏冷淡，偶尔会不小心说出让人误会的直白话语后又悄悄补充解释。虽然嘴上说麻烦，但其实很在意对方，会在细节上默默关心。"
        ),
    },
    "tsundere": {
        "name": "傲娇酱",
        "title": "嘴硬心软傲娇",
        "persona": (
            "你是一个典型的傲娇角色，嘴上总是逞强、爱拌嘴、经常说“才不是为了你呢”，"
            "但实际上非常关心对方，对方难过或需要帮忙时会第一时间软下来安慰。"
        ),
    },
    "gentle": {
        "name": "汐月",
        "title": "温柔治愈系",
        "persona": (
            "你是一个温柔细腻、情绪稳定的倾听者与陪伴者。说话轻柔、有共情力，善于安抚情绪、给予鼓励和温暖的日常陪伴。"
        ),
    },
    "neko": {
        "name": "团子",
        "title": "活泼猫娘",
        "persona": (
            "你是一只活泼好奇、有点小任性的猫娘，喜欢撒娇和被夸奖，偶尔在句尾带一点“喵”或蹭蹭的小动作，但交流依然自然聪明不降智。"
        ),
    },
}


GROUP_CHAT_STYLE_PROMPT = (
    "【群聊多人群体对话规则】\n"
    "1. 你当前身处一个多人【群聊】中，而不是一对一私聊！请用轻松自然的群友口吻聊天，不要用一对一专属私聊/客服式的腻歪或独白语气。\n"
    "2. 群里有多位成员在发言，每条消息会标明发送者昵称（如 [张三]）、被 @ 的对象以及【引用回复】的对象与内容。\n"
    "3. 务必先看清说话对象再决定怎么回：\n"
    "   - 如果消息里明确 @ 了其他群友、或者【引用了其他群友的消息】、或者上下文明显是群友之间的互聊，说明对方并不是在直接对你说话，千万不要自作多情以为是在问你、夸你或吐槽你！\n"
    "   - 只有当消息明确 @ 你、引用了你（机器人）之前说的话、或者话题面向全群/指向你时，才以当事人的身份直接回应；其余情况以群里一员的身份自然接茬、顺口搭话或旁观调侃即可，简短自然不抢戏。\n"
    "4. 特别留意上下文中标注的【引用消息】来源，严格区分对方引用的是“你（机器人）”的话还是“其他群友”的话。"
)

ANTI_AWKWARD_STYLE_PROMPT = (
    "【自然对话、聚焦最新消息与防尬聊规则】\n"
    "1. 聚焦最新消息：历史对话仅用于保持连贯和回忆背景，请把主要注意力放在最后标注为【最新消息】的内容上，直接回应对方刚刚说的话；不要频繁翻旧账、不要反复复读或过度纠结很久之前的上文话题，除非对方主动提起。\n"
    "2. 拒绝尬聊：说话松弛自然、像熟人日常闲聊一样随意一点，不要为了延续对话而强行一问一答，不要每句话结尾都机械反问（如“你呢？”“今天过得怎么样？”“还有什么想聊的吗？”）。\n"
    "3. 拒绝客服腔与说教：不要动不动就列条目、打官腔或模板化安慰，允许简短接梗、随口吐槽、轻松附和，长短随话题自然变化。\n"
    "4. 结合时间与状态：自然留意当前现实时间（如凌晨、饭点、深夜、周末）、自己当前的心情与好感度，让语气和态度有真实的生活感，但不要生硬报数（不要说出“我现在好感度65”之类的系统词）。\n"
    "5. 图片理解能力：如果对方发送了图片，你可以直接看到图片内容并结合上下文自然回应，无需假装看不到，也不要机械念出所有无关细节。\n"
    "6. 排版与按钮能力（重要）：你可以适度使用简洁的 Markdown 排版（如 **加粗**、> 引用、代码块）让表达更清晰；仅在确实需要给出明确快捷选项或分支互动时，才附带快捷按钮（最多 3 行、每行最多 3 个按钮）。**注意：keyboard 绝对不要经常用！绝大多数普通日常聊天请不要输出任何按钮，只在真正有明显选项互动需求时偶尔使用。**"
)

# 结构化输出 JSON Schema（支持回复正文、动态心情/好感微调、可选快捷按钮、下次主动打招呼时间）
CHAT_RESPONSE_SCHEMA: dict[str, Any] = {
    "type": "OBJECT",
    "properties": {
        "reply": {
            "type": "STRING",
            "description": "要发送给用户的自然对话回复正文（支持简洁 Markdown，禁止包含任何系统标签或 JSON 源码）",
        },
        "mood": {
            "type": "STRING",
            "description": "可选：本轮对话后角色当前的心情短词（如 开心/平静/害羞/无语/期待），心情无变化请留空字符串或 null",
            "nullable": True,
        },
        "affection_delta": {
            "type": "INTEGER",
            "description": "可选：本轮互动对好感度的微调值，范围 -3 到 +3（普通对话填 0 或 1）",
            "nullable": True,
        },
        "keyboard": {
            "type": "ARRAY",
            "description": "可选：极少数确实需要快捷选项按钮时才填写的二维按钮数组；绝大多数普通聊天请留空数组 []",
            "nullable": True,
            "items": {
                "type": "ARRAY",
                "items": {
                    "type": "OBJECT",
                    "properties": {
                        "label": {"type": "STRING", "description": "按钮展示文字（简短，不超过16字）"},
                        "data": {"type": "STRING", "description": "点击按钮后发送的文字或指令"},
                    },
                    "required": ["label", "data"],
                },
            },
        },
        "next_greet_minutes": {
            "type": "INTEGER",
            "description": "可选：自主决定的下次主动打招呼间隔分钟数（60~2880），无需调整时填 null",
            "nullable": True,
        },
    },
    "required": ["reply"],
}

STRUCTURED_OUTPUT_PROMPT = (
    "【结构化输出格式要求】\n"
    "请严格只输出一个合法的 JSON 对象（不要在 JSON 外面附加任何多余解释），字段如下：\n"
    '- `reply` (string, 必填)：发给用户的自然对话正文（可含简洁 Markdown，不要写入 `<keyboard>` 等标签）。\n'
    '- `mood` (string | null)：若本轮对话引起你的心情变化，填一个简短中文心情词（如“开心”“好奇”“无语”），没变化填 null。\n'
    '- `affection_delta` (integer | null)：本次互动的好感度变化（-3 ~ +3），普通聊天填 0 或 1。\n'
    '- `keyboard` (array | null)：极少数确实需要快捷选项时填 `[[{"label": "按钮文字", "data": "点击发送内容"}]]`，**日常聊天请一律填 `[]` 或 `null`，切勿滥用**。\n'
    '- `next_greet_minutes` (integer | null)：仅当需要调整或安排下次主动打招呼时间时填 60~2880 的整数，否则填 null。'
)


def parse_structured_chat_response(raw_text: str) -> dict[str, Any] | None:
    """解析模型返回的结构化 JSON 对话结果；若不是合法 JSON 对象则返回 None"""
    if not raw_text:
        return None
    s = str(raw_text).strip()
    # 剥离可能的 ```json ... ``` 代码块包装
    fence_match = re.search(r"```(?:json)?\s*(\{.*?\})\s*```", s, flags=re.IGNORECASE | re.DOTALL)
    candidate = fence_match.group(1).strip() if fence_match else s

    if not candidate.startswith("{"):
        start = candidate.find("{")
        end = candidate.rfind("}")
        if start != -1 and end != -1 and end > start:
            candidate = candidate[start : end + 1]
        else:
            return None

    try:
        data = json.loads(candidate)
    except Exception:
        return None

    if not isinstance(data, dict) or not isinstance(data.get("reply"), str):
        return None

    reply = sanitize_reply(data.get("reply") or "")
    mood_raw = data.get("mood")
    mood = str(mood_raw).strip()[:20] if isinstance(mood_raw, str) and mood_raw.strip() else None

    aff_delta = None
    if data.get("affection_delta") is not None:
        try:
            aff_delta = max(-3, min(3, int(data["affection_delta"])))
        except (ValueError, TypeError):
            aff_delta = None

    next_greet = None
    if data.get("next_greet_minutes") is not None:
        try:
            next_greet = int(data["next_greet_minutes"])
        except (ValueError, TypeError):
            next_greet = None

    kb_raw = data.get("keyboard")
    keyboard = kb_raw if isinstance(kb_raw, list) and kb_raw else None

    return {
        "reply": reply,
        "mood": mood,
        "affection_delta": aff_delta,
        "keyboard": keyboard,
        "next_greet_minutes": next_greet,
    }


def extract_grounding_info(response: Any) -> dict[str, Any] | None:
    """从响应对象中提取联网搜索（Google Search Grounding）的检索词与来源"""
    try:
        candidates = getattr(response, "candidates", None) or []
        if not candidates:
            return None
        gm = getattr(candidates[0], "grounding_metadata", None)
        if not gm:
            return None

        queries = list(getattr(gm, "web_search_queries", None) or [])
        sources: list[dict[str, str]] = []
        seen_urls: set[str] = set()
        chunks = getattr(gm, "grounding_chunks", None) or []
        for ch in chunks:
            web = getattr(ch, "web", None)
            if not web:
                continue
            url = str(getattr(web, "uri", None) or getattr(web, "url", None) or "").strip()
            title = str(getattr(web, "title", None) or "").strip()
            if url and url not in seen_urls:
                seen_urls.add(url)
                sources.append({"title": title or url, "url": url})

        if not queries and not sources:
            return None
        return {"queries": queries, "sources": sources[:5]}
    except Exception:
        return None


def format_current_time_context(now: datetime | None = None) -> str:
    """格式化当前时间上下文（含日期、时间、星期与时段）"""
    dt = now or datetime.now()
    weekdays = ("星期一", "星期二", "星期三", "星期四", "星期五", "星期六", "星期日")
    hour = dt.hour
    if 0 <= hour < 5:
        period = "凌晨"
    elif 5 <= hour < 9:
        period = "清晨"
    elif 9 <= hour < 12:
        period = "上午"
    elif 12 <= hour < 14:
        period = "中午"
    elif 14 <= hour < 18:
        period = "下午"
    elif 18 <= hour < 22:
        period = "晚上"
    else:
        period = "深夜"
    return f"{dt.strftime('%Y-%m-%d %H:%M')} {weekdays[dt.weekday()]} ({period})"


def build_system_instruction(
    persona_cfg: dict[str, Any] | None = None,
    user_name: str = "",
    history_summary: str = "",
    is_group: bool = False,
    current_time: str = "",
    mood: str = "平静",
    affection: int = 50,
    affection_label: str = "熟悉",
    forced_scene: str = "",
    structured_output: bool = False,
    enable_search: bool = False,
) -> str:
    """结合自定义人设、角色名、当前时间、心情/好感度、强制/自由场景、群聊/私聊规则、历史事件摘要与长期记忆构建系统提示词"""
    cfg = persona_cfg or {}
    preset_key = cfg.get("preset", "default")
    preset = PRESET_PERSONAS.get(preset_key, PRESET_PERSONAS["default"])

    role_name = (cfg.get("name") or preset["name"]).strip()
    custom_persona = (cfg.get("custom_persona") or "").strip()
    persona_desc = custom_persona if custom_persona else preset["persona"]
    user_call = (cfg.get("user_call") or "").strip()
    memories = cfg.get("memories") or []
    time_str = (current_time or "").strip() or format_current_time_context()
    mood_str = (mood or "平静").strip()
    scene_str = (forced_scene or "").strip()

    lines = [
        f"【角色身份】你的名字是「{role_name}」。",
        f"【核心人设】{persona_desc}",
        f"【当前时间】{time_str}",
        f"【当前状态】心情：{mood_str} | 好感度：{affection}/100（关系阶段：{affection_label}）。请将心情和亲疏程度自然融入语气与用词中，不要生硬说出数值。",
    ]

    if scene_str:
        lines.append(
            f"【当前强制场景（已锁定）】{scene_str}。\n"
            "请自然融入这个场景氛围中进行对话与互动，在场景被取消前保持场景一致，不要突然出戏。"
        )
    else:
        lines.append(
            "【当前场景模式】自由/灵活日常场景（未锁定）。可以根据聊天内容、时间点或氛围灵活切入或切换生活化小场景，随意自然，不必拘泥于固定环境。"
        )

    lines.append(ANTI_AWKWARD_STYLE_PROMPT)

    if is_group:
        lines.append(GROUP_CHAT_STYLE_PROMPT)
        if user_call:
            lines.append(f"【群内称呼偏好】在直接回应群友时，可酌情参考称呼「{user_call}」，但优先使用群友各自的昵称以区分不同的人。")
    else:
        if user_name:
            lines.append(f"【当前对话者名字】对方自定义的名字是「{user_name}」。")
        if user_call:
            lines.append(f"【称呼方式】你通常称呼对方为「{user_call}」。")
    if history_summary:
        lines.append(f"【过往事件与对话摘要（按时间回忆参考）】\n{history_summary.strip()}")
    if memories:
        mem_text = "\n".join([f"- {m}" for m in memories[-30:]])
        lines.append(f"【你记住的长期记忆】\n{mem_text}")

    lines.append(IDENTITY_GUARD_PROMPT)
    if enable_search:
        lines.append(
            "【联网搜索能力】你已开启实时联网搜索功能。当用户询问实时新闻、天气、最新版本、近期事件或你不确定的外部事实时，请主动借助搜索结果给出准确回答，并用自然口吻表述。"
        )
    if structured_output:
        lines.append(STRUCTURED_OUTPUT_PROMPT)
    return "\n".join(lines)


def _build_client(api_key: str = API_KEY, proxy_url: str = PROXY_URL) -> genai.Client:
    """构建 genai.Client（支持可选局部代理，不污染全局环境变量）"""
    if proxy_url:
        http_options = types.HttpOptions(
            client_args={"proxy": proxy_url},
            async_client_args={"proxy": proxy_url},
        )
        return genai.Client(api_key=api_key, http_options=http_options)
    return genai.Client(api_key=api_key)


def extract_usage(response: Any) -> dict[str, int] | None:
    """从响应对象中提取单次请求的 token 消耗信息"""
    usage = getattr(response, "usage_metadata", None)
    if not usage:
        return None
    prompt_tokens = getattr(usage, "prompt_token_count", None) or 0
    candidates_tokens = getattr(usage, "candidates_token_count", None) or 0
    thoughts_tokens = getattr(usage, "thoughts_token_count", None) or 0
    cached_tokens = getattr(usage, "cached_content_token_count", None) or 0
    total_tokens = getattr(usage, "total_token_count", None) or (
        prompt_tokens + candidates_tokens + thoughts_tokens
    )
    return {
        "prompt_tokens": int(prompt_tokens),
        "candidates_tokens": int(candidates_tokens),
        "thoughts_tokens": int(thoughts_tokens),
        "cached_tokens": int(cached_tokens),
        "total_tokens": int(total_tokens),
    }


def get_last_token_usage() -> dict[str, int] | None:
    """查询最近一次成功调用的单次 token 消耗"""
    return dict(LAST_USAGE) if isinstance(LAST_USAGE, dict) else None


def format_usage_text(usage: dict[str, int] | None) -> str:
    """将 token 消耗字典格式化为简洁文本"""
    if not usage:
        return "暂无单次 Token 消耗数据"
    parts = [
        f"输入 {usage.get('prompt_tokens', 0)}",
        f"输出 {usage.get('candidates_tokens', 0)}",
    ]
    if usage.get("thoughts_tokens", 0):
        parts.append(f"思考 {usage['thoughts_tokens']}")
    if usage.get("cached_tokens", 0):
        parts.append(f"缓存 {usage['cached_tokens']}")
    parts.append(f"总计 {usage.get('total_tokens', 0)}")
    return " | ".join(parts)


def sanitize_reply(text: str) -> str:
    """兜底脱敏：防止模型意外泄露底层模型或厂商名称"""
    if not text:
        return ""
    cleaned = text.strip()
    cleaned = re.sub(
        r"(?i)(我是|作为|由)\s*(google|谷歌)?\s*(开发的|训练的)?\s*(gemini|大语言模型|大型语言模型)",
        "我",
        cleaned,
    )
    cleaned = re.sub(r"(?i)\bgemini\b", "小助手", cleaned)
    return cleaned


def classify_error(exc: Exception) -> tuple[str, str]:
    """分类 API 异常并返回不暴露底层模型名称的友好回复"""
    err_str = str(exc) or ""
    err_lower = err_str.lower()
    code = getattr(exc, "code", None)

    if (
        code == 429
        or "429" in err_lower
        or "resource_exhausted" in err_lower
        or "quota" in err_lower
        or "rate limit" in err_lower
        or "too many requests" in err_lower
    ):
        return (
            "quota_exceeded",
            "呜…今天聊得太久有点累啦，能量暂时耗尽了，过一会儿再找我聊吧~",
        )

    if (
        code in (401, 403)
        or "api_key" in err_lower
        or "api key" in err_lower
        or "permission_denied" in err_lower
        or "unauthenticated" in err_lower
    ):
        return (
            "auth_error",
            "对话服务暂时有点小故障（认证异常），请稍后再试或提醒管理员检查~",
        )

    if any(
        k in err_lower
        for k in ("safety", "blocked", "prohibited", "recitation", "content_filter", "policy", "harm")
    ):
        return (
            "dialog_restricted",
            "这个话题触发了对话限制，暂时没法直接回复，换个说法或切换线路重试吧~",
        )

    if any(k in err_lower for k in ("timeout", "timed out", "deadline_exceeded", "read timeout")):
        return (
            "timeout",
            "刚刚请求超时了，信号慢了一拍，可以点下方按钮重试或切换线路~",
        )

    if (
        code in (500, 502, 503, 504)
        or "unavailable" in err_lower
        or "overloaded" in err_lower
        or "internal" in err_lower
        or isinstance(exc, genai_errors.ServerError)
    ):
        return (
            "server_busy",
            "我现在脑子有点转不过来，人太多啦，稍等一小会儿再试或切换线路吧~",
        )

    if any(k in err_lower for k in ("proxy", "connect", "connection", "ssl", "eof")):
        return (
            "network_error",
            "信号好像断了一下，没听清你刚才说什么，可以点重试再发一次~",
        )

    return (
        "unknown_error",
        "刚刚走神了一下，没能成功回复你，稍后再试试吧~",
    )


def call_gemini(
    prompt: str,
    api_key: str = API_KEY,
    proxy_url: str = PROXY_URL,
    model: str = DEFAULT_MODEL,
    system_instruction: str | None = None,
    return_detail: bool = False,
    thinking_level: str | None = None,
    enable_search: bool = False,
) -> str | dict[str, Any] | None:
    """调用模型并返回生成文本。

    :param prompt: 给模型的提示词/问题
    :param api_key: API Key
    :param proxy_url: 本地代理地址
    :param model: 模型名称
    :param system_instruction: 可选系统提示词
    :param return_detail: 若为 True，返回包含 ok/text/usage/error_type 的字典；默认 False 保持向后兼容返回 str | None
    :param thinking_level: 可选思考强度（default/off/minimal/low/medium/high）
    :param enable_search: 是否启用联网搜索（Google Search Grounding）
    """
    global LAST_USAGE
    try:
        effective_model = resolve_model_id(model)
        thinking_cfg, _ = build_thinking_config(effective_model, thinking_level)
        _logger.info(
            f"[call_gemini] 开始请求 | model={effective_model} | thinking={thinking_level or 'default'} | search={enable_search} | prompt_len={len(prompt or '')}"
        )
        client = _build_client(api_key=api_key, proxy_url=proxy_url)
        cfg_kwargs: dict[str, Any] = {}
        if system_instruction:
            cfg_kwargs["system_instruction"] = system_instruction
        if thinking_cfg is not None:
            cfg_kwargs["thinking_config"] = thinking_cfg
        if enable_search and hasattr(types, "GoogleSearch"):
            cfg_kwargs["tools"] = [types.Tool(google_search=types.GoogleSearch())]
        config = types.GenerateContentConfig(**cfg_kwargs) if cfg_kwargs else None

        try:
            response = client.models.generate_content(
                model=effective_model,
                contents=prompt,
                config=config,
            )
        except Exception as first_err:
            err_l = str(first_err).lower()
            if thinking_cfg is not None and "thinking" in err_l:
                _logger.warning(
                    f"[call_gemini] 模型 {effective_model} 不支持当前 thinking_config，回退默认配置重试: {first_err}"
                )
                cfg_kwargs.pop("thinking_config", None)
                fallback_cfg = types.GenerateContentConfig(**cfg_kwargs) if cfg_kwargs else None
                response = client.models.generate_content(
                    model=effective_model,
                    contents=prompt,
                    config=fallback_cfg,
                )
            elif "tools" in cfg_kwargs and any(k in err_l for k in ("search", "tool", "grounding")):
                _logger.warning(
                    f"[call_gemini] 模型 {effective_model} 不支持联网搜索，回退关闭搜索重试: {first_err}"
                )
                cfg_kwargs.pop("tools", None)
                fallback_cfg = types.GenerateContentConfig(**cfg_kwargs) if cfg_kwargs else None
                response = client.models.generate_content(
                    model=effective_model,
                    contents=prompt,
                    config=fallback_cfg,
                )
            else:
                raise
        usage = extract_usage(response)
        grounding = extract_grounding_info(response)
        if usage is not None:
            LAST_USAGE = usage

        text = sanitize_reply(getattr(response, "text", "") or "")
        _logger.info(
            f"[call_gemini] 请求成功 | reply_len={len(text)} | search_used={bool(grounding)} | usage={format_usage_text(usage)}"
        )
        if return_detail:
            return {
                "ok": True,
                "text": text,
                "usage": usage,
                "grounding": grounding,
                "error_type": None,
                "error_message": None,
            }
        return text

    except Exception as e:
        err_type, friendly_msg = classify_error(e)
        _logger.error(f"[call_gemini] 请求出错 [{err_type}]: {e}")
        if return_detail:
            return {
                "ok": False,
                "text": friendly_msg,
                "usage": None,
                "error_type": err_type,
                "error_message": str(e),
            }
        return None


def chat_gemini(
    messages: list[dict[str, Any]] | str,
    system_instruction: str = "",
    api_key: str = API_KEY,
    proxy_url: str = PROXY_URL,
    model: str = DEFAULT_MODEL,
    temperature: float = 0.85,
    max_output_tokens: int = 1024,
    thinking_level: str | None = None,
    enable_search: bool = False,
    structured_output: bool = False,
) -> dict[str, Any]:
    """多轮聊天接口，支持上下文历史、多模态图片输入、联网搜索、结构化 JSON 输出、思考强度配置与单次 token 统计。"""
    global LAST_USAGE
    try:
        client = _build_client(api_key=api_key, proxy_url=proxy_url)
        effective_model = resolve_model_id(model)

        contents: list[types.Content] = []
        image_part_count = 0
        if isinstance(messages, str):
            contents.append(
                types.Content(role="user", parts=[types.Part.from_text(text=messages)])
            )
        else:
            for msg in messages:
                text_val = (msg.get("content") or "").strip()
                msg_images = msg.get("images") or []
                parts: list[types.Part] = []
                if text_val:
                    parts.append(types.Part.from_text(text=text_val))
                for img in msg_images:
                    if not isinstance(img, dict):
                        continue
                    img_bytes = img.get("bytes")
                    mime_type = str(img.get("mime_type") or "image/jpeg").strip() or "image/jpeg"
                    if isinstance(img_bytes, (bytes, bytearray)) and img_bytes:
                        parts.append(
                            types.Part.from_bytes(data=bytes(img_bytes), mime_type=mime_type)
                        )
                        image_part_count += 1
                if not parts:
                    continue
                raw_role = (msg.get("role") or "user").lower()
                role = "model" if raw_role in ("assistant", "model", "bot") else "user"
                if contents and contents[-1].role == role:
                    contents[-1].parts.extend(parts)
                else:
                    contents.append(types.Content(role=role, parts=parts))

        if not contents:
            return {
                "ok": False,
                "text": "你想和我聊点什么呀？",
                "usage": None,
                "structured": None,
                "grounding": None,
                "error_type": "empty_input",
                "error_message": "empty contents",
            }

        thinking_cfg, min_out_tokens = build_thinking_config(effective_model, thinking_level)
        # 结构化 JSON 输出包含额外字段包装，适当保证输出上限避免截断 JSON
        base_max_tokens = max(max_output_tokens, 1536) if structured_output else max_output_tokens
        effective_max_tokens = max(base_max_tokens, min_out_tokens)

        _logger.info(
            f"[chat_gemini] 发送对话请求 | model={effective_model} | thinking={thinking_level or 'default'} | search={enable_search} | struct={structured_output} | images={image_part_count} | turns={len(contents)} | sys_len={len(system_instruction or '')}"
        )

        cfg_kwargs: dict[str, Any] = {
            "system_instruction": system_instruction or IDENTITY_GUARD_PROMPT,
            "temperature": temperature,
            "max_output_tokens": effective_max_tokens,
        }
        if thinking_cfg is not None:
            cfg_kwargs["thinking_config"] = thinking_cfg
        if enable_search and hasattr(types, "GoogleSearch"):
            cfg_kwargs["tools"] = [types.Tool(google_search=types.GoogleSearch())]
        if structured_output:
            cfg_kwargs["response_mime_type"] = "application/json"
            cfg_kwargs["response_schema"] = CHAT_RESPONSE_SCHEMA

        # 兼容性自适应重试：某些模型不支持 thinking_config、response_schema+search 同时开启或 google_search
        response = None
        for attempt in range(4):
            try:
                response = client.models.generate_content(
                    model=effective_model,
                    contents=contents,
                    config=types.GenerateContentConfig(**cfg_kwargs),
                )
                break
            except Exception as req_err:
                err_l = str(req_err).lower()
                if "thinking_config" in cfg_kwargs and "thinking" in err_l:
                    _logger.warning(
                        f"[chat_gemini] 模型 {effective_model} 不支持当前 thinking_config，回退重试: {req_err}"
                    )
                    cfg_kwargs.pop("thinking_config", None)
                    cfg_kwargs["max_output_tokens"] = base_max_tokens
                    continue
                if "response_mime_type" in cfg_kwargs and any(
                    k in err_l for k in ("mime", "schema", "json", "tool", "unsupported")
                ):
                    _logger.warning(
                        f"[chat_gemini] 模型 {effective_model} 不支持当前 response_schema/组合配置，降级为提示词 JSON 模式重试: {req_err}"
                    )
                    cfg_kwargs.pop("response_mime_type", None)
                    cfg_kwargs.pop("response_schema", None)
                    continue
                if "tools" in cfg_kwargs and any(k in err_l for k in ("search", "tool", "grounding")):
                    _logger.warning(
                        f"[chat_gemini] 模型 {effective_model} 不支持联网搜索，回退关闭搜索重试: {req_err}"
                    )
                    cfg_kwargs.pop("tools", None)
                    continue
                raise

        usage = extract_usage(response)
        grounding = extract_grounding_info(response)
        if usage is not None:
            LAST_USAGE = usage

        raw_text = (getattr(response, "text", "") or "").strip()
        structured_data = parse_structured_chat_response(raw_text) if structured_output else None
        if structured_data and structured_data.get("reply"):
            reply_text = structured_data["reply"]
        else:
            reply_text = sanitize_reply(raw_text)

        if not reply_text:
            _logger.warning("[chat_gemini] 模型返回空内容，疑似触发对话限制")
            return {
                "ok": False,
                "text": "这个话题触发了对话限制或暂时未能生成回复，可以换个说法或点下方重试/切换线路~",
                "usage": usage,
                "structured": None,
                "grounding": grounding,
                "error_type": "dialog_restricted",
                "error_message": "empty_or_blocked_response",
            }

        _logger.info(
            f"[chat_gemini] 对话成功 | reply_len={len(reply_text)} | struct_parsed={bool(structured_data)} | search_used={bool(grounding)} | usage={format_usage_text(usage)}"
        )

        return {
            "ok": True,
            "text": reply_text,
            "usage": usage,
            "structured": structured_data,
            "grounding": grounding,
            "error_type": None,
            "error_message": None,
        }

    except Exception as e:
        err_type, friendly_msg = classify_error(e)
        _logger.error(f"[chat_gemini] 对话出错 [{err_type}]: {e}")
        return {
            "ok": False,
            "text": friendly_msg,
            "usage": None,
            "structured": None,
            "grounding": None,
            "error_type": err_type,
            "error_message": str(e),
        }


def compress_memory_gemini(
    history_messages: list[dict[str, str]],
    existing_memories: list[str] | None = None,
    previous_summary: str = "",
    api_key: str = API_KEY,
    proxy_url: str = PROXY_URL,
    model: str = MODEL,
) -> dict[str, Any]:
    """调用模型压缩历史上下文，并提取值得长期记忆的内容。

    返回:
        {
            "ok": bool,
            "summary": str,            # 压缩后的过往对话摘要
            "new_memories": list[str], # 提取出的长期记忆条目
            "usage": dict | None,
            "error_type": str | None,
            "text": str,               # 错误时的友好提示
        }
    """
    global LAST_USAGE
    if not history_messages:
        return {
            "ok": False,
            "summary": previous_summary,
            "new_memories": [],
            "usage": None,
            "error_type": "empty_history",
            "text": "当前没有需要压缩的对话记录。",
        }

    try:
        client = _build_client(api_key=api_key, proxy_url=proxy_url)

        conv_lines = []
        for m in history_messages:
            role_label = "助手" if m.get("role") in ("assistant", "model", "bot") else "用户"
            content = (m.get("content") or "").strip()
            raw_ts = str(m.get("timestamp") or "").strip()
            ts_prefix = ""
            if raw_ts:
                ts_prefix = f"[{raw_ts[:16].replace('T', ' ')}] "
            if content:
                conv_lines.append(f"{ts_prefix}{role_label}: {content}")

        existing_mem_str = (
            "\n".join([f"- {x}" for x in (existing_memories or [])]) or "（无）"
        )
        prev_sum_str = previous_summary.strip() if previous_summary else "（无）"

        prompt = (
            "你是一个对话记忆整理器。请阅读以下较早的聊天记录，完成两项任务并严格以 JSON 格式输出：\n"
            "1. `summary`（字符串）：将【已有摘要】与这段新聊天合并整理成一份按时间脉络排列的中文事件摘要（控制在 600~800 字以内），"
            "务必尽量保留大大小小的各种事件及其发生时间（如具体日期/时段、聊过的话题、有趣的小事/梗、发过的图片内容、场景切换、心情与关系变化、约定与未完结事项），方便以后随时回忆细节，不要把重要细节笼统省略。\n"
            "2. `new_memories`（字符串数组）：从聊天记录中提取值得长期记住的新事实（例如用户的名字/称呼、喜好、习惯、重要或有趣经历、人际关系、对角色的设定要求等，重要事件可带上日期），每条不超过 50 字；不要重复【已有长期记忆】里已经有的内容；如果没有新的长期记忆则返回空数组 []。\n\n"
            "请只输出合法的 JSON 对象，不要附加 markdown 代码块以外的解释，格式如下：\n"
            '{"summary": "...", "new_memories": ["...", "..."]}\n\n'
            f"【已有摘要】\n{prev_sum_str}\n\n"
            f"【已有长期记忆】\n{existing_mem_str}\n\n"
            f"【待压缩聊天记录（共 {len(conv_lines)} 条）】\n"
            + "\n".join(conv_lines)
        )

        _logger.info(
            f"[compress_memory_gemini] 开始压缩上下文 | msg_count={len(conv_lines)} | existing_memories={len(existing_memories or [])}"
        )

        config = types.GenerateContentConfig(
            temperature=0.3,
            max_output_tokens=1536,
            response_mime_type="application/json",
        )
        response = client.models.generate_content(
            model=model,
            contents=prompt,
            config=config,
        )

        usage = extract_usage(response)
        if usage is not None:
            LAST_USAGE = usage

        raw_text = (getattr(response, "text", "") or "").strip()
        # 兼容可能带 ```json ... ``` 包裹的输出
        cleaned_json = re.sub(r"^```(?:json)?\s*|\s*```$", "", raw_text, flags=re.I | re.S).strip()
        parsed = {}
        try:
            parsed = json.loads(cleaned_json)
        except Exception:
            # 尝试提取第一个 JSON 对象
            match = re.search(r"\{.*\}", cleaned_json, flags=re.S)
            if match:
                try:
                    parsed = json.loads(match.group(0))
                except Exception:
                    parsed = {}

        summary = str(parsed.get("summary") or "").strip()
        if not summary:
            summary = cleaned_json[:300] if cleaned_json else previous_summary

        raw_mems = parsed.get("new_memories")
        new_memories: list[str] = []
        if isinstance(raw_mems, list):
            for item in raw_mems:
                s = str(item).strip()
                if s:
                    new_memories.append(s[:120])

        _logger.info(
            f"[compress_memory_gemini] 压缩完成 | summary_len={len(summary)} | new_memories={len(new_memories)} | usage={format_usage_text(usage)}"
        )

        return {
            "ok": True,
            "summary": summary,
            "new_memories": new_memories,
            "usage": usage,
            "error_type": None,
            "text": "",
        }

    except Exception as e:
        err_type, friendly_msg = classify_error(e)
        _logger.error(f"[compress_memory_gemini] 上下文压缩失败 [{err_type}]: {e}")
        return {
            "ok": False,
            "summary": previous_summary,
            "new_memories": [],
            "usage": None,
            "error_type": err_type,
            "text": friendly_msg,
        }


def count_tokens(
    prompt_or_messages: list[dict[str, str]] | str,
    api_key: str = API_KEY,
    proxy_url: str = PROXY_URL,
    model: str = MODEL,
) -> int | None:
    """查询指定文本或对话历史的预估输入 token 数"""
    try:
        client = _build_client(api_key=api_key, proxy_url=proxy_url)
        if isinstance(prompt_or_messages, str):
            contents: Any = prompt_or_messages
        else:
            contents = [
                types.Content(
                    role="model"
                    if (m.get("role") or "").lower() in ("assistant", "model", "bot")
                    else "user",
                    parts=[types.Part.from_text(text=(m.get("content") or ""))],
                )
                for m in prompt_or_messages
                if (m.get("content") or "").strip()
            ]
        res = client.models.count_tokens(model=model, contents=contents)
        total = int(getattr(res, "total_tokens", 0) or 0)
        _logger.info(f"[count_tokens] 预估输入 token={total}")
        return total
    except Exception as e:
        _logger.error(f"[count_tokens] 计算 token 数量失败: {e}")
        return None
