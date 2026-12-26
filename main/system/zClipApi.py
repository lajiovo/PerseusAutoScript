import datetime
import io
import json
import mimetypes
import os
import re
import shutil
import threading
import time
import zipfile
from urllib.parse import quote

from flask import Blueprint, Response, jsonify, request, send_file, send_from_directory
from core.xConfig import get_config
from core.xPath import PROJECT_ROOT
from core.xPerseusLogger import logger

try:
    import win32clipboard
    import win32con
    HAS_WIN32_CLIPBOARD = True
except Exception:
    HAS_WIN32_CLIPBOARD = False


clip_bp = Blueprint("clip_bp", __name__)

CLIPBOARD_DIR = os.path.abspath(os.path.join(PROJECT_ROOT, "servercache", "clipboard"))
os.makedirs(CLIPBOARD_DIR, exist_ok=True)

_clip_lock = threading.RLock()

INTERNAL_FILES = {"content.txt", "text_history.json", ".clip_meta.json"}
VALID_IMG_EXTS = (".png", ".jpg", ".jpeg", ".gif", ".webp", ".bmp", ".svg", ".ico", ".avif")
VIDEO_EXTS = (".mp4", ".webm", ".ogg", ".mov", ".mkv", ".avi", ".m4v")
AUDIO_EXTS = (".mp3", ".wav", ".flac", ".aac", ".m4a", ".oga", ".opus")
CODE_EXTS = (
    ".py", ".js", ".ts", ".jsx", ".tsx", ".html", ".htm", ".css", ".scss", ".less",
    ".json", ".xml", ".yaml", ".yml", ".toml", ".ini", ".cfg", ".conf", ".env",
    ".sh", ".bat", ".ps1", ".cmd", ".sql", ".c", ".cpp", ".h", ".hpp", ".java",
    ".go", ".rs", ".rb", ".php", ".vue", ".svelte", ".dockerfile",
)
TEXT_EXTS = (".txt", ".md", ".markdown", ".log", ".csv", ".tsv", ".rtf", ".srt", ".vtt")
ARCHIVE_EXTS = (".zip", ".rar", ".7z", ".tar", ".gz", ".bz2", ".xz", ".tgz")
DOC_EXTS = (".pdf", ".doc", ".docx", ".xls", ".xlsx", ".ppt", ".pptx", ".epub")

MAX_HISTORY_ITEMS = 150
MAX_PREVIEW_BYTES = 512 * 1024  # 512 KB for inline text preview/edit


def _parse_bool(val):
    if isinstance(val, bool):
        return val
    if isinstance(val, str):
        return val.strip().lower() in ("true", "1", "yes", "on")
    return bool(val)


def _format_response(result_data, status_code=200):
    if isinstance(result_data, (dict, list)):
        body = json.dumps(result_data, ensure_ascii=False)
    else:
        body = str(result_data)
    return body, status_code, {"Content-Type": "application/json; charset=utf-8"}


def _collect_request_dict():
    msg_dict = {}
    msg_dict.update(request.args.to_dict())
    msg_dict.update(request.form.to_dict())
    if request.is_json:
        json_data = request.get_json(silent=True)
        if json_data and isinstance(json_data, dict):
            msg_dict.update(json_data)
    return msg_dict


def format_size(size_bytes):
    if size_bytes < 1024:
        return f"{size_bytes} B"
    if size_bytes < 1024 * 1024:
        return f"{size_bytes / 1024:.1f} KB"
    if size_bytes < 1024 * 1024 * 1024:
        return f"{size_bytes / (1024 * 1024):.2f} MB"
    return f"{size_bytes / (1024 * 1024 * 1024):.2f} GB"


def get_clipboard_text_path():
    return os.path.join(CLIPBOARD_DIR, "content.txt")


def get_clipboard_history_path():
    return os.path.join(CLIPBOARD_DIR, "text_history.json")


def _atomic_write_text(filepath, content):
    os.makedirs(os.path.dirname(filepath), exist_ok=True)
    tmp_path = f"{filepath}.tmp.{threading.get_ident()}.{int(time.time() * 1000)}"
    with open(tmp_path, "w", encoding="utf-8") as f:
        f.write(content)
    os.replace(tmp_path, filepath)


def _atomic_write_json(filepath, data):
    _atomic_write_text(filepath, json.dumps(data, ensure_ascii=False, indent=2))


