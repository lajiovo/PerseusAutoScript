import datetime
import os
import re
from flask import Blueprint, jsonify, request, send_file
from core.xConfig import get_config

# 创建日志查看蓝图，统一前缀 /logapi
log_bp = Blueprint("log_bp", __name__, url_prefix="/logapi")

# 通用目录名，用于简化显示名称时自动拼接上级目录
_GENERIC_LOG_DIR_NAMES = {"log", "logs", "logfiles"}

# 静态资源与 HTTP 访问噪音匹配
_STATIC_ASSET_RE = re.compile(
    r"\.(js|css|ico|png|jpg|jpeg|gif|svg|woff|woff2|ttf|map)(\?[^\s\"']*)?[\"'\s]?$",
    re.IGNORECASE,
)
_HTTP_METHOD_RE = re.compile(r"\b(GET|POST|PUT|DELETE|PATCH|HEAD|OPTIONS)\s+/")
_HTTP_STATUS_TAIL_RE = re.compile(r'["\s]\s*(200|204|301|302|304|400|401|403|404|500)\s*-\s*$')

# 常见日志时间戳格式
_FULL_TS_RE = re.compile(
    r"(?P<y>\d{4})[-/](?P<m>\d{2})[-/](?P<d>\d{2})[ T](?P<H>\d{2}):(?P<M>\d{2}):(?P<S>\d{2})"
)
_TIME_ONLY_RE = re.compile(
    r"^\s*[\[\(]?(?P<H>\d{2}):(?P<M>\d{2}):(?P<S>\d{2})"
)

# 日志级别识别
_LEVEL_PATTERNS = (
    ("error", re.compile(r"(\[(ERROR|CRITICAL|FATAL)\]|\|\s*(ERROR|CRITICAL|FATAL)\b|\b(ERROR|CRITICAL|FATAL)\s*[:\-]|Traceback \(most recent call last\):)", re.IGNORECASE)),
    ("warning", re.compile(r"(\[(WARNING|WARN)\]|\|\s*(WARNING|WARN)\b|\b(WARNING|WARN)\s*[:\-])", re.IGNORECASE)),
    ("info", re.compile(r"(\[(INFO|SUCCESS|NOTICE)\]|\|\s*(INFO|SUCCESS|NOTICE)\b|\b(INFO|SUCCESS)\s*[:\-])", re.IGNORECASE)),
    ("debug", re.compile(r"(\[(DEBUG|TRACE)\]|\|\s*(DEBUG|TRACE)\b|\b(DEBUG|TRACE)\s*[:\-])", re.IGNORECASE)),
)


def _is_valid_log_file(filename: str) -> bool:
    """判断文件名是否为有效日志文件（排除 .json，支持滚动数字后缀与常见日志后缀）。"""
    lower_item = filename.lower()
    if lower_item.endswith(".json"):
        return False
    if ".log" in lower_item or ".txt" in lower_item:
        return True
    if lower_item.endswith((".out", ".err")):
        return True
    if "." in lower_item:
        parts = lower_item.split(".")
        return parts[-1].isdigit()
    return True


def _build_folder_name(abs_path: str) -> str:
    """简化文件夹显示名称：若末级为 log/logs 则拼接上一级目录名，否则直接取目录名。"""
    cleaned = os.path.normpath(abs_path)
    base = os.path.basename(cleaned)
    if not base:
        return cleaned
    if base.lower() in _GENERIC_LOG_DIR_NAMES:
        parent = os.path.basename(os.path.dirname(cleaned))
        if parent:
            return f"{parent}/{base}"
    return base


def _count_log_files(folder_path: str) -> int:
    try:
        count = 0
        for item in os.listdir(folder_path):
            full = os.path.join(folder_path, item)
            if os.path.isfile(full) and _is_valid_log_file(item):
                count += 1
        return count
    except Exception:
        return 0


