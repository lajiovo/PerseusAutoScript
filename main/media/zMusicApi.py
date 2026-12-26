from concurrent.futures import ThreadPoolExecutor
import datetime
import hashlib
import json
import mimetypes
import os
from pathlib import Path
import re
import subprocess
import sys
import threading
from flask import Blueprint, abort, request, send_file

from notify.xBarkCustom import PerseusErrorMsg, PerseusNotifyMsg
from core.xConfig import get_config
from media.xFfmpeg import process_audio as ffmrun
from core.xPath import PROJECT_ROOT

music_bp = Blueprint("music_bp", __name__, url_prefix="/music")

AUDIO_EXTENSIONS = {".mp3", ".flac", ".m4a", ".wav", ".ogg", ".opus", ".aac", ".wma"}

CACHE_DIR = Path(PROJECT_ROOT) / "servercache" / "music"
META_CACHE_FILE = CACHE_DIR / "metadata_cache.json"
COVER_CACHE_DIR = CACHE_DIR / "covers"

_meta_cache_lock = threading.Lock()
_meta_cache = None

ffmpeg_thread = None
_ffm_lock = threading.Lock()
_ffm_state = {
    "running": False,
    "mode": None,
    "target": None,
    "started_at": None,
    "finished_at": None,
    "last_status": "idle",
    "last_message": "空闲",
}


def _format_response(result_data, status_code=200):
    if isinstance(result_data, (dict, list)):
        body = json.dumps(result_data, ensure_ascii=False)
    else:
        body = str(result_data)
    return body, status_code, {"Content-Type": "application/json"}


def _get_music_dirs():
    """参考 zFfmpeg.py 获取导入（源）与导出（目标）文件夹"""
    src_cfg = get_config("ffmpeg.paths.src_dir")
    dst_cfg = get_config("ffmpeg.paths.dst_dir")
    src_dir = Path(src_cfg) if src_cfg else None
    dst_dir = Path(dst_cfg) if dst_cfg else None
    return src_dir, dst_dir


def _get_audio_config():
    return {
        "filter": get_config("ffmpeg.audio.filter", default="loudnorm=I=-50:LRA=11:TP=-1.5, dynaudnorm"),
        "bitrate": get_config("ffmpeg.audio.bitrate", default="64k"),
    }


def _resolve_folder(folder: str):
    src_dir, dst_dir = _get_music_dirs()
    if folder == "src":
        return src_dir
    if folder == "dst":
        return dst_dir
    return None


def _safe_file_path(folder: str, filename: str):
    base_dir = _resolve_folder(folder)
    if base_dir is None or not filename:
        return None
    # 禁止路径穿越，仅允许直接位于目标目录下的文件名
    clean_name = os.path.basename(filename)
    if clean_name != filename or clean_name in (".", ".."):
        return None
    try:
        base_resolved = base_dir.resolve()
        target_resolved = (base_dir / clean_name).resolve()
        if target_resolved.parent != base_resolved:
            return None
        return target_resolved
    except Exception:
        return None


def _sanitize_upload_filename(raw_name: str) -> str:
    name = os.path.basename(raw_name.replace("\\", "/")).strip()
    # 移除 Windows 非法文件名字符
    name = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", name)
    name = name.strip(". ")
    return name


def _now_iso():
    return datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def _load_meta_cache():
    global _meta_cache
    with _meta_cache_lock:
        if _meta_cache is not None:
            return _meta_cache
        try:
            if META_CACHE_FILE.exists():
                with open(META_CACHE_FILE, "r", encoding="utf-8") as f:
                    data = json.load(f)
                    if isinstance(data, dict):
                        _meta_cache = data
                        return _meta_cache
        except Exception as e:
            print(f"⚠️ 读取音乐元数据缓存失败: {e}")
        _meta_cache = {}
        return _meta_cache


