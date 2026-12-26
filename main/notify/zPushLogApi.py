import datetime
import hashlib
import json
import os
import threading
from flask import Blueprint, request
from core.xPath import PROJECT_ROOT

pushlog_bp = Blueprint("pushlog_bp", __name__, url_prefix="/pushlog")

PUSHLOG_LEVELS = ("notify", "warning", "error")
PUSHLOG_MAX_RECORDS = 100
PUSHLOG_DIR = os.path.join(PROJECT_ROOT, "servercache", "pushlog")
READ_STATE_FILE = os.path.join(PUSHLOG_DIR, "read_state.json")
pushlog_lock = threading.Lock()


def _format_response(result_data, status_code=200):
    if isinstance(result_data, (dict, list)):
        body = json.dumps(result_data, ensure_ascii=False)
    else:
        body = str(result_data)
    return body, status_code, {"Content-Type": "application/json"}


def collect_request_dict():
    msg_dict = {}
    msg_dict.update(request.args.to_dict())
    msg_dict.update(request.form.to_dict())
    if request.is_json:
        json_data = request.get_json(silent=True)
        if json_data and isinstance(json_data, dict):
            msg_dict.update(json_data)
    return msg_dict


def _normalize_pushlog_level(level):
    if not level:
        return None
    name = str(level).strip().lower()
    aliases = {"notice": "notify", "warn": "warning", "err": "error"}
    name = aliases.get(name, name)
    return name if name in PUSHLOG_LEVELS else None


def _pushlog_file(level):
    return os.path.join(PUSHLOG_DIR, level, "records.json")


def _compute_record_id(entry, idx=0):
    """为推送记录生成稳定唯一 ID（兼容已有历史记录）。"""
    existing = entry.get("id")
    if existing:
        return str(existing)
    raw = f"{entry.get('time', '')}|{entry.get('title', '')}|{entry.get('content', entry.get('markdown', ''))}|{idx}"
    return hashlib.sha1(raw.encode("utf-8", errors="ignore")).hexdigest()[:16]


def _read_pushlog(level):
    path = _pushlog_file(level)
    if not os.path.exists(path):
        return []
    try:
        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f)
        return data if isinstance(data, list) else []
    except Exception:
        return []


def _write_pushlog(level, records):
    folder = os.path.join(PUSHLOG_DIR, level)
    os.makedirs(folder, exist_ok=True)
    path = _pushlog_file(level)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(records, f, ensure_ascii=False, indent=2)


def _read_state():
    if not os.path.exists(READ_STATE_FILE):
        return {}
    try:
        with open(READ_STATE_FILE, "r", encoding="utf-8") as f:
            data = json.load(f)
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def _write_state(state):
    os.makedirs(PUSHLOG_DIR, exist_ok=True)
    with open(READ_STATE_FILE, "w", encoding="utf-8") as f:
        json.dump(state, f, ensure_ascii=False, indent=2)


def _get_level_read_set(state, level):
    level_state = state.get(level)
    if isinstance(level_state, dict) and isinstance(level_state.get("read_ids"), list):
        return set(str(x) for x in level_state["read_ids"])
    return set()


def _enrich_records(level, records, read_set):
    enriched = []
    for idx, rec in enumerate(records):
        if not isinstance(rec, dict):
            continue
        item = dict(rec)
        rid = _compute_record_id(item, idx)
        item["id"] = rid
        item["read"] = rid in read_set
        enriched.append(item)
    return enriched


def append_pushlog(level, title, markdown, extra=None):
    """追加一条推送记录并按上限自动轮转（丢弃最旧记录）。"""
    now = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    entry = {
        "time": now,
        "title": title or "",
        "markdown": markdown or "",
        "content": markdown or "",
    }
    if isinstance(extra, dict):
        for k, v in extra.items():
            if k not in entry:
                entry[k] = v

    with pushlog_lock:
        records = _read_pushlog(level)
        entry["id"] = _compute_record_id(entry, len(records))
        records.append(entry)
        if len(records) > PUSHLOG_MAX_RECORDS:
            records = records[-PUSHLOG_MAX_RECORDS:]
        _write_pushlog(level, records)
        total = len(records)
    return entry, total


def slice_pushlog(level, start_idx, end_idx, unread_only=False):
    """按从新到旧的 1-based 区间读取记录，并附加 id 与 read 状态。"""
    with pushlog_lock:
        records = list(_read_pushlog(level))
        state = _read_state()
    read_set = _get_level_read_set(state, level)
    enriched = _enrich_records(level, records, read_set)
    newest_first = list(reversed(enriched))
    unread_count = sum(1 for item in newest_first if not item.get("read"))

    source = [item for item in newest_first if not item.get("read")] if unread_only else newest_first
    total = len(source)
    if total == 0:
        return [], 0, start_idx, end_idx, unread_count
    if start_idx < 1:
        start_idx = 1
    if end_idx < start_idx:
        end_idx = start_idx
    if start_idx > total:
        return [], total, start_idx, end_idx, unread_count
    if end_idx > total:
        end_idx = total
    return source[start_idx - 1 : end_idx], total, start_idx, end_idx, unread_count


