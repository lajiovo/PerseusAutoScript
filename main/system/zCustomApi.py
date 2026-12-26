import os
import copy
import json
import threading
from flask import Blueprint, request, jsonify
from core.xPerseusLogger import logger
from core.xPath import PROJECT_ROOT

custom_bp = Blueprint("custom_bp", __name__, url_prefix="/main/custom")

CACHE_DIR = os.path.join(PROJECT_ROOT, "servercache", "custom")
CUSTOM_INDEX_FILE = os.path.join(CACHE_DIR, "index.json")
DEFAULT_INDEX_FILE = os.path.join(PROJECT_ROOT, "webassets", "index.json")

_custom_lock = threading.Lock()


def _load_default_index():
    """从 webassets/index.json 读取默认主页配置"""
    if os.path.exists(DEFAULT_INDEX_FILE):
        try:
            with open(DEFAULT_INDEX_FILE, "r", encoding="utf-8") as f:
                data = json.load(f)
                if isinstance(data, list):
                    return data
        except Exception as e:
            logger.warning(f"⚠️ 读取默认 index.json 失败: {e}")
    return []


def load_custom_index():
    """
    从 servercache/custom/index.json 读取自定义主页数据；
    若缓存文件不存在或损坏，则从 webassets/index.json 初始化并保存到 servercache。
    """
    os.makedirs(CACHE_DIR, exist_ok=True)
    with _custom_lock:
        if os.path.exists(CUSTOM_INDEX_FILE):
            try:
                with open(CUSTOM_INDEX_FILE, "r", encoding="utf-8") as f:
                    data = json.load(f)
                    if isinstance(data, list):
                        return data
            except Exception as e:
                logger.warning(f"⚠️ 读取自定义主页缓存失败，将使用默认配置: {e}")

        default_data = _load_default_index()
        try:
            with open(CUSTOM_INDEX_FILE, "w", encoding="utf-8") as f:
                json.dump(default_data, f, ensure_ascii=False, indent=4)
            logger.info(f"已初始化自定义主页缓存文件: {CUSTOM_INDEX_FILE}")
        except Exception as e:
            logger.error(f"❌ 初始化自定义主页缓存失败: {e}")
        return default_data


def save_custom_index(data):
    """将自定义主页数据保存到 servercache/custom/index.json"""
    os.makedirs(CACHE_DIR, exist_ok=True)
    with _custom_lock:
        try:
            with open(CUSTOM_INDEX_FILE, "w", encoding="utf-8") as f:
                json.dump(data, f, ensure_ascii=False, indent=4)
            return True
        except Exception as e:
            logger.error(f"❌ 保存自定义主页缓存失败: {e}")
            return False


def _validate_sections(data):
    """校验主页配置数据结构是否为合法的 section 列表"""
    if not isinstance(data, list):
        return False, "数据必须为数组格式"
    for idx, sec in enumerate(data):
        if not isinstance(sec, dict):
            return False, f"第 {idx + 1} 个区域必须为对象"
        if not sec.get("id") or not sec.get("name"):
            return False, f"第 {idx + 1} 个区域缺少 id 或 name 字段"
        if "cards" in sec and not isinstance(sec["cards"], list):
            return False, f"区域 [{sec.get('id')}] 的 cards 必须为数组"
    return True, ""


@custom_bp.route("/index", methods=["GET", "POST"])
def handle_custom_index():
    """
    GET  /main/custom/index: 获取自定义主页数据（优先读取 servercache）
    POST /main/custom/index: 保存自定义主页数据到 servercache
    """
    if request.method == "GET":
        data = load_custom_index()
        return jsonify({
            "status": "ok",
            "data": data
        })

    payload = request.get_json(silent=True)
    if payload is None:
        return jsonify({"status": "error", "message": "请求体必须为有效 JSON"}), 400

    # 兼容直接提交数组或 { "data": [...] }
    sections = payload.get("data") if isinstance(payload, dict) and "data" in payload else payload
    valid, err_msg = _validate_sections(sections)
    if not valid:
        return jsonify({"status": "error", "message": err_msg}), 400

    if not save_custom_index(sections):
        return jsonify({"status": "error", "message": "写入 servercache 失败"}), 500

    return jsonify({
        "status": "ok",
        "message": "自定义主页配置已保存到 servercache",
        "data": sections
    })