def _save_meta_cache():
    with _meta_cache_lock:
        if _meta_cache is None:
            return
        try:
            CACHE_DIR.mkdir(parents=True, exist_ok=True)
            tmp_file = META_CACHE_FILE.with_suffix(".tmp")
            with open(tmp_file, "w", encoding="utf-8") as f:
                json.dump(_meta_cache, f, ensure_ascii=False)
            tmp_file.replace(META_CACHE_FILE)
        except Exception as e:
            print(f"⚠️ 保存音乐元数据缓存失败: {e}")


def _subprocess_kwargs():
    kwargs = {}
    if sys.platform.startswith("win"):
        kwargs["creationflags"] = subprocess.CREATE_NO_WINDOW
    return kwargs


def _probe_audio_metadata(file_path: Path) -> dict:
    """通过 ffprobe 提取音频元数据（时长、码率、歌手、专辑、标题、内嵌封面标记等）"""
    meta = {
        "title": "",
        "artist": "",
        "album": "",
        "date": "",
        "genre": "",
        "track": "",
        "duration": 0.0,
        "bitrate": 0,
        "codec": file_path.suffix.lstrip(".").lower(),
        "has_cover": False,
    }
    cmd = [
        "ffprobe",
        "-v",
        "quiet",
        "-print_format",
        "json",
        "-show_format",
        "-show_streams",
        str(file_path),
    ]
    try:
        res = subprocess.run(
            cmd,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            timeout=10,
            **_subprocess_kwargs(),
        )
        if res.returncode != 0 or not res.stdout:
            return meta

        data = json.loads(res.stdout.decode("utf-8", errors="ignore"))
        fmt = data.get("format") or {}
        streams = data.get("streams") or []

        if fmt.get("duration"):
            try:
                meta["duration"] = round(float(fmt["duration"]), 2)
            except (ValueError, TypeError):
                pass

        if fmt.get("bit_rate"):
            try:
                meta["bitrate"] = int(round(float(fmt["bit_rate"]) / 1000.0))
            except (ValueError, TypeError):
                pass

        # 合并 format tags 与 stream tags（大小写不敏感）
        tags_ci = {}
        for s in streams:
            for k, v in (s.get("tags") or {}).items():
                tags_ci[str(k).lower()] = str(v).strip()
        for k, v in (fmt.get("tags") or {}).items():
            tags_ci[str(k).lower()] = str(v).strip()

        meta["title"] = tags_ci.get("title", "")
        meta["artist"] = tags_ci.get("artist") or tags_ci.get("album_artist") or ""
        meta["album"] = tags_ci.get("album", "")
        meta["date"] = tags_ci.get("date") or tags_ci.get("year") or tags_ci.get("tdrc") or ""
        meta["genre"] = tags_ci.get("genre", "")
        meta["track"] = tags_ci.get("track", "")

        for s in streams:
            ctype = s.get("codec_type")
            if ctype == "audio":
                if s.get("codec_name"):
                    meta["codec"] = str(s["codec_name"]).lower()
                if not meta["bitrate"] and s.get("bit_rate"):
                    try:
                        meta["bitrate"] = int(round(float(s["bit_rate"]) / 1000.0))
                    except (ValueError, TypeError):
                        pass
            elif ctype == "video":
                disp = s.get("disposition") or {}
                if disp.get("attached_pic") == 1 or s.get("codec_name") in ("mjpeg", "png", "bmp", "webp"):
                    meta["has_cover"] = True
    except Exception:
        pass

    return meta


