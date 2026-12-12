import json
import logging
import re
from typing import Any

from google import genai
from google.genai import errors as genai_errors
from google.genai import types
from zConfig import get_config

PROXY_URL = get_config("proxy.http")
API_KEY = get_config("ai.gemini.api_key")
MODEL = get_config("ai.gemini.model")

_logger = logging.getLogger("zGemini")

# 最近一次调用的 token 消耗记录
LAST_USAGE: dict[str, int] | None = None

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


def build_system_instruction(
    persona_cfg: dict[str, Any] | None = None,
    user_name: str = "",
    history_summary: str = "",
    is_group: bool = False,
) -> str:
    """结合自定义人设、角色名、群聊/私聊场景规则、用户自定义名字、历史压缩摘要与长期记忆构建系统提示词"""
    cfg = persona_cfg or {}
    preset_key = cfg.get("preset", "default")
    preset = PRESET_PERSONAS.get(preset_key, PRESET_PERSONAS["default"])

    role_name = (cfg.get("name") or preset["name"]).strip()
    custom_persona = (cfg.get("custom_persona") or "").strip()
    persona_desc = custom_persona if custom_persona else preset["persona"]
    user_call = (cfg.get("user_call") or "").strip()
    memories = cfg.get("memories") or []

    lines = [
        f"【角色身份】你的名字是「{role_name}」。",
        f"【核心人设】{persona_desc}",
    ]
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
        lines.append(f"【过往对话摘要】\n{history_summary.strip()}")
    if memories:
        mem_text = "\n".join([f"- {m}" for m in memories[-30:]])
        lines.append(f"【你记住的长期记忆】\n{mem_text}")

    lines.append(IDENTITY_GUARD_PROMPT)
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

    if (
        code in (500, 502, 503, 504)
        or "unavailable" in err_lower
        or "overloaded" in err_lower
        or "internal" in err_lower
        or isinstance(exc, genai_errors.ServerError)
    ):
        return (
            "server_busy",
            "我现在脑子有点转不过来，人太多啦，稍等一小会儿再和我说吧~",
        )

    if any(
        k in err_lower
        for k in ("timeout", "timed out", "proxy", "connect", "connection", "ssl", "eof")
    ):
        return (
            "network_error",
            "信号好像断了一下，没听清你刚才说什么，可以再发一次吗？",
        )

    return (
        "unknown_error",
        "刚刚走神了一下，没能成功回复你，稍后再试试吧~",
    )


def call_gemini(
    prompt: str,
    api_key: str = API_KEY,
    proxy_url: str = PROXY_URL,
    model: str = MODEL,
    system_instruction: str | None = None,
    return_detail: bool = False,
) -> str | dict[str, Any] | None:
    """调用模型并返回生成文本。

    :param prompt: 给模型的提示词/问题
    :param api_key: API Key
    :param proxy_url: 本地代理地址
    :param model: 模型名称
    :param system_instruction: 可选系统提示词
    :param return_detail: 若为 True，返回包含 ok/text/usage/error_type 的字典；默认 False 保持向后兼容返回 str | None
    """
    global LAST_USAGE
    try:
        _logger.info(f"[call_gemini] 开始请求 | model={model} | prompt_len={len(prompt or '')}")
        client = _build_client(api_key=api_key, proxy_url=proxy_url)
        config = None
        if system_instruction:
            config = types.GenerateContentConfig(system_instruction=system_instruction)

        response = client.models.generate_content(
            model=model,
            contents=prompt,
            config=config,
        )
        usage = extract_usage(response)
        if usage is not None:
            LAST_USAGE = usage

        text = sanitize_reply(getattr(response, "text", "") or "")
        _logger.info(
            f"[call_gemini] 请求成功 | reply_len={len(text)} | usage={format_usage_text(usage)}"
        )
        if return_detail:
            return {
                "ok": True,
                "text": text,
                "usage": usage,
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
    messages: list[dict[str, str]] | str,
    system_instruction: str = "",
    api_key: str = API_KEY,
    proxy_url: str = PROXY_URL,
    model: str = MODEL,
    temperature: float = 0.85,
    max_output_tokens: int = 1024,
) -> dict[str, Any]:
    """多轮聊天接口，支持上下文历史、自定义人设系统提示词、单次 token 统计与额度上限异常处理。"""
    global LAST_USAGE
    try:
        client = _build_client(api_key=api_key, proxy_url=proxy_url)

        contents: list[types.Content] = []
        if isinstance(messages, str):
            contents.append(
                types.Content(role="user", parts=[types.Part.from_text(text=messages)])
            )
        else:
            for msg in messages:
                text_val = (msg.get("content") or "").strip()
                if not text_val:
                    continue
                raw_role = (msg.get("role") or "user").lower()
                role = "model" if raw_role in ("assistant", "model", "bot") else "user"
                if contents and contents[-1].role == role:
                    contents[-1].parts.append(types.Part.from_text(text=text_val))
                else:
                    contents.append(
                        types.Content(
                            role=role,
                            parts=[types.Part.from_text(text=text_val)],
                        )
                    )

        if not contents:
            return {
                "ok": False,
                "text": "你想和我聊点什么呀？",
                "usage": None,
                "error_type": "empty_input",
                "error_message": "empty contents",
            }

        _logger.info(
            f"[chat_gemini] 发送对话请求 | model={model} | turns={len(contents)} | sys_len={len(system_instruction or '')}"
        )

        config = types.GenerateContentConfig(
            system_instruction=system_instruction or IDENTITY_GUARD_PROMPT,
            temperature=temperature,
            max_output_tokens=max_output_tokens,
        )

        response = client.models.generate_content(
            model=model,
            contents=contents,
            config=config,
        )

        usage = extract_usage(response)
        if usage is not None:
            LAST_USAGE = usage

        reply_text = sanitize_reply(getattr(response, "text", "") or "")
        if not reply_text:
            reply_text = "嗯…刚才话到嘴边突然忘了要说什么，再和我聊聊别的吧~"

        _logger.info(
            f"[chat_gemini] 对话成功 | reply_len={len(reply_text)} | usage={format_usage_text(usage)}"
        )

        return {
            "ok": True,
            "text": reply_text,
            "usage": usage,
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
            if content:
                conv_lines.append(f"{role_label}: {content}")

        existing_mem_str = (
            "\n".join([f"- {x}" for x in (existing_memories or [])]) or "（无）"
        )
        prev_sum_str = previous_summary.strip() if previous_summary else "（无）"

        prompt = (
            "你是一个对话记忆整理器。请阅读以下较早的聊天记录，完成两项任务并严格以 JSON 格式输出：\n"
            "1. `summary`（字符串）：将已有摘要与这段新聊天合并压缩成一段精炼的中文上下文摘要（不超过 250 字），保留重要事件、话题脉络和未完结的约定。\n"
            "2. `new_memories`（字符串数组）：从聊天记录中提取值得长期记住的新事实（例如用户的名字/称呼、喜好、习惯、重要经历、人际关系、对角色的设定要求等），每条不超过 40 字；不要重复【已有长期记忆】里已经有的内容；如果没有新的长期记忆则返回空数组 []。\n\n"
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
            max_output_tokens=1024,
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