@custom_bp.route("/index/reset", methods=["POST"])
def handle_reset_custom_index():
    """POST /main/custom/index/reset: 重置自定义主页数据为默认 webassets/index.json"""
    default_data = _load_default_index()
    if not save_custom_index(default_data):
        return jsonify({"status": "error", "message": "重置失败，无法写入 servercache"}), 500

    return jsonify({
        "status": "ok",
        "message": "已重置为默认主页配置",
        "data": default_data
    })


def merge_incremental_from_default(current_sections, default_sections):
    """
    从默认 webassets/index.json 增量合并新增区域与卡片到当前配置中，
    保留用户已有自定义区域与卡片，不覆盖、不删除已有项。
    """
    merged = copy.deepcopy(current_sections) if isinstance(current_sections, list) else []
    section_map = {
        sec.get("id"): sec
        for sec in merged
        if isinstance(sec, dict) and sec.get("id")
    }

    added_sections = 0
    added_cards = 0
    details = []

    for default_sec in (default_sections or []):
        if not isinstance(default_sec, dict):
            continue
        sec_id = default_sec.get("id")
        if not sec_id:
            continue

        if sec_id not in section_map:
            new_sec = copy.deepcopy(default_sec)
            merged.append(new_sec)
            section_map[sec_id] = new_sec
            added_sections += 1
            card_cnt = len(new_sec.get("cards", [])) if isinstance(new_sec.get("cards"), list) else 0
            added_cards += card_cnt
            details.append(f"新增区域 [{new_sec.get('name', sec_id)}] (+{card_cnt} 卡片)")
        else:
            target_sec = section_map[sec_id]
            default_cards = default_sec.get("cards")
            if isinstance(default_cards, list) and default_cards:
                if not isinstance(target_sec.get("cards"), list):
                    target_sec["cards"] = []
                existing_urls = {
                    str(c.get("url")).strip()
                    for c in target_sec["cards"]
                    if isinstance(c, dict) and c.get("url")
                }
                existing_titles = {
                    str(c.get("title")).strip()
                    for c in target_sec["cards"]
                    if isinstance(c, dict) and c.get("title")
                }
                for d_card in default_cards:
                    if not isinstance(d_card, dict):
                        continue
                    d_url = str(d_card.get("url") or "").strip()
                    d_title = str(d_card.get("title") or "").strip()
                    already_exists = (
                        (d_url and d_url in existing_urls)
                        or (not d_url and d_title and d_title in existing_titles)
                    )
                    if not already_exists:
                        target_sec["cards"].append(copy.deepcopy(d_card))
                        if d_url:
                            existing_urls.add(d_url)
                        if d_title:
                            existing_titles.add(d_title)
                        added_cards += 1
                        details.append(f"[{target_sec.get('name', sec_id)}] 新增卡片: {d_title or d_url}")

    stats = {
        "added_sections": added_sections,
        "added_cards": added_cards,
        "details": details
    }
    return merged, stats


@custom_bp.route("/index/merge", methods=["POST"])
def handle_merge_custom_index():
    """
    POST /main/custom/index/merge: 从默认 webassets/index.json 增量读取新增内容。
    支持可选参数:
      - data: 前端当前草稿数组（未传则读取 servercache）
      - save: 是否立即写入 servercache（默认 true）
    """
    payload = request.get_json(silent=True) or {}
    should_save = True
    current_data = None

    if isinstance(payload, dict):
        if "save" in payload:
            should_save = bool(payload.get("save"))
        if "data" in payload:
            valid, err_msg = _validate_sections(payload["data"])
            if not valid:
                return jsonify({"status": "error", "message": err_msg}), 400
            current_data = payload["data"]

    if current_data is None:
        current_data = load_custom_index()

    default_data = _load_default_index()
    merged_data, stats = merge_incremental_from_default(current_data, default_data)

    if should_save and (stats["added_sections"] > 0 or stats["added_cards"] > 0):
        if not save_custom_index(merged_data):
            return jsonify({"status": "error", "message": "增量合并后写入 servercache 失败"}), 500

    msg = (
        f"增量读取完成：新增 {stats['added_sections']} 个区域、{stats['added_cards']} 张卡片"
        if (stats["added_sections"] > 0 or stats["added_cards"] > 0)
        else "当前配置已包含默认文件中的所有区域与卡片"
    )
    return jsonify({
        "status": "ok",
        "message": msg,
        "data": merged_data,
        "stats": stats
    })