def _scan_dir_files(folder_type: str, directory: Path, force_refresh: bool = False):
    """扫描单个目录内的音频文件并结合磁盘缓存补全元数据"""
    if directory is None or not directory.exists() or not directory.is_dir():
        return []

    cache = _load_meta_cache()
    entries = []
    to_probe = []

    for entry in os.scandir(directory):
        if not entry.is_file():
            continue
        path = Path(entry.path)
        ext = path.suffix.lower()
        if ext not in AUDIO_EXTENSIONS:
            continue
        try:
            st = entry.stat()
        except OSError:
            continue

        cache_key = f"{folder_type}:{entry.name}"
        cached = None if force_refresh else cache.get(cache_key)
        if (
            cached
            and cached.get("size") == st.st_size
            and cached.get("mtime_ns") == st.st_mtime_ns
            and isinstance(cached.get("meta"), dict)
        ):
            meta = cached["meta"]
        else:
            meta = None
            to_probe.append((cache_key, path, st.st_size, st.st_mtime_ns))

        entries.append(
            {
                "cache_key": cache_key,
                "folder": folder_type,
                "filename": entry.name,
                "stem": path.stem,
                "ext": ext.lstrip("."),
                "size": st.st_size,
                "ctime": st.st_ctime,
                "mtime": st.st_mtime,
                "mtime_ns": st.st_mtime_ns,
                "meta": meta,
            }
        )

    if to_probe:
        probed_results = {}
        max_workers = min(8, max(2, len(to_probe)))
        with ThreadPoolExecutor(max_workers=max_workers) as pool:
            futures = {
                pool.submit(_probe_audio_metadata, path): (ckey, size, mtime_ns)
                for ckey, path, size, mtime_ns in to_probe
            }
            for fut, (ckey, size, mtime_ns) in futures.items():
                try:
                    m = fut.result()
                except Exception:
                    m = {
                        "title": "",
                        "artist": "",
                        "album": "",
                        "date": "",
                        "genre": "",
                        "track": "",
                        "duration": 0.0,
                        "bitrate": 0,
                        "codec": "",
                        "has_cover": False,
                    }
                probed_results[ckey] = m
                with _meta_cache_lock:
                    cache[ckey] = {"size": size, "mtime_ns": mtime_ns, "meta": m}

        for item in entries:
            if item["meta"] is None:
                item["meta"] = probed_results.get(item["cache_key"], {})
        _save_meta_cache()

    return entries


def _infer_title_artist_from_stem(stem: str):
    """当音频文件缺少元数据标签时，尝试从常见命名格式推断歌手与标题"""
    clean = stem[:-4] if stem.lower().endswith("_64k") else stem
    if " - " in clean:
        left, right = clean.split(" - ", 1)
        left, right = left.strip(), right.strip()
        if left and right:
            return right, left
    return clean, ""