def mark_pushlog_read(level, ids=None, mark_all=False, read_flag=True):
    """标记指定记录或全部记录为已读/未读，并自动清理已轮转淘汰的过期 ID。"""
    with pushlog_lock:
        records = list(_read_pushlog(level))
        state = _read_state()
        read_set = _get_level_read_set(state, level)

        all_current_ids = [
            _compute_record_id(rec, idx)
            for idx, rec in enumerate(records)
            if isinstance(rec, dict)
        ]
        valid_id_set = set(all_current_ids)

        if mark_all:
            if read_flag:
                read_set.update(valid_id_set)
            else:
                read_set.clear()
        elif ids:
            target_ids = [str(i).strip() for i in ids if str(i).strip()]
            if read_flag:
                read_set.update(target_ids)
            else:
                read_set.difference_update(target_ids)

        # 仅保留当前记录池中存在的 ID，防止 read_state.json 无限增长
        cleaned_ids = [rid for rid in all_current_ids if rid in read_set]
        state[level] = {
            "read_ids": cleaned_ids,
            "updated_at": datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        }
        _write_state(state)
        unread_count = len(valid_id_set - set(cleaned_ids))
        return unread_count, len(valid_id_set)


def parse_pushlog_span(span):
    """解析 xx 或 xx-xx 区间。"""
    text = str(span or "").strip()
    if not text:
        return 1, 1
    if "-" in text:
        left, right = text.split("-", 1)
        if left.strip().isdigit() and right.strip().isdigit():
            return int(left.strip()), int(right.strip())
        return None, None
    if text.isdigit():
        n = int(text)
        return n, n
    return None, None


# ==================== PushLog 路由 ====================

@pushlog_bp.route("/add", methods=["GET", "POST"])
def handle_pushlog_add():
    """接收推送记录并按 notify/warning/error 三级写入 servercache/pushlog。"""
    req_data = collect_request_dict()
    level = _normalize_pushlog_level(req_data.get("level") or req_data.get("type") or "notify")
    if not level:
        return _format_response({"status": "error", "message": "level 必须为 notify/warning/error"}, 400)

    title = req_data.get("title", "")
    markdown = req_data.get("markdown") or req_data.get("msg") or req_data.get("content") or req_data.get("body") or ""
    extra = {k: v for k, v in req_data.items() if k not in ("level", "type", "title", "markdown", "msg", "content", "body")}
    entry, total = append_pushlog(level, str(title), str(markdown), extra)
    return _format_response({
        "status": "ok",
        "message": "pushlog 已写入",
        "level": level,
        "total": total,
        "data": entry,
    }, 200)


@pushlog_bp.route("/get/<level>/<span>", methods=["GET", "POST"])
def handle_pushlog_get(level, span):
    """读取记录：/pushlog/get/<notify,warning,error>/xx-xx （从新到旧，1-based）。"""
    norm_level = _normalize_pushlog_level(level)
    if not norm_level:
        return _format_response({"status": "error", "message": "level 必须为 notify/warning/error"}, 400)

    start_idx, end_idx = parse_pushlog_span(span)
    if start_idx is None:
        return _format_response({"status": "error", "message": "区间格式无效，应为 xx 或 xx-xx"}, 400)

    unread_only = str(request.args.get("unread_only", "")).strip().lower() in ("1", "true", "yes")
    items, total, start_idx, end_idx, unread_count = slice_pushlog(
        norm_level, start_idx, end_idx, unread_only=unread_only
    )
    if total == 0:
        return _format_response({
            "status": "ok",
            "level": norm_level,
            "total": 0,
            "unread_count": unread_count,
            "start": start_idx,
            "end": end_idx,
            "data": [],
            "message": "暂无记录",
        }, 200)
    if start_idx > total:
        return _format_response({
            "status": "error",
            "level": norm_level,
            "total": total,
            "unread_count": unread_count,
            "message": f"序号超出范围 (共 {total} 条)",
        }, 400)

    return _format_response({
        "status": "ok",
        "level": norm_level,
        "total": total,
        "unread_count": unread_count,
        "start": start_idx,
        "end": end_idx,
        "data": items,
    }, 200)


@pushlog_bp.route("/read", methods=["POST"])
def handle_pushlog_read():
    """标记推送记录已读/未读：支持 {level, id / ids / all, read: true/false}。"""
    req_data = collect_request_dict()
    level = _normalize_pushlog_level(req_data.get("level") or "error")
    if not level:
        return _format_response({"status": "error", "message": "level 必须为 notify/warning/error"}, 400)

    mark_all = str(req_data.get("all", "")).strip().lower() in ("1", "true", "yes") or req_data.get("all") is True
    read_flag = True
    if "read" in req_data:
        val = req_data.get("read")
        read_flag = val if isinstance(val, bool) else str(val).strip().lower() not in ("0", "false", "no")

    ids = []
    if req_data.get("id"):
        ids.append(req_data.get("id"))
    if isinstance(req_data.get("ids"), list):
        ids.extend(req_data.get("ids"))

    if not mark_all and not ids:
        return _format_response({"status": "error", "message": "请提供 id、ids 或 all=true"}, 400)

    unread_count, total = mark_pushlog_read(level, ids=ids, mark_all=mark_all, read_flag=read_flag)
    return _format_response({
        "status": "ok",
        "level": level,
        "total": total,
        "unread_count": unread_count,
        "message": "已更新已读状态",
    }, 200)