def _sanitize_name(name):
    """清理单级文件/文件夹名，保留中文等 Unicode，去除路径分隔符与非法字符。"""
    if not name or not isinstance(name, str):
        return ""
    # 取最后一段，避免浏览器传入带路径的文件名
    cleaned = name.replace("\\", "/").split("/")[-1].strip()
    # 移除 Windows/POSIX 非法字符与控制字符
    cleaned = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", cleaned)
    cleaned = cleaned.strip(". ")
    if cleaned in ("", ".", ".."):
        return ""
    return cleaned


def _normalize_rel_path(rel_path):
    """规范化相对路径为 POSIX 风格 (a/b/c)，禁止越界。"""
    if not rel_path or not isinstance(rel_path, str):
        return ""
    raw = rel_path.replace("\\", "/").strip().strip("/")
    if not raw:
        return ""
    parts = []
    for part in raw.split("/"):
        if part in ("", "."):
            continue
        if part == "..":
            return None  # 拒绝路径穿越
        parts.append(part)
    return "/".join(parts)


def _resolve_safe_path(rel_path=""):
    """将相对路径解析为 CLIPBOARD_DIR 内的绝对路径，越界返回 (None, None)。"""
    norm = _normalize_rel_path(rel_path)
    if norm is None:
        return None, None
    abs_path = os.path.abspath(os.path.join(CLIPBOARD_DIR, *norm.split("/"))) if norm else CLIPBOARD_DIR
    try:
        if os.path.commonpath([CLIPBOARD_DIR, abs_path]) != CLIPBOARD_DIR:
            return None, None
    except ValueError:
        return None, None
    return abs_path, norm


def _is_internal_rel_path(rel_path):
    """判断是否为根目录下的内部状态文件。"""
    if not rel_path:
        return False
    return "/" not in rel_path and rel_path in INTERNAL_FILES


def _classify_file(filename):
    ext = os.path.splitext(filename)[1].lower()
    if ext in VALID_IMG_EXTS:
        return "image"
    if ext in VIDEO_EXTS:
        return "video"
    if ext in AUDIO_EXTS:
        return "audio"
    if ext == ".pdf":
        return "pdf"
    if ext in CODE_EXTS:
        return "code"
    if ext in TEXT_EXTS:
        return "text"
    if ext in ARCHIVE_EXTS:
        return "archive"
    if ext in DOC_EXTS:
        return "doc"
    return "other"


def _build_breadcrumbs(rel_path):
    crumbs = [{"name": "根目录", "path": ""}]
    if not rel_path:
        return crumbs
    acc = []
    for part in rel_path.split("/"):
        acc.append(part)
        crumbs.append({"name": part, "path": "/".join(acc)})
    return crumbs


def _load_history_unlocked():
    history_path = get_clipboard_history_path()
    if not os.path.exists(history_path):
        return []
    try:
        with open(history_path, "r", encoding="utf-8") as f:
            raw = json.load(f)
        if not isinstance(raw, list):
            return []
    except Exception:
        return []

    normalized = []
    for idx, item in enumerate(raw):
        if not isinstance(item, dict):
            continue
        content = str(item.get("content", ""))
        entry_id = item.get("id")
        if entry_id is None:
            entry_id = int(time.time() * 1000) - idx
        normalized.append({
            "id": entry_id,
            "time": str(item.get("time", "")),
            "content": content,
            "pinned": bool(item.get("pinned", False)),
            "tag": str(item.get("tag", "")),
            "length": len(content),
        })
    # 置顶项排在前面，其余保持时间倒序
    pinned = [x for x in normalized if x["pinned"]]
    normal = [x for x in normalized if not x["pinned"]]
    return pinned + normal


def _save_history_unlocked(history):
    pinned = [x for x in history if x.get("pinned")]
    normal = [x for x in history if not x.get("pinned")]
    # 保留全部置顶 + 最近 MAX_HISTORY_ITEMS 条普通历史
    trimmed = pinned + normal[:MAX_HISTORY_ITEMS]
    _atomic_write_json(get_clipboard_history_path(), trimmed)
    return trimmed


def _compute_dir_stats(dir_path):
    """计算子目录直接条目数及总大小（忽略根目录内部文件）。"""
    item_count = 0
    total_size = 0
    try:
        with os.scandir(dir_path) as it:
            for entry in it:
                item_count += 1
        for root, _, filenames in os.walk(dir_path):
            for fname in filenames:
                fpath = os.path.join(root, fname)
                try:
                    total_size += os.path.getsize(fpath)
                except OSError:
                    pass
    except OSError:
        pass
    return item_count, total_size