def _build_music_library(force_refresh: bool = False):
    src_dir, dst_dir = _get_music_dirs()
    src_exists = bool(src_dir and src_dir.exists())
    dst_exists = bool(dst_dir and dst_dir.exists())

    src_entries = _scan_dir_files("src", src_dir, force_refresh=force_refresh)
    dst_entries = _scan_dir_files("dst", dst_dir, force_refresh=force_refresh)

    # 按规范化 key（不区分大小写）进行源文件与压缩文件的配对
    # 规则与 zFfmpeg.py 保持一致: src/<stem>.mp3 -> dst/<stem>_64k.mp3
    groups = {}

    for item in src_entries:
        stem = item["stem"]
        base_stem = stem[:-4] if stem.lower().endswith("_64k") else stem
        norm_key = base_stem.lower()
        if norm_key not in groups:
            groups[norm_key] = {"display_stem": base_stem, "src": None, "dst": None}
        # 若同 stem 有多个源格式，优先保留较大文件或 mp3
        existing = groups[norm_key]["src"]
        if existing is None or (existing["ext"] != "mp3" and item["ext"] == "mp3"):
            groups[norm_key]["src"] = item

    for item in dst_entries:
        stem = item["stem"]
        base_stem = stem[:-4] if stem.lower().endswith("_64k") else stem
        norm_key = base_stem.lower()
        if norm_key not in groups:
            groups[norm_key] = {"display_stem": base_stem, "src": None, "dst": None}
        existing = groups[norm_key]["dst"]
        if existing is None or (not existing["stem"].lower().endswith("_64k") and stem.lower().endswith("_64k")):
            groups[norm_key]["dst"] = item

    tracks = []
    artists_map = {}
    albums_map = {}

    total_src_size = 0
    total_dst_size = 0
    paired_src_size = 0
    paired_dst_size = 0
    paired_count = 0
    src_only_count = 0
    dst_only_count = 0

    for norm_key, grp in groups.items():
        src = grp["src"]
        dst = grp["dst"]
        display_stem = grp["display_stem"]

        src_meta = (src or {}).get("meta") or {}
        dst_meta = (dst or {}).get("meta") or {}

        # zFfmpeg.py 会清空目标文件的 title/album 等标签仅保留 artist，因此元数据优先取源文件
        inferred_title, inferred_artist = _infer_title_artist_from_stem(display_stem)
        title = src_meta.get("title") or dst_meta.get("title") or inferred_title or display_stem
        artist = src_meta.get("artist") or dst_meta.get("artist") or inferred_artist or "未知歌手"
        album = src_meta.get("album") or dst_meta.get("album") or "未知专辑"
        date_str = src_meta.get("date") or dst_meta.get("date") or ""
        genre = src_meta.get("genre") or dst_meta.get("genre") or ""
        duration = src_meta.get("duration") or dst_meta.get("duration") or 0.0

        cover_folder = None
        cover_filename = None
        if src and src_meta.get("has_cover"):
            cover_folder = "src"
            cover_filename = src["filename"]
        elif dst and dst_meta.get("has_cover"):
            cover_folder = "dst"
            cover_filename = dst["filename"]

        if src and dst:
            status = "paired"
            paired_count += 1
            total_src_size += src["size"]
            total_dst_size += dst["size"]
            paired_src_size += src["size"]
            paired_dst_size += dst["size"]
            saved_bytes = src["size"] - dst["size"]
            compression_ratio = round((saved_bytes / src["size"]) * 100.0, 2) if src["size"] > 0 else 0.0
            size_ratio = round(src["size"] / dst["size"], 2) if dst["size"] > 0 else 0.0
        elif src:
            status = "src_only"
            src_only_count += 1
            total_src_size += src["size"]
            saved_bytes = 0
            compression_ratio = 0.0
            size_ratio = 0.0
        else:
            status = "dst_only"
            dst_only_count += 1
            total_dst_size += dst["size"]
            saved_bytes = 0
            compression_ratio = 0.0
            size_ratio = 0.0

        created_at = src["ctime"] if src else dst["ctime"]
        updated_at = max(src["mtime"] if src else 0.0, dst["mtime"] if dst else 0.0)
        track_id = hashlib.sha1(norm_key.encode("utf-8")).hexdigest()[:12]

        def _file_info(entry):
            if not entry:
                return None
            m = entry.get("meta") or {}
            return {
                "filename": entry["filename"],
                "ext": entry["ext"],
                "size": entry["size"],
                "ctime": entry["ctime"],
                "mtime": entry["mtime"],
                "bitrate": m.get("bitrate", 0),
                "codec": m.get("codec", entry["ext"]),
                "duration": m.get("duration", 0.0),
                "has_cover": bool(m.get("has_cover")),
            }

        track = {
            "id": track_id,
            "key": display_stem,
            "title": title,
            "artist": artist,
            "album": album,
            "date": date_str,
            "genre": genre,
            "duration": duration,
            "status": status,
            "created_at": created_at,
            "updated_at": updated_at,
            "has_cover": cover_folder is not None,
            "cover_folder": cover_folder,
            "cover_filename": cover_filename,
            "src": _file_info(src),
            "dst": _file_info(dst),
            "saved_bytes": saved_bytes,
            "compression_ratio": compression_ratio,
            "size_ratio": size_ratio,
        }
        tracks.append(track)

        # 统计歌手与专辑聚合
        a_stat = artists_map.setdefault(artist, {"name": artist, "count": 0, "src_size": 0, "dst_size": 0})
        a_stat["count"] += 1
        a_stat["src_size"] += src["size"] if src else 0
        a_stat["dst_size"] += dst["size"] if dst else 0

        alb_stat = albums_map.setdefault(
            album,
            {"name": album, "artist": artist, "count": 0, "src_size": 0, "dst_size": 0, "cover_folder": cover_folder, "cover_filename": cover_filename},
        )
        alb_stat["count"] += 1
        alb_stat["src_size"] += src["size"] if src else 0
        alb_stat["dst_size"] += dst["size"] if dst else 0
        if not alb_stat["cover_filename"] and cover_filename:
            alb_stat["cover_folder"] = cover_folder
            alb_stat["cover_filename"] = cover_filename

    tracks.sort(key=lambda t: t["created_at"], reverse=True)
    artists = sorted(artists_map.values(), key=lambda x: (-x["count"], x["name"].lower()))
    albums = sorted(albums_map.values(), key=lambda x: (-x["count"], x["name"].lower()))

    paired_saved = paired_src_size - paired_dst_size
    overall_ratio = round((paired_saved / paired_src_size) * 100.0, 2) if paired_src_size > 0 else 0.0

    audio_cfg = _get_audio_config()
    summary = {
        "total_tracks": len(tracks),
        "paired_count": paired_count,
        "src_only_count": src_only_count,
        "dst_only_count": dst_only_count,
        "total_src_size": total_src_size,
        "total_dst_size": total_dst_size,
        "paired_src_size": paired_src_size,
        "paired_dst_size": paired_dst_size,
        "total_saved_bytes": paired_saved,
        "overall_compression_ratio": overall_ratio,
        "unique_artists": len(artists),
        "unique_albums": len(albums),
        "src_dir": str(src_dir) if src_dir else "",
        "dst_dir": str(dst_dir) if dst_dir else "",
        "src_exists": src_exists,
        "dst_exists": dst_exists,
        "bitrate": audio_cfg["bitrate"],
        "filter": audio_cfg["filter"],
    }

    with _ffm_lock:
        ffm_snapshot = dict(_ffm_state)

    return {
        "status": "ok",
        "summary": summary,
        "tracks": tracks,
        "artists": artists,
        "albums": albums,
        "ffm": ffm_snapshot,
    }