def get_valid_log_paths():
    """
    从配置 bot.opcmd.preset_log_paths 读取有效日志目录。
    支持字符串路径或 {"path": "...", "name": "..."} 对象，自动去重并生成简洁名称。
    """
    raw_paths = get_config("bot.opcmd.preset_log_paths")
    if not raw_paths or not isinstance(raw_paths, list):
        raw_paths = ["logs", ".", "main/logs", "QBot/log"]

    valid_dirs = []
    seen = set()

    for entry in raw_paths:
        custom_name = None
        if isinstance(entry, dict):
            raw_p = entry.get("path", "")
            custom_name = entry.get("name")
        else:
            raw_p = str(entry)

        if not raw_p:
            continue

        abs_p = os.path.abspath(raw_p)
        dedup_key = os.path.normcase(os.path.normpath(abs_p))
        if dedup_key in seen:
            continue

        if os.path.exists(abs_p) and os.path.isdir(abs_p):
            seen.add(dedup_key)
            display_name = str(custom_name).strip() if custom_name else _build_folder_name(abs_p)
            valid_dirs.append({
                "path": abs_p,
                "name": display_name,
                "file_count": _count_log_files(abs_p),
            })

    if not valid_dirs:
        current_dir = os.path.abspath(".")
        display_name = _build_folder_name(current_dir)
        valid_dirs.append({
            "path": current_dir,
            "name": display_name,
            "file_count": _count_log_files(current_dir),
        })

    return valid_dirs


def _resolve_safe_file(folder_path: str, file_name: str):
    """安全解析目标文件路径，防止路径穿越。"""
    if not folder_path or not file_name:
        return None
    safe_folder = os.path.abspath(folder_path)
    file_path = os.path.abspath(os.path.join(safe_folder, file_name))
    try:
        if os.path.commonpath([safe_folder, file_path]) != safe_folder:
            return None
    except ValueError:
        return None
    if not os.path.exists(file_path) or not os.path.isfile(file_path):
        return None
    return file_path


def _is_http_noise(line: str) -> bool:
    """判断是否为 HTTP 访问 / 静态资源噪音日志。"""
    stripped = line.strip()
    if not stripped:
        return False
    lower = stripped.lower()
    if (
        " - - [" in stripped
        or "http/1." in lower
        or _HTTP_METHOD_RE.search(stripped)
        or _HTTP_STATUS_TAIL_RE.search(stripped)
        or _STATIC_ASSET_RE.search(stripped)
    ):
        return True
    return False


def _extract_timestamp(line: str, fallback_date: datetime.date):
    """从日志行提取 datetime（支持完整日期时间与仅时间格式）。"""
    m = _FULL_TS_RE.search(line)
    if m:
        try:
            return datetime.datetime(
                int(m.group("y")),
                int(m.group("m")),
                int(m.group("d")),
                int(m.group("H")),
                int(m.group("M")),
                int(m.group("S")),
            )
        except ValueError:
            return None

    m_time = _TIME_ONLY_RE.match(line)
    if m_time:
        try:
            return datetime.datetime(
                fallback_date.year,
                fallback_date.month,
                fallback_date.day,
                int(m_time.group("H")),
                int(m_time.group("M")),
                int(m_time.group("S")),
            )
        except ValueError:
            return None

    return None


def _detect_level(line: str):
    """识别日志行级别，未命中时返回 None（表示可能是多行续行）。"""
    for lvl, pattern in _LEVEL_PATTERNS:
        if pattern.search(line):
            return lvl
    return None


def _parse_query_time(value: str, fallback_date: datetime.date, is_end: bool = False):
    """解析前端传入的时间参数，支持 YYYY-MM-DDTHH:MM[:SS]、YYYY-MM-DD HH:MM[:SS]、HH:MM[:SS]。"""
    text = str(value or "").strip()
    if not text:
        return None

    normalized = text.replace("T", " ").replace("/", "-")
    formats = (
        ("%Y-%m-%d %H:%M:%S", False),
        ("%Y-%m-%d %H:%M", True),
        ("%Y-%m-%d", True),
    )
    for fmt, pad_end in formats:
        try:
            dt = datetime.datetime.strptime(normalized, fmt)
            if is_end and pad_end:
                if fmt == "%Y-%m-%d":
                    dt = dt.replace(hour=23, minute=59, second=59)
                elif fmt == "%Y-%m-%d %H:%M":
                    dt = dt.replace(second=59)
            return dt
        except ValueError:
            continue

    for fmt, pad_end in (("%H:%M:%S", False), ("%H:%M", True)):
        try:
            t = datetime.datetime.strptime(normalized, fmt).time()
            dt = datetime.datetime.combine(fallback_date, t)
            if is_end and pad_end:
                dt = dt.replace(second=59)
            return dt
        except ValueError:
            continue

    return None