def _compute_global_stats():
    total_files = 0
    total_images = 0
    total_folders = 0
    total_size = 0
    if not os.path.exists(CLIPBOARD_DIR):
        return {
            "total_files": 0,
            "total_images": 0,
            "total_folders": 0,
            "total_size": format_size(0),
            "total_size_bytes": 0,
        }
    for root, dirnames, filenames in os.walk(CLIPBOARD_DIR):
        is_root = os.path.abspath(root) == CLIPBOARD_DIR
        total_folders += len(dirnames)
        for fname in filenames:
            if is_root and fname in INTERNAL_FILES:
                continue
            fpath = os.path.join(root, fname)
            try:
                sz = os.path.getsize(fpath)
            except OSError:
                sz = 0
            total_size += sz
            if fname.lower().endswith(VALID_IMG_EXTS):
                total_images += 1
            else:
                total_files += 1
    return {
        "total_files": total_files,
        "total_images": total_images,
        "total_folders": total_folders,
        "total_size": format_size(total_size),
        "total_size_bytes": total_size,
    }


def _list_all_folders():
    """返回所有相对文件夹路径，便于前端“移动到...”选择器使用。"""
    result = [{"name": "根目录", "path": ""}]
    if not os.path.exists(CLIPBOARD_DIR):
        return result
    for root, dirnames, _ in os.walk(CLIPBOARD_DIR):
        dirnames.sort()
        for d in dirnames:
            full = os.path.join(root, d)
            rel = os.path.relpath(full, CLIPBOARD_DIR).replace("\\", "/")
            result.append({"name": rel, "path": rel})
    return result


def read_clipboard_cache(rel_path="", search_query="", sort_by="mtime", order="desc"):
    os.makedirs(CLIPBOARD_DIR, exist_ok=True)
    with _clip_lock:
        text_path = get_clipboard_text_path()
        text_content = ""
        if os.path.exists(text_path):
            try:
                with open(text_path, "r", encoding="utf-8") as f:
                    text_content = f.read()
            except Exception:
                pass

        history = _load_history_unlocked()

        target_dir, norm_path = _resolve_safe_path(rel_path)
        if not target_dir or not os.path.isdir(target_dir):
            target_dir = CLIPBOARD_DIR
            norm_path = ""

        folders = []
        images = []
        files = []
        q_lower = (search_query or "").strip().lower()
        is_root = norm_path == ""

        try:
            with os.scandir(target_dir) as it:
                for entry in it:
                    name = entry.name
                    if is_root and name in INTERNAL_FILES:
                        continue
                    if q_lower and q_lower not in name.lower():
                        continue
                    try:
                        stat = entry.stat()
                    except OSError:
                        continue

                    entry_rel = f"{norm_path}/{name}" if norm_path else name
                    mtime_str = datetime.datetime.fromtimestamp(stat.st_mtime).strftime("%Y-%m-%d %H:%M:%S")

                    if entry.is_dir():
                        item_count, dir_size = _compute_dir_stats(entry.path)
                        folders.append({
                            "name": name,
                            "path": entry_rel,
                            "item_count": item_count,
                            "size": format_size(dir_size),
                            "size_bytes": dir_size,
                            "mtime": stat.st_mtime,
                            "time": mtime_str,
                        })
                    elif entry.is_file():
                        encoded_rel = quote(entry_rel, safe="/")
                        ext = os.path.splitext(name)[1].lower()
                        mime, _ = mimetypes.guess_type(name)
                        category = _classify_file(name)
                        item_info = {
                            "name": name,
                            "path": entry_rel,
                            "size": format_size(stat.st_size),
                            "size_bytes": stat.st_size,
                            "mtime": stat.st_mtime,
                            "time": mtime_str,
                            "ext": ext,
                            "mime": mime or "application/octet-stream",
                            "category": category,
                            "previewable": category in ("image", "text", "code", "pdf", "video", "audio"),
                            "editable": category in ("text", "code") and stat.st_size <= MAX_PREVIEW_BYTES,
                            "url": f"/clipboard/file/{encoded_rel}",
                            "download_url": f"/clipboard/file/{encoded_rel}?download=1",
                        }
                        if category == "image":
                            images.append(item_info)
                        else:
                            files.append(item_info)
        except Exception as e:
            logger.error(f"读取剪贴板目录失败: {e}")

        reverse = (order or "desc").lower() != "asc"
        if sort_by == "name":
            key_fn = lambda x: x["name"].lower()
        elif sort_by == "size":
            key_fn = lambda x: x["size_bytes"]
        else:
            key_fn = lambda x: x["mtime"]

        folders.sort(key=key_fn, reverse=reverse)
        images.sort(key=key_fn, reverse=reverse)
        files.sort(key=key_fn, reverse=reverse)

        stats = _compute_global_stats()
        stats["history_count"] = len(history)
        stats["max_upload_mb"] = int(get_config("pushserver.max_content_length_mb", default=200))
        stats["has_host_clipboard"] = HAS_WIN32_CLIPBOARD

        return {
            "text": text_content,
            "history": history,
            "current_path": norm_path,
            "breadcrumbs": _build_breadcrumbs(norm_path),
            "folders": folders,
            "all_folders": _list_all_folders(),
            "images": images,
            "files": files,
            "stats": stats,
        }