def _compress_single_file(src_file: Path, overwrite: bool = False):
    """参考 zFfmpeg.py 参数对单个源文件执行 ffmpeg 压缩"""
    _, dst_dir = _get_music_dirs()
    if dst_dir is None:
        raise ValueError("未配置 ffmpeg.paths.dst_dir")
    dst_dir.mkdir(parents=True, exist_ok=True)

    if src_file.stem.lower().endswith("_64k"):
        raise ValueError("该文件已经是 _64k 压缩文件，无需重复压缩")

    out_filename = f"{src_file.stem}_64k.mp3"
    dst_file = dst_dir / out_filename

    if dst_file.exists() and not overwrite:
        return {"skipped": True, "dst_filename": out_filename, "message": f"目标文件已存在: {out_filename}"}

    audio_cfg = _get_audio_config()
    cmd = [
        "ffmpeg",
        "-y",
        "-i",
        str(src_file),
        "-vn",
        "-map_metadata",
        "0",
        "-metadata",
        "title=",
        "-metadata",
        "album=",
        "-metadata",
        "track=",
        "-metadata",
        "date=",
        "-metadata",
        "genre=",
        "-metadata",
        "comment=",
        "-af",
        audio_cfg["filter"],
        "-c:a",
        "libmp3lame",
        "-b:a",
        audio_cfg["bitrate"],
        str(dst_file),
    ]

    res = subprocess.run(
        cmd,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.PIPE,
        **_subprocess_kwargs(),
    )
    if res.returncode != 0:
        err_msg = res.stderr.decode("utf-8", errors="ignore")[-400:]
        raise RuntimeError(f"ffmpeg 处理失败: {err_msg}")

    # 清除缓存以便下次扫描读取最新大小与元数据
    with _meta_cache_lock:
        if _meta_cache is not None:
            _meta_cache.pop(f"dst:{out_filename}", None)

    src_size = src_file.stat().st_size
    dst_size = dst_file.stat().st_size
    saved = src_size - dst_size
    ratio = round((saved / src_size) * 100.0, 2) if src_size > 0 else 0.0

    return {
        "skipped": False,
        "dst_filename": out_filename,
        "src_size": src_size,
        "dst_size": dst_size,
        "saved_bytes": saved,
        "compression_ratio": ratio,
        "message": f"压缩完成: {out_filename} (节省 {ratio}%)",
    }