def _match_level(line_level, filter_level: str) -> bool:
    if not filter_level or filter_level == "all":
        return True
    if filter_level == "error":
        return line_level == "error"
    if filter_level == "warn_error":
        return line_level in ("error", "warning")
    if filter_level == "warning":
        return line_level == "warning"
    if filter_level == "info":
        return line_level == "info"
    if filter_level == "debug":
        return line_level == "debug"
    return True


@log_bp.route("/folders", methods=["GET"])
def api_get_folders():
    """GET /logapi/folders: 返回简化后的有效日志目录列表。"""
    try:
        folders = get_valid_log_paths()
        return jsonify({
            "status": "success",
            "folders": folders,
        })
    except Exception as e:
        return jsonify({
            "status": "error",
            "message": str(e),
        }), 500


@log_bp.route("/files", methods=["GET"])
def api_get_files():
    """GET /logapi/files?folder=<folder_path>: 返回指定文件夹下的日志文件列表（按修改时间降序）。"""
    folder_path = request.args.get("folder", "")
    if not folder_path or not os.path.exists(folder_path) or not os.path.isdir(folder_path):
        return jsonify({
            "status": "error",
            "message": "Invalid or missing folder path",
        }), 400

    try:
        files = []
        for item in os.listdir(folder_path):
            full_path = os.path.join(folder_path, item)
            if os.path.isfile(full_path) and _is_valid_log_file(item):
                stat = os.stat(full_path)
                files.append({
                    "name": item,
                    "size": stat.st_size,
                    "mtime": stat.st_mtime,
                })

        files.sort(key=lambda x: x["mtime"], reverse=True)
        return jsonify({
            "status": "success",
            "folder": folder_path,
            "files": files,
        })
    except Exception as e:
        return jsonify({
            "status": "error",
            "message": str(e),
        }), 500