def _read_host_clipboard_text():
    if not HAS_WIN32_CLIPBOARD:
        raise RuntimeError("当前服务端环境不支持读取系统剪切板")
    win32clipboard.OpenClipboard()
    try:
        if win32clipboard.IsClipboardFormatAvailable(win32con.CF_UNICODETEXT):
            return win32clipboard.GetClipboardData(win32con.CF_UNICODETEXT) or ""
        if win32clipboard.IsClipboardFormatAvailable(win32con.CF_TEXT):
            raw = win32clipboard.GetClipboardData(win32con.CF_TEXT)
            return raw.decode("gbk", errors="ignore") if isinstance(raw, bytes) else str(raw)
        return ""
    finally:
        win32clipboard.CloseClipboard()


def _write_host_clipboard_text(text):
    if not HAS_WIN32_CLIPBOARD:
        raise RuntimeError("当前服务端环境不支持写入系统剪切板")
    win32clipboard.OpenClipboard()
    try:
        win32clipboard.EmptyClipboard()
        win32clipboard.SetClipboardData(win32con.CF_UNICODETEXT, str(text))
    finally:
        win32clipboard.CloseClipboard()


def _unique_save_path(target_dir, filename, overwrite=False):
    name, ext = os.path.splitext(filename)
    candidate = filename
    full_path = os.path.join(target_dir, candidate)
    if overwrite or not os.path.exists(full_path):
        return candidate, full_path
    ts = int(time.time())
    idx = 0
    while os.path.exists(full_path):
        suffix = f"_{ts}" if idx == 0 else f"_{ts}_{idx}"
        candidate = f"{name}{suffix}{ext}"
        full_path = os.path.join(target_dir, candidate)
        idx += 1
    return candidate, full_path


@clip_bp.route("/clipboard/file/<path:filepath>", methods=["GET"])
def serve_clipboard_file(filepath):
    """访问或下载 servercache/clipboard 中的文件（支持子目录，禁止内部元数据文件）。"""
    abs_path, norm_path = _resolve_safe_path(filepath)
    if not abs_path or not norm_path or _is_internal_rel_path(norm_path):
        return _format_response({"status": "error", "message": "非法文件路径"}, 403)
    if not os.path.isfile(abs_path):
        return _format_response({"status": "error", "message": "文件不存在"}, 404)

    as_attachment = _parse_bool(request.args.get("download", False))
    directory = os.path.dirname(abs_path)
    filename = os.path.basename(abs_path)
    return send_from_directory(directory, filename, as_attachment=as_attachment)


@clip_bp.route("/clipboard/preview/<path:filepath>", methods=["GET"])
def preview_clipboard_text_file(filepath):
    """读取文本/代码类文件内容用于在线预览或编辑。"""
    abs_path, norm_path = _resolve_safe_path(filepath)
    if not abs_path or not norm_path or _is_internal_rel_path(norm_path):
        return _format_response({"status": "error", "message": "非法文件路径"}, 403)
    if not os.path.isfile(abs_path):
        return _format_response({"status": "error", "message": "文件不存在"}, 404)

    size = os.path.getsize(abs_path)
    truncated = size > MAX_PREVIEW_BYTES
    try:
        with open(abs_path, "rb") as f:
            raw = f.read(MAX_PREVIEW_BYTES)
        try:
            content = raw.decode("utf-8")
            encoding = "utf-8"
        except UnicodeDecodeError:
            content = raw.decode("gbk", errors="replace")
            encoding = "gbk"
        return _format_response({
            "status": "ok",
            "path": norm_path,
            "name": os.path.basename(abs_path),
            "size": format_size(size),
            "size_bytes": size,
            "encoding": encoding,
            "truncated": truncated,
            "content": content,
        }, 200)
    except Exception as e:
        return _format_response({"status": "error", "message": f"读取文件失败: {e}"}, 500)