def _run_batch_ffm_worker():
    try:
        ffmrun()
        with _ffm_lock:
            _ffm_state["running"] = False
            _ffm_state["finished_at"] = _now_iso()
            _ffm_state["last_status"] = "ok"
            _ffm_state["last_message"] = "批量 FFMPEG 压缩处理完成"
    except Exception as e:
        with _ffm_lock:
            _ffm_state["running"] = False
            _ffm_state["finished_at"] = _now_iso()
            _ffm_state["last_status"] = "error"
            _ffm_state["last_message"] = f"批量 FFMPEG 处理异常: {e}"
        PerseusErrorMsg("FFMPEG 批量处理异常", str(e))


# ==================== FFMPEG 路由 ====================

@music_bp.route("/ffm", methods=["GET", "POST"])
def handle_music_ffm():
    """接收 /music/ffm 请求：单开线程执行 ffmrun()"""
    global ffmpeg_thread
    try:
        with _ffm_lock:
            if _ffm_state["running"] and ffmpeg_thread and ffmpeg_thread.is_alive():
                return _format_response(
                    {
                        "status": "running",
                        "message": "ffmrun() 正在后台运行中，请稍候...",
                        "ffm": dict(_ffm_state),
                    },
                    200,
                )
            _ffm_state["running"] = True
            _ffm_state["mode"] = "batch"
            _ffm_state["target"] = "all"
            _ffm_state["started_at"] = _now_iso()
            _ffm_state["finished_at"] = None
            _ffm_state["last_status"] = "running"
            _ffm_state["last_message"] = "正在后台执行批量 FFMPEG 压缩..."

        print("🧵 正在单开线程运行 ffmrun()...")
        ffmpeg_thread = threading.Thread(target=_run_batch_ffm_worker, daemon=True)
        ffmpeg_thread.start()

        payload = {
            "status": "ok",
            "message": "ffmrun() 已在后台单开线程成功启动",
        }
        PerseusNotifyMsg("FFMPEG 处理已启动", payload["message"])
        return _format_response(payload, 200)
    except Exception as e:
        with _ffm_lock:
            _ffm_state["running"] = False
            _ffm_state["last_status"] = "error"
            _ffm_state["last_message"] = f"ffmrun 启动失败: {e}"
        print(f"❌ ffmrun 启动失败: {e}")
        payload = {
            "status": "error",
            "message": f"ffmrun 启动失败: {str(e)}",
        }
        PerseusErrorMsg("", str(payload))
        return _format_response(payload, 500)


@music_bp.route("/ffm/status", methods=["GET"])
def handle_music_ffm_status():
    """查询当前 FFMPEG 压缩任务状态"""
    with _ffm_lock:
        snapshot = dict(_ffm_state)
    audio_cfg = _get_audio_config()
    snapshot["bitrate"] = audio_cfg["bitrate"]
    snapshot["filter"] = audio_cfg["filter"]
    return _format_response({"status": "ok", "ffm": snapshot}, 200)


