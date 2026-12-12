import os
import json
import threading
from flask import Blueprint, request, jsonify
from zPerseusLogger import logger
from zPath import PROJECT_ROOT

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