@clip_bp.route("/clipboard/zip", methods=["POST"])
def download_clipboard_zip():
    """将选中的多个文件/文件夹打包为 ZIP 流式下载。"""
    payload = request.get_json(silent=True) or {}
    paths = payload.get("paths")
    if not isinstance(paths, list) or not paths:
        return _format_response({"status": "error", "message": "未选择要打包的文件"}, 400)

    mem_buf = io.BytesIO()
    added = 0
    try:
        with zipfile.ZipFile(mem_buf, mode="w", compression=zipfile.ZIP_DEFLATED) as zf:
            for rel in paths:
                abs_p, norm_p = _resolve_safe_path(str(rel))
                if not abs_p or not norm_p or _is_internal_rel_path(norm_p):
                    continue
                if os.path.isfile(abs_p):
                    zf.write(abs_p, arcname=norm_p)
                    added += 1
                elif os.path.isdir(abs_p):
                    for root, _, filenames in os.walk(abs_p):
                        is_clip_root = os.path.abspath(root) == CLIPBOARD_DIR
                        for fname in filenames:
                            if is_clip_root and fname in INTERNAL_FILES:
                                continue
                            full_f = os.path.join(root, fname)
                            arc = os.path.relpath(full_f, CLIPBOARD_DIR).replace("\\", "/")
                            zf.write(full_f, arcname=arc)
                            added += 1
        if added == 0:
            return _format_response({"status": "error", "message": "所选目标中没有可打包的文件"}, 400)

        mem_buf.seek(0)
        ts = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
        return send_file(
            mem_buf,
            mimetype="application/zip",
            as_attachment=True,
            download_name=f"clipboard_files_{ts}.zip",
        )
    except Exception as e:
        logger.error(f"打包 ZIP 失败: {e}")
        return _format_response({"status": "error", "message": f"打包失败: {e}"}, 500)