@music_bp.route("/ffm/single", methods=["POST"])
def handle_music_ffm_single():
    """对单个源文件执行 FFMPEG 压缩"""
    data = request.get_json(silent=True) or {}
    filename = data.get("filename") or request.form.get("filename") or ""
    overwrite = bool(data.get("overwrite", False))

    src_file = _safe_file_path("src", filename)
    if src_file is None or not src_file.exists():
        return _format_response({"status": "error", "message": f"源文件不存在: {filename}"}, 404)

    try:
        result = _compress_single_file(src_file, overwrite=overwrite)
        return _format_response({"status": "ok", **result}, 200)
    except FileNotFoundError:
        return _format_response(
            {"status": "error", "message": "未找到 ffmpeg 程序，请确认已添加到系统 PATH"},
            500,
        )
    except Exception as e:
        return _format_response({"status": "error", "message": str(e)}, 500)


# ==================== 音乐文件管理路由 ====================

@music_bp.route("/list", methods=["GET"])
def handle_music_list():
    """扫描导入/导出文件夹，返回音乐列表、元数据、压缩对比与聚合统计"""
    force_refresh = request.args.get("refresh", "0").lower() in ("1", "true", "yes")
    try:
        data = _build_music_library(force_refresh=force_refresh)
        return _format_response(data, 200)
    except Exception as e:
        print(f"❌ 扫描音乐库失败: {e}")
        return _format_response({"status": "error", "message": f"扫描音乐库失败: {e}"}, 500)


@music_bp.route("/stream/<folder>/<path:filename>", methods=["GET"])
def handle_music_stream(folder, filename):
    """流式播放音频（支持 HTTP Range 拖拽进度条）"""
    file_path = _safe_file_path(folder, filename)
    if file_path is None or not file_path.exists():
        abort(404)
    mime_type, _ = mimetypes.guess_type(str(file_path))
    return send_file(
        str(file_path),
        mimetype=mime_type or "audio/mpeg",
        as_attachment=False,
        conditional=True,
    )


@music_bp.route("/download/<folder>/<path:filename>", methods=["GET"])
def handle_music_download(folder, filename):
    """下载源文件或压缩后的音乐文件"""
    file_path = _safe_file_path(folder, filename)
    if file_path is None or not file_path.exists():
        abort(404)
    return send_file(
        str(file_path),
        as_attachment=True,
        download_name=file_path.name,
    )


@music_bp.route("/cover/<folder>/<path:filename>", methods=["GET"])
def handle_music_cover(folder, filename):
    """提取并缓存内嵌专辑封面图片"""
    file_path = _safe_file_path(folder, filename)
    if file_path is None or not file_path.exists():
        abort(404)

    try:
        st = file_path.stat()
        key = hashlib.sha1(f"{folder}:{file_path.name}:{st.st_size}:{st.st_mtime_ns}".encode("utf-8")).hexdigest()
        COVER_CACHE_DIR.mkdir(parents=True, exist_ok=True)
        cover_path = COVER_CACHE_DIR / f"{key}.jpg"

        if not cover_path.exists():
            cmd = [
                "ffmpeg",
                "-y",
                "-i",
                str(file_path),
                "-an",
                "-vcodec",
                "mjpeg",
                "-frames:v",
                "1",
                str(cover_path),
            ]
            res = subprocess.run(
                cmd,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                timeout=8,
                **_subprocess_kwargs(),
            )
            if res.returncode != 0 or not cover_path.exists() or cover_path.stat().st_size == 0:
                if cover_path.exists():
                    cover_path.unlink(missing_ok=True)
                abort(404)

        resp = send_file(str(cover_path), mimetype="image/jpeg", conditional=True)
        resp.headers["Cache-Control"] = "public, max-age=86400"
        return resp
    except Exception:
        abort(404)


