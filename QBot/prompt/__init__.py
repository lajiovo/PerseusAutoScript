"""QBot/prompt 多配置文件加载器

自动扫描 QBot/prompt/*.json（及子目录 *.json），合并其中的 `prompts` 与 `personas` 配置。
支持通过新增或修改多个 JSON 配置文件来扩展系统提示词与人设模板。
"""

import json
import logging
import os
import threading
from pathlib import Path
from typing import Any

_logger = logging.getLogger("QBot.prompt")
PROMPT_DIR = Path(__file__).resolve().parent
_LOCK = threading.Lock()
_CACHE: dict[str, Any] = {
    "loaded": False,
    "prompts": {},
    "personas": {},
    "files": [],
}


def _discover_json_files() -> list[Path]:
    if not PROMPT_DIR.exists():
        return []
    files = [
        p
        for p in PROMPT_DIR.rglob("*.json")
        if p.is_file() and not p.name.startswith("_")
    ]
    # 确保 system_rules.json 和 personas.json 优先加载，其余按文件名排序叠加
    priority = {"system_rules.json": 0, "personas.json": 1}
    files.sort(key=lambda p: (priority.get(p.name, 10), str(p.relative_to(PROMPT_DIR)).lower()))
    return files


def load_prompt_configs(force_reload: bool = False) -> dict[str, Any]:
    """加载或重载 QBot/prompt 目录下所有 JSON 配置文件"""
    with _LOCK:
        if _CACHE["loaded"] and not force_reload:
            return {
                "prompts": dict(_CACHE["prompts"]),
                "personas": {k: dict(v) for k, v in _CACHE["personas"].items()},
                "files": list(_CACHE["files"]),
            }

        prompts: dict[str, str] = {}
        personas: dict[str, dict[str, str]] = {}
        loaded_files: list[str] = []

        for file_path in _discover_json_files():
            try:
                with open(file_path, "r", encoding="utf-8") as f:
                    data = json.load(f)
                if not isinstance(data, dict):
                    continue
                if isinstance(data.get("prompts"), dict):
                    for k, v in data["prompts"].items():
                        if isinstance(k, str) and isinstance(v, str):
                            prompts[k] = v
                if isinstance(data.get("personas"), dict):
                    for k, v in data["personas"].items():
                        if isinstance(k, str) and isinstance(v, dict):
                            merged = dict(personas.get(k, {}))
                            for field in ("name", "title", "persona", "background", "reference"):
                                if field in v and v[field] is not None:
                                    merged[field] = str(v[field])
                            merged.setdefault("name", k)
                            merged.setdefault("title", merged["name"])
                            merged.setdefault("persona", "")
                            merged.setdefault("background", "")
                            merged.setdefault("reference", "")
                            personas[k] = merged
                loaded_files.append(str(file_path.relative_to(PROMPT_DIR)).replace("\\", "/"))
            except Exception as e:
                _logger.warning(f"[PromptLoader] 加载配置文件失败 {file_path}: {e}")

        _CACHE["prompts"] = prompts
        _CACHE["personas"] = personas
        _CACHE["files"] = loaded_files
        _CACHE["loaded"] = True
        return {
            "prompts": dict(prompts),
            "personas": {k: dict(v) for k, v in personas.items()},
            "files": list(loaded_files),
        }


def reload_prompts() -> dict[str, Any]:
    """强制重新加载所有提示词与人设配置文件"""
    return load_prompt_configs(force_reload=True)


def get_prompt(key: str, default: str = "") -> str:
    cfg = load_prompt_configs()
    return cfg["prompts"].get(key, default)


def get_personas() -> dict[str, dict[str, str]]:
    cfg = load_prompt_configs()
    return cfg["personas"]


def get_persona(key: str) -> dict[str, str] | None:
    return get_personas().get(key)


def list_prompt_files() -> list[str]:
    cfg = load_prompt_configs()
    return cfg["files"]


__all__ = [
    "PROMPT_DIR",
    "load_prompt_configs",
    "reload_prompts",
    "get_prompt",
    "get_personas",
    "get_persona",
    "list_prompt_files",
]