@clip_bp.route("/clipboard", methods=["GET", "POST"])
def handle_clipboard():
    """
    云端剪切板与文件管理路由 /clipboard：
    GET: 获取文本、历史、当前目录文件与统计信息（支持 path/q/sort/order 参数）
    POST:
      - 文件上传: multipart/form-data (支持 file / files 多文件，可选 path, overwrite)
      - 文本: save_text, clear_text
      - 历史: clear_history (可选 keep_pinned), delete_history, pin_history, update_history_tag
      - 宿主机剪切板同步: sync_host_read, sync_host_write
      - 文件管理: delete, batch_delete, mkdir, rename, move, create_text_file, save_text_file
    """
    if request.method == "GET":
        rel_path = request.args.get("path", "")
        search_q = request.args.get("q", "")
        sort_by = request.args.get("sort", "mtime")
        order = request.args.get("order", "desc")
        data = read_clipboard_cache(rel_path=rel_path, search_query=search_q, sort_by=sort_by, order=order)
        return _format_response({"status": "ok", **data}, 200)

    req_data = _collect_request_dict()
    action = req_data.get("action")
    current_path = req_data.get("current_path", req_data.get("path", "")) if action not in ("delete", "rename", "save_text_file") else req_data.get("current_path", "")

    def ok_with_state(message, extra=None):
        state = read_clipboard_cache(rel_path=current_path)
        resp = {"status": "ok", "message": message, **state}
        if extra:
            resp.update(extra)
        return _format_response(resp, 200)

    # 1. 多文件 / 单文件上传
    if "file" in request.files or "files" in request.files:
        uploaded_objs = []
        uploaded_objs.extend(request.files.getlist("file"))
        uploaded_objs.extend(request.files.getlist("files"))
        uploaded_objs = [f for f in uploaded_objs if f and f.filename]
        if not uploaded_objs:
            return _format_response({"status": "error", "message": "未接收到有效文件"}, 400)

        target_rel = req_data.get("path", "") or req_data.get("current_path", "")
        target_dir, norm_dir = _resolve_safe_path(target_rel)
        if not target_dir:
            return _format_response({"status": "error", "message": "目标目录路径非法"}, 400)
        os.makedirs(target_dir, exist_ok=True)
        current_path = norm_dir
        overwrite = _parse_bool(req_data.get("overwrite", False))

        saved_names = []
        with _clip_lock:
            for fobj in uploaded_objs:
                safe_name = _sanitize_name(fobj.filename)
                if not safe_name:
                    safe_name = f"upload_{int(time.time() * 1000)}"
                if norm_dir == "" and safe_name in INTERNAL_FILES:
                    safe_name = f"file_{safe_name}"
                final_name, save_path = _unique_save_path(target_dir, safe_name, overwrite=overwrite)
                try:
                    fobj.save(save_path)
                    saved_names.append(final_name)
                except Exception as e:
                    return _format_response({"status": "error", "message": f"保存 {safe_name} 失败: {e}"}, 500)

        msg = f"已上传 {saved_names[0]}" if len(saved_names) == 1 else f"成功上传 {len(saved_names)} 个文件"
        return ok_with_state(msg, {"filename": saved_names[0], "filenames": saved_names})

    # 2. 删除单个文件或文件夹
    if action == "delete":
        target_rel = req_data.get("path") or req_data.get("filename")
        if not target_rel:
            return _format_response({"status": "error", "message": "未指定文件名"}, 400)
        abs_target, norm_target = _resolve_safe_path(target_rel)
        if not abs_target or not norm_target or _is_internal_rel_path(norm_target):
            return _format_response({"status": "error", "message": "非法路径或受保护文件"}, 403)
        if not os.path.exists(abs_target):
            return _format_response({"status": "error", "message": "目标不存在"}, 404)
        with _clip_lock:
            try:
                if os.path.isdir(abs_target):
                    shutil.rmtree(abs_target)
                else:
                    os.remove(abs_target)
                return ok_with_state(f"已删除 {os.path.basename(abs_target)}")
            except Exception as e:
                return _format_response({"status": "error", "message": f"删除失败: {e}"}, 500)

    # 3. 批量删除
    if action == "batch_delete":
        paths = req_data.get("paths")
        if not isinstance(paths, list) or not paths:
            return _format_response({"status": "error", "message": "未选择要删除的项目"}, 400)
        deleted = 0
        errors = []
        with _clip_lock:
            for rel in paths:
                abs_target, norm_target = _resolve_safe_path(str(rel))
                if not abs_target or not norm_target or _is_internal_rel_path(norm_target):
                    continue
                if not os.path.exists(abs_target):
                    continue
                try:
                    if os.path.isdir(abs_target):
                        shutil.rmtree(abs_target)
                    else:
                        os.remove(abs_target)
                    deleted += 1
                except Exception as e:
                    errors.append(f"{norm_target}: {e}")
        msg = f"已删除 {deleted} 项" + (f"（{len(errors)} 项失败）" if errors else "")
        return ok_with_state(msg, {"deleted": deleted, "errors": errors})

    # 4. 新建文件夹
    if action == "mkdir":
        folder_name = _sanitize_name(req_data.get("name", ""))
        if not folder_name or (current_path == "" and folder_name in INTERNAL_FILES):
            return _format_response({"status": "error", "message": "文件夹名称无效"}, 400)
        parent_dir, norm_parent = _resolve_safe_path(current_path)
        if not parent_dir or not os.path.isdir(parent_dir):
            return _format_response({"status": "error", "message": "父目录不存在"}, 400)
        new_dir = os.path.join(parent_dir, folder_name)
        if os.path.exists(new_dir):
            return _format_response({"status": "error", "message": f"同名文件或文件夹 {folder_name} 已存在"}, 409)
        try:
            os.makedirs(new_dir, exist_ok=False)
            current_path = norm_parent
            return ok_with_state(f"已创建文件夹 {folder_name}")
        except Exception as e:
            return _format_response({"status": "error", "message": f"创建失败: {e}"}, 500)

    # 5. 重命名文件或文件夹
    if action == "rename":
        target_rel = req_data.get("path") or req_data.get("filename")
        new_name = _sanitize_name(req_data.get("new_name", ""))
        if not target_rel or not new_name:
            return _format_response({"status": "error", "message": "缺少原路径或新名称"}, 400)
        abs_src, norm_src = _resolve_safe_path(target_rel)
        if not abs_src or not norm_src or _is_internal_rel_path(norm_src) or not os.path.exists(abs_src):
            return _format_response({"status": "error", "message": "原目标不存在或受保护"}, 404)
        parent_dir = os.path.dirname(abs_src)
        parent_rel = os.path.dirname(norm_src).replace("\\", "/")
        if parent_rel == "" and new_name in INTERNAL_FILES:
            return _format_response({"status": "error", "message": "该名称为系统保留名"}, 400)
        abs_dst = os.path.join(parent_dir, new_name)
        if os.path.abspath(abs_dst) == os.path.abspath(abs_src):
            return ok_with_state("名称未变化")
        if os.path.exists(abs_dst):
            return _format_response({"status": "error", "message": f"目标名称 {new_name} 已存在"}, 409)
        with _clip_lock:
            try:
                os.rename(abs_src, abs_dst)
                return ok_with_state(f"已重命名为 {new_name}")
            except Exception as e:
                return _format_response({"status": "error", "message": f"重命名失败: {e}"}, 500)

    # 6. 移动文件/文件夹
    if action == "move":
        paths = req_data.get("paths")
        target_dir_rel = req_data.get("target_dir", "")
        if not isinstance(paths, list) or not paths:
            return _format_response({"status": "error", "message": "未选择要移动的项目"}, 400)
        abs_dst_dir, norm_dst_dir = _resolve_safe_path(target_dir_rel)
        if not abs_dst_dir or not os.path.isdir(abs_dst_dir):
            return _format_response({"status": "error", "message": "目标文件夹不存在"}, 400)
        moved = 0
        errors = []
        with _clip_lock:
            for rel in paths:
                abs_src, norm_src = _resolve_safe_path(str(rel))
                if not abs_src or not norm_src or _is_internal_rel_path(norm_src) or not os.path.exists(abs_src):
                    continue
                # 防止将目录移动到自身或子目录中
                if os.path.isdir(abs_src):
                    try:
                        if os.path.commonpath([abs_src, abs_dst_dir]) == abs_src:
                            errors.append(f"{norm_src}: 不能移动到自身子目录")
                            continue
                    except ValueError:
                        pass
                base = os.path.basename(abs_src)
                if norm_dst_dir == "" and base in INTERNAL_FILES:
                    errors.append(f"{base}: 系统保留文件名")
                    continue
                final_name, abs_dst = _unique_save_path(abs_dst_dir, base, overwrite=False)
                if os.path.abspath(abs_src) == os.path.abspath(abs_dst):
                    continue
                try:
                    shutil.move(abs_src, abs_dst)
                    moved += 1
                except Exception as e:
                    errors.append(f"{norm_src}: {e}")
        msg = f"已移动 {moved} 项" + (f"（{len(errors)} 项跳过）" if errors else "")
        return ok_with_state(msg, {"moved": moved, "errors": errors})

    # 7. 新建文本文件
    if action == "create_text_file":
        filename = _sanitize_name(req_data.get("name", ""))
        content = req_data.get("content", "")
        if not filename:
            return _format_response({"status": "error", "message": "文件名无效"}, 400)
        if "." not in filename:
            filename += ".txt"
        parent_dir, norm_parent = _resolve_safe_path(current_path)
        if not parent_dir or not os.path.isdir(parent_dir):
            return _format_response({"status": "error", "message": "目录不存在"}, 400)
        if norm_parent == "" and filename in INTERNAL_FILES:
            return _format_response({"status": "error", "message": "该名称为系统保留名"}, 400)
        with _clip_lock:
            final_name, save_path = _unique_save_path(parent_dir, filename, overwrite=False)
            try:
                _atomic_write_text(save_path, str(content))
                current_path = norm_parent
                return ok_with_state(f"已创建文件 {final_name}", {"filename": final_name})
            except Exception as e:
                return _format_response({"status": "error", "message": f"创建文件失败: {e}"}, 500)

    # 8. 保存编辑后的文本文件
    if action == "save_text_file":
        target_rel = req_data.get("path", "")
        content = req_data.get("content", "")
        abs_target, norm_target = _resolve_safe_path(target_rel)
        if not abs_target or not norm_target or _is_internal_rel_path(norm_target):
            return _format_response({"status": "error", "message": "非法文件路径"}, 403)
        if not os.path.isfile(abs_target):
            return _format_response({"status": "error", "message": "文件不存在"}, 404)
        with _clip_lock:
            try:
                _atomic_write_text(abs_target, str(content))
                return ok_with_state(f"已保存 {os.path.basename(abs_target)}")
            except Exception as e:
                return _format_response({"status": "error", "message": f"保存失败: {e}"}, 500)

    # 9. 清空历史（默认保留置顶项，除非 keep_pinned=false）
    if action == "clear_history":
        keep_pinned = _parse_bool(req_data.get("keep_pinned", False))
        with _clip_lock:
            try:
                if keep_pinned:
                    history = [x for x in _load_history_unlocked() if x.get("pinned")]
                else:
                    history = []
                _save_history_unlocked(history)
                msg = "已清空未置顶历史记录" if keep_pinned else "历史记录已清空"
                return ok_with_state(msg)
            except Exception as e:
                return _format_response({"status": "error", "message": f"操作失败: {e}"}, 500)

    # 10. 删除单条历史记录
    if action == "delete_history":
        entry_id = req_data.get("id")
        if entry_id is None:
            return _format_response({"status": "error", "message": "缺少历史记录 ID"}, 400)
        with _clip_lock:
            try:
                history = _load_history_unlocked()
                new_history = [x for x in history if str(x.get("id")) != str(entry_id)]
                _save_history_unlocked(new_history)
                return ok_with_state("已删除该条历史记录")
            except Exception as e:
                return _format_response({"status": "error", "message": f"删除失败: {e}"}, 500)

    # 11. 置顶 / 取消置顶历史记录
    if action == "pin_history":
        entry_id = req_data.get("id")
        if entry_id is None:
            return _format_response({"status": "error", "message": "缺少历史记录 ID"}, 400)
        with _clip_lock:
            try:
                history = _load_history_unlocked()
                toggled = None
                for item in history:
                    if str(item.get("id")) == str(entry_id):
                        item["pinned"] = not bool(item.get("pinned", False))
                        toggled = item["pinned"]
                        break
                if toggled is None:
                    return _format_response({"status": "error", "message": "未找到该历史记录"}, 404)
                _save_history_unlocked(history)
                return ok_with_state("已置顶" if toggled else "已取消置顶")
            except Exception as e:
                return _format_response({"status": "error", "message": f"操作失败: {e}"}, 500)

    # 12. 修改历史记录标签
    if action == "update_history_tag":
        entry_id = req_data.get("id")
        tag = str(req_data.get("tag", "")).strip()[:24]
        if entry_id is None:
            return _format_response({"status": "error", "message": "缺少历史记录 ID"}, 400)
        with _clip_lock:
            try:
                history = _load_history_unlocked()
                found = False
                for item in history:
                    if str(item.get("id")) == str(entry_id):
                        item["tag"] = tag
                        found = True
                        break
                if not found:
                    return _format_response({"status": "error", "message": "未找到该历史记录"}, 404)
                _save_history_unlocked(history)
                return ok_with_state("标签已更新")
            except Exception as e:
                return _format_response({"status": "error", "message": f"操作失败: {e}"}, 500)

    # 13. 宿主机剪切板双向同步
    if action == "sync_host_read":
        try:
            host_text = _read_host_clipboard_text()
            with _clip_lock:
                _atomic_write_text(get_clipboard_text_path(), host_text)
                if host_text.strip():
                    history = _load_history_unlocked()
                    normal = [x for x in history if not x.get("pinned")]
                    if not normal or normal[0].get("content") != host_text:
                        history.insert(0, {
                            "id": int(time.time() * 1000),
                            "time": datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
                            "content": host_text,
                            "pinned": False,
                            "tag": "本机同步",
                            "length": len(host_text),
                        })
                        _save_history_unlocked(history)
            return ok_with_state("已从服务端本机剪切板读取")
        except Exception as e:
            return _format_response({"status": "error", "message": f"读取本机剪切板失败: {e}"}, 500)

    if action == "sync_host_write":
        text = req_data.get("text")
        try:
            with _clip_lock:
                if text is None:
                    text_path = get_clipboard_text_path()
                    text = ""
                    if os.path.exists(text_path):
                        with open(text_path, "r", encoding="utf-8") as f:
                            text = f.read()
                _write_host_clipboard_text(text)
            return ok_with_state("已推送到服务端本机剪切板")
        except Exception as e:
            return _format_response({"status": "error", "message": f"写入本机剪切板失败: {e}"}, 500)

    # 14. 清空当前文本
    if action == "clear_text":
        with _clip_lock:
            try:
                _atomic_write_text(get_clipboard_text_path(), "")
                return ok_with_state("文本已清空")
            except Exception as e:
                return _format_response({"status": "error", "message": f"操作失败: {e}"}, 500)

    # 15. 保存文本 (兼容旧版直接传 text / content 或 action=save_text)
    text = req_data.get("text")
    if text is None:
        text = req_data.get("content")
    if text is not None or action == "save_text":
        text = "" if text is None else str(text)
        tag = str(req_data.get("tag", "")).strip()[:24]
        with _clip_lock:
            try:
                _atomic_write_text(get_clipboard_text_path(), text)
                if text.strip():
                    history = _load_history_unlocked()
                    normal = [x for x in history if not x.get("pinned")]
                    if not normal or normal[0].get("content") != text:
                        new_entry = {
                            "id": int(time.time() * 1000),
                            "time": datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
                            "content": text,
                            "pinned": False,
                            "tag": tag,
                            "length": len(text),
                        }
                        history.insert(0, new_entry)
                        _save_history_unlocked(history)
                return ok_with_state("保存成功")
            except Exception as e:
                return _format_response({"status": "error", "message": f"保存失败: {e}"}, 500)

    return _format_response({"status": "error", "message": "未知请求"}, 400)