@music_bp.route("/upload", methods=["POST"])
def handle_music_upload():
    """上传一个或多个音频文件到源目录（src）或导出目录（dst），可选上传后自动压缩"""
    target = (request.form.get("target") or "src").strip().lower()
    if target not in ("src", "dst"):
        return _format_response({"status": "error", "message": "无效的目标目录，仅支持 src 或 dst"}, 400)

    target_dir = _resolve_folder(target)
    if target_dir is None:
        return _format_response({"status": "error", "message": f"未配置 {target} 目录路径"}, 500)

    target_dir.mkdir(parents=True, exist_ok=True)

    overwrite = (request.form.get("overwrite") or "false").lower() in ("1", "true", "yes")
    auto_compress = (request.form.get("auto_compress") or "false").lower() in ("1", "true", "yes")

    files = request.files.getlist("files")
    if not files and "file" in request.files:
        files = [request.files["file"]]

    if not files:
        return _format_response({"status": "error", "message": "未接收到上传文件"}, 400)

    uploaded = []
    errors = []

    for f in files:
        if not f or not f.filename:
            continue
        clean_name = _sanitize_upload_filename(f.filename)
        if not clean_name:
            errors.append({"filename": f.filename, "error": "文件名无效"})
            continue

        ext = Path(clean_name).suffix.lower()
        if ext not in AUDIO_EXTENSIONS:
            errors.append({"filename": clean_name, "error": f"不支持的音频格式: {ext}"})
            continue

        save_path = target_dir / clean_name
        if save_path.exists() and not overwrite:
            errors.append({"filename": clean_name, "error": "文件已存在（未勾选覆盖）"})
            continue

        try:
            f.save(str(save_path))
            with _meta_cache_lock:
                if _meta_cache is not None:
                    _meta_cache.pop(f"{target}:{clean_name}", None)

            item_res = {
                "filename": clean_name,
                "target": target,
                "size": save_path.stat().st_size,
            }
            if target == "src" and auto_compress and ext == ".mp3" and not save_path.stem.lower().endswith("_64k"):
                try:
                    item_res["compress"] = _compress_single_file(save_path, overwrite=overwrite)
                except Exception as ce:
                    item_res["compress_error"] = str(ce)
            uploaded.append(item_res)
        except Exception as e:
            errors.append({"filename": clean_name, "error": str(e)})

    status_code = 200 if uploaded else 400
    return _format_response(
        {
            "status": "ok" if uploaded else "error",
            "message": f"成功上传 {len(uploaded)} 个文件" + (f"，{len(errors)} 个失败" if errors else ""),
            "uploaded": uploaded,
            "errors": errors,
        },
        status_code,
    )


@music_bp.route("/delete", methods=["POST"])
def handle_music_delete():
    """删除源文件、压缩文件或两者"""
    data = request.get_json(silent=True) or {}
    folder = (data.get("folder") or "").strip().lower()
    targets = []

    if folder == "both":
        if data.get("src_filename"):
            targets.append(("src", data["src_filename"]))
        if data.get("dst_filename"):
            targets.append(("dst", data["dst_filename"]))
    elif folder in ("src", "dst"):
        fname = data.get("filename") or data.get(f"{folder}_filename") or ""
        if fname:
            targets.append((folder, fname))
    else:
        return _format_response({"status": "error", "message": "无效的删除目标 folder"}, 400)

    if not targets:
        return _format_response({"status": "error", "message": "缺少要删除的文件名"}, 400)

    deleted = []
    errors = []
    for fld, fname in targets:
        fp = _safe_file_path(fld, fname)
        if fp is None or not fp.exists():
            errors.append({"folder": fld, "filename": fname, "error": "文件不存在"})
            continue
        try:
            fp.unlink()
            with _meta_cache_lock:
                if _meta_cache is not None:
                    _meta_cache.pop(f"{fld}:{fname}", None)
            deleted.append({"folder": fld, "filename": fname})
        except Exception as e:
            errors.append({"folder": fld, "filename": fname, "error": str(e)})

    if deleted:
        _save_meta_cache()

    return _format_response(
        {
            "status": "ok" if deleted else "error",
            "message": f"已删除 {len(deleted)} 个文件" + (f"，{len(errors)} 个失败" if errors else ""),
            "deleted": deleted,
            "errors": errors,
        },
        200 if deleted else 400,
    )