@log_bp.route("/content", methods=["GET"])
def api_get_content():
    """
    GET /logapi/content:
      - folder, file: 目录与文件名
      - lines: 返回末尾最大行数（0 表示全部，默认 100）
      - filter_http: 是否过滤 HTTP/静态请求噪音（默认 true）
      - level: all | error | warn_error | warning | info | debug
      - start_time, end_time: 时间范围筛选
      - keyword: 关键词或正则搜索
      - regex: 是否启用正则（默认 false）
      - case_sensitive: 是否区分大小写（默认 false）
    """
    folder_path = request.args.get("folder", "")
    file_name = request.args.get("file", "")
    lines_param = request.args.get("lines", "100")
    filter_http = request.args.get("filter_http", "true").strip().lower() in ("true", "1", "yes")
    level_filter = request.args.get("level", "all").strip().lower()
    start_time_raw = request.args.get("start_time", "").strip()
    end_time_raw = request.args.get("end_time", "").strip()
    keyword = request.args.get("keyword", "")
    use_regex = request.args.get("regex", "false").strip().lower() in ("true", "1", "yes")
    case_sensitive = request.args.get("case_sensitive", "false").strip().lower() in ("true", "1", "yes")

    if not folder_path or not file_name:
        return jsonify({
            "status": "error",
            "message": "Missing folder or file parameter",
        }), 400

    file_path = _resolve_safe_file(folder_path, file_name)
    if not file_path:
        return jsonify({
            "status": "error",
            "message": "File not found or access denied",
        }), 404

    try:
        try:
            num_lines = int(lines_param)
        except ValueError:
            num_lines = 100

        stat = os.stat(file_path)
        file_size = stat.st_size
        fallback_date = datetime.datetime.fromtimestamp(stat.st_mtime).date()

        start_dt = _parse_query_time(start_time_raw, fallback_date, is_end=False) if start_time_raw else None
        end_dt = _parse_query_time(end_time_raw, fallback_date, is_end=True) if end_time_raw else None
        if start_time_raw and start_dt is None:
            return jsonify({"status": "error", "message": f"开始时间格式无效: {start_time_raw}"}), 400
        if end_time_raw and end_dt is None:
            return jsonify({"status": "error", "message": f"结束时间格式无效: {end_time_raw}"}), 400

        compiled_regex = None
        if keyword and use_regex:
            try:
                flags = 0 if case_sensitive else re.IGNORECASE
                compiled_regex = re.compile(keyword, flags)
            except re.error as re_err:
                return jsonify({"status": "error", "message": f"正则表达式无效: {re_err}"}), 400

        keyword_cmp = keyword if case_sensitive else keyword.lower()

        with open(file_path, "r", encoding="utf-8", errors="ignore") as f:
            all_lines = f.readlines()

        total_lines = len(all_lines)
        non_http_lines = 0
        level_counts = {"error": 0, "warning": 0, "info": 0, "debug": 0}
        matched_entries = []

        current_ts = None
        current_level = None

        for line_no, raw_line in enumerate(all_lines, start=1):
            if filter_http and _is_http_noise(raw_line):
                continue
            non_http_lines += 1

            ts = _extract_timestamp(raw_line, fallback_date)
            if ts is not None:
                current_ts = ts

            detected_level = _detect_level(raw_line)
            if detected_level is not None:
                current_level = detected_level
                if detected_level in level_counts:
                    level_counts[detected_level] += 1
            elif ts is not None:
                # 新时间戳行但未显式标出级别时，不继承上一条的错误/警告级别
                current_level = None

            # 时间范围筛选
            if start_dt is not None or end_dt is not None:
                if current_ts is None:
                    continue
                if start_dt is not None and current_ts < start_dt:
                    continue
                if end_dt is not None and current_ts > end_dt:
                    continue

            # 日志级别筛选
            if not _match_level(current_level, level_filter):
                continue

            # 关键词 / 正则筛选
            if keyword:
                if compiled_regex is not None:
                    if not compiled_regex.search(raw_line):
                        continue
                else:
                    haystack = raw_line if case_sensitive else raw_line.lower()
                    if keyword_cmp not in haystack:
                        continue

            matched_entries.append({
                "line": line_no,
                "level": current_level or "",
                "text": raw_line.rstrip("\r\n"),
            })

        matched_total = len(matched_entries)
        if num_lines > 0 and matched_total > num_lines:
            returned_entries = matched_entries[-num_lines:]
        else:
            returned_entries = matched_entries

        content = "\n".join(e["text"] for e in returned_entries)

        return jsonify({
            "status": "success",
            "file": file_name,
            "size": file_size,
            "content": content,
            "entries": returned_entries,
            "stats": {
                "total_lines": total_lines,
                "non_http_lines": non_http_lines,
                "matched_lines": matched_total,
                "returned_lines": len(returned_entries),
                "error_count": level_counts["error"],
                "warning_count": level_counts["warning"],
                "info_count": level_counts["info"],
                "debug_count": level_counts["debug"],
            },
        })
    except Exception as e:
        return jsonify({
            "status": "error",
            "message": str(e),
        }), 500


@log_bp.route("/download", methods=["GET"])
def api_download_file():
    """GET /logapi/download?folder=<folder_path>&file=<file_name>: 下载原始日志文件。"""
    folder_path = request.args.get("folder", "")
    file_name = request.args.get("file", "")
    file_path = _resolve_safe_file(folder_path, file_name)
    if not file_path:
        return jsonify({
            "status": "error",
            "message": "File not found or access denied",
        }), 404
    return send_file(file_path, as_attachment=True, download_name=os.path.basename(file_path))
