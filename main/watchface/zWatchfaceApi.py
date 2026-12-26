import base64
import datetime
import io
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
import time
import uuid
import zipfile
from flask import Blueprint, abort, request, send_file

from core.xPath import PROJECT_ROOT

watchface_bp = Blueprint("watchface_bp", __name__, url_prefix="/watchface")

RAW_DIR = Path(PROJECT_ROOT) / "watchface-raw"
PROJECTS_DIR = Path(PROJECT_ROOT) / "servercache" / "watchface_projects"
RUST_RELEASE_BIN = Path(PROJECT_ROOT) / "main" / "watchface" / "target" / "release" / "watchface-tool.exe"
RUST_DEBUG_BIN = Path(PROJECT_ROOT) / "main" / "watchface" / "target" / "debug" / "watchface-tool.exe"


def _format_response(data, status_code=200):
    body = json.dumps(data, ensure_ascii=False)
    return body, status_code, {"Content-Type": "application/json; charset=utf-8"}


def _get_rust_bin():
    if RUST_RELEASE_BIN.exists():
        return RUST_RELEASE_BIN
    if RUST_DEBUG_BIN.exists():
        return RUST_DEBUG_BIN
    return None


def _run_rust(args, timeout=120):
    exe = _get_rust_bin()
    if exe is None:
        return False, None, "Rust 引擎尚未编译 (main/watchface/target/release/watchface-tool.exe 不存在)"
    t0 = time.time()
    try:
        proc = subprocess.run(
            [str(exe)] + [str(a) for a in args],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout,
            creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0,
        )
        elapsed_ms = int((time.time() - t0) * 1000)
        if proc.returncode != 0:
            err_msg = (proc.stderr or proc.stdout or f"exit code {proc.returncode}").strip()
            return False, {"elapsed_ms": elapsed_ms}, err_msg
        out_text = proc.stdout.strip()
        try:
            parsed = json.loads(out_text) if out_text else {}
        except Exception:
            parsed = {"raw": out_text}
        if isinstance(parsed, dict):
            parsed["elapsed_ms"] = elapsed_ms
        return True, parsed, None
    except subprocess.TimeoutExpired:
        return False, None, f"Rust 引擎执行超时 ({timeout}s)"
    except Exception as e:
        return False, None, str(e)


def _safe_pid(pid: str):
    if not pid or not re.fullmatch(r"[A-Za-z0-9_\-]{1,64}", pid):
        return None
    p = (PROJECTS_DIR / pid).resolve()
    try:
        p.relative_to(PROJECTS_DIR.resolve())
    except ValueError:
        return None
    return p


def _safe_subpath(base_dir: Path, relpath: str):
    if not relpath:
        return None
    norm = relpath.replace("\\", "/").lstrip("/")
    if ".." in norm.split("/"):
        return None
    target = (base_dir / norm).resolve()
    try:
        target.relative_to(base_dir.resolve())
    except ValueError:
        return None
    return target


def _extract_xml_tag(xml_text: str, tag: str, default=""):
    m = re.search(rf"<{tag}>(.*?)</{tag}>", xml_text, re.DOTALL)
    return m.group(1).strip() if m else default


def _list_raw_watchfaces():
    items = []
    if not RAW_DIR.is_dir():
        return items
    for entry in sorted(RAW_DIR.iterdir(), key=lambda x: x.name):
        if not entry.is_dir():
            continue
        bin_path = entry / "resource.bin"
        if not bin_path.exists():
            continue
        desc_path = entry / "description.xml"
        name = entry.name
        author = ""
        wf_type = "normal"
        size_str = "432x514"
        device_type = "P65"
        if desc_path.exists():
            try:
                xml = desc_path.read_text(encoding="utf-8", errors="ignore")
                name = _extract_xml_tag(xml, "name", name)
                author = _extract_xml_tag(xml, "author", "")
                wf_type = _extract_xml_tag(xml, "watchfaceType", "normal")
                size_str = _extract_xml_tag(xml, "size", "432x514")
                device_type = _extract_xml_tag(xml, "deviceType", "P65")
            except Exception:
                pass
        has_preview = (entry / "preview" / "preview.png").exists() or (entry / "preview" / "style_1_static.png").exists()
        items.append({
            "folder": entry.name,
            "name": name,
            "author": author,
            "watchface_type": wf_type,
            "size": size_str,
            "device_type": device_type,
            "bin_size": bin_path.stat().st_size,
            "preview_url": f"/watchface/raw/{entry.name}/preview" if has_preview else None,
        })
    return items


def _list_projects():
    PROJECTS_DIR.mkdir(parents=True, exist_ok=True)
    items = []
    for entry in sorted(PROJECTS_DIR.iterdir(), key=lambda x: x.stat().st_mtime, reverse=True):
        if not entry.is_dir():
            continue
        pj = entry / "project.json"
        if not pj.exists():
            continue
        try:
            data = json.loads(pj.read_text(encoding="utf-8"))
            themes = data.get("themes", [])
            preview_rel = None
            for th in themes:
                if not th.get("is_aod") and th.get("preview_image"):
                    preview_rel = th["preview_image"]
                    break
            items.append({
                "id": entry.name,
                "name": data.get("name", entry.name),
                "pkg_name": data.get("pkg_name", ""),
                "author": data.get("author", ""),
                "watchface_type": data.get("watchface_type", "normal"),
                "width": data.get("width", 432),
                "height": data.get("height", 514),
                "theme_count": len(themes),
                "updated_at": datetime.datetime.fromtimestamp(pj.stat().st_mtime).strftime("%Y-%m-%d %H:%M:%S"),
                "preview_url": f"/watchface/project/{entry.name}/asset/{preview_rel}" if preview_rel else None,
            })
        except Exception:
            continue
    return items


def _list_project_assets(project_dir: Path):
    assets_dir = project_dir / "assets"
    assets = []
    if not assets_dir.is_dir():
        return assets
    for root, _, files in os.walk(assets_dir):
        for fname in sorted(files):
            if not fname.lower().endswith(".png"):
                continue
            full = Path(root) / fname
            rel = full.relative_to(assets_dir).as_posix()
            if rel.startswith("preview_"):
                category = "preview"
            elif rel.startswith("raw_resources/"):
                category = "raw"
            elif rel.startswith("uploads/"):
                category = "upload"
            elif rel.startswith("arr_"):
                category = "array"
            else:
                category = "image"
            assets.append({
                "path": rel,
                "name": fname,
                "category": category,
                "size": full.stat().st_size,
            })
    return assets


@watchface_bp.route("/status", methods=["GET"])
def api_status():
    exe = _get_rust_bin()
    return _format_response({
        "ok": True,
        "engine_ready": exe is not None,
        "engine_path": str(exe) if exe else None,
        "raw_watchfaces": _list_raw_watchfaces(),
        "projects": _list_projects(),
    })


@watchface_bp.route("/raw/<folder>/preview", methods=["GET"])
def api_raw_preview(folder):
    if not re.fullmatch(r"[A-Za-z0-9_\-\.]{1,128}", folder):
        abort(400)
    target_dir = (RAW_DIR / folder / "preview").resolve()
    try:
        target_dir.relative_to(RAW_DIR.resolve())
    except ValueError:
        abort(403)
    for cand in ["preview.png", "style_1_static.png", "market-preview.png"]:
        p = target_dir / cand
        if p.exists():
            return send_file(p, mimetype="image/png")
    abort(404)


@watchface_bp.route("/project/create", methods=["POST"])
def api_project_create():
    payload = request.get_json(silent=True) or {}
    name = (payload.get("name") or "新建自定义表盘").strip()[:48]
    pkg_name = (payload.get("pkg_name") or str(int(time.time() * 100))[:12]).strip()
    author = (payload.get("author") or "Perseus").strip()
    width = int(payload.get("width") or 432)
    height = int(payload.get("height") or 514)

    pid = f"wf_{datetime.datetime.now().strftime('%Y%m%d_%H%M%S')}_{uuid.uuid4().hex[:6]}"
    pdir = PROJECTS_DIR / pid
    (pdir / "assets").mkdir(parents=True, exist_ok=True)

    project = {
        "version": 1,
        "proto_ver": 0x0903,
        "flags_04": 0x10000,
        "flags_14": 0x10000,
        "header_flag_1e": 0x44,
        "pkg_name": pkg_name,
        "name": name,
        "author": author,
        "device_type": "P65",
        "watchface_type": "normal",
        "width": width,
        "height": height,
        "themes": [
            {
                "id": "theme_0",
                "name": "样式1",
                "is_aod": False,
                "type_or_bg": 0x80000000,
                "preview_image": None,
                "layers": [],
                "slots": [],
            },
            {
                "id": "theme_1",
                "name": "样式1",
                "is_aod": True,
                "type_or_bg": 0x80000000,
                "preview_image": None,
                "layers": [],
                "slots": [],
            },
        ],
    }
    (pdir / "project.json").write_text(json.dumps(project, ensure_ascii=False, indent=2), encoding="utf-8")
    return _format_response({"ok": True, "project_id": pid, "project": project, "assets": []})


@watchface_bp.route("/import/raw", methods=["POST"])
def api_import_raw():
    payload = request.get_json(silent=True) or {}
    folder = (payload.get("folder") or "").strip()
    if not re.fullmatch(r"[A-Za-z0-9_\-\.]{1,128}", folder):
        return _format_response({"ok": False, "error": "无效的表盘目录名"}, 400)
    src_dir = (RAW_DIR / folder).resolve()
    try:
        src_dir.relative_to(RAW_DIR.resolve())
    except ValueError:
        return _format_response({"ok": False, "error": "非法路径"}, 403)
    if not src_dir.is_dir() or not (src_dir / "resource.bin").exists():
        return _format_response({"ok": False, "error": "目标目录不存在或缺少 resource.bin"}, 404)

    pid = f"raw_{folder[:10]}_{uuid.uuid4().hex[:6]}"
    out_dir = PROJECTS_DIR / pid
    out_dir.mkdir(parents=True, exist_ok=True)

    ok, result, err = _run_rust(["import-dir", str(src_dir), str(out_dir)])
    if not ok:
        shutil.rmtree(out_dir, ignore_errors=True)
        return _format_response({"ok": False, "error": f"拆解表盘失败: {err}"}, 500)

    project = json.loads((out_dir / "project.json").read_text(encoding="utf-8"))
    assets = _list_project_assets(out_dir)
    return _format_response({
        "ok": True,
        "project_id": pid,
        "project": project,
        "assets": assets,
        "engine_meta": result,
    })


@watchface_bp.route("/import/upload", methods=["POST"])
def api_import_upload():
    file = request.files.get("file")
    if not file or not file.filename:
        return _format_response({"ok": False, "error": "未上传文件"}, 400)

    fname = file.filename.lower()
    pid = f"imp_{datetime.datetime.now().strftime('%Y%m%d_%H%M%S')}_{uuid.uuid4().hex[:6]}"
    out_dir = PROJECTS_DIR / pid
    out_dir.mkdir(parents=True, exist_ok=True)

    with tempfile.TemporaryDirectory() as tmpdir:
        tmp_path = Path(tmpdir)
        saved = tmp_path / os.path.basename(file.filename)
        file.save(saved)

        if fname.endswith(".zip"):
            extract_dir = tmp_path / "extracted"
            extract_dir.mkdir(parents=True, exist_ok=True)
            try:
                with zipfile.ZipFile(saved, "r") as zf:
                    zf.extractall(extract_dir)
            except Exception as e:
                shutil.rmtree(out_dir, ignore_errors=True)
                return _format_response({"ok": False, "error": f"解压 ZIP 失败: {e}"}, 400)

            # 查找包含 resource.bin 的目录
            bin_found = None
            for root, _, files in os.walk(extract_dir):
                if "resource.bin" in files:
                    bin_found = Path(root)
                    break
            if bin_found is None:
                # 若 zip 内直接是任意 .bin
                bins = list(extract_dir.rglob("*.bin"))
                if not bins:
                    shutil.rmtree(out_dir, ignore_errors=True)
                    return _format_response({"ok": False, "error": "ZIP 包中未找到 resource.bin 或 .bin 文件"}, 400)
                ok, result, err = _run_rust(["unpack", str(bins[0]), str(out_dir)])
            else:
                ok, result, err = _run_rust(["import-dir", str(bin_found), str(out_dir)])
        else:
            ok, result, err = _run_rust(["unpack", str(saved), str(out_dir)])

    if not ok:
        shutil.rmtree(out_dir, ignore_errors=True)
        return _format_response({"ok": False, "error": f"拆解失败: {err}"}, 500)

    project = json.loads((out_dir / "project.json").read_text(encoding="utf-8"))
    assets = _list_project_assets(out_dir)
    return _format_response({
        "ok": True,
        "project_id": pid,
        "project": project,
        "assets": assets,
        "engine_meta": result,
    })


@watchface_bp.route("/project/<pid>", methods=["GET"])
def api_project_get(pid):
    pdir = _safe_pid(pid)
    if not pdir or not (pdir / "project.json").exists():
        return _format_response({"ok": False, "error": "工程不存在"}, 404)
    project = json.loads((pdir / "project.json").read_text(encoding="utf-8"))
    assets = _list_project_assets(pdir)
    return _format_response({"ok": True, "project_id": pid, "project": project, "assets": assets})


@watchface_bp.route("/project/<pid>/save", methods=["POST"])
def api_project_save(pid):
    pdir = _safe_pid(pid)
    if not pdir or not pdir.is_dir():
        return _format_response({"ok": False, "error": "工程不存在"}, 404)
    payload = request.get_json(silent=True) or {}
    project = payload.get("project")
    if not isinstance(project, dict):
        return _format_response({"ok": False, "error": "缺少 project 数据"}, 400)

    # 可选更新当前 theme 的预览图
    preview_b64 = payload.get("preview_png_b64")
    preview_theme_idx = payload.get("preview_theme_idx")
    if preview_b64 and preview_theme_idx is not None:
        try:
            raw_b64 = preview_b64.split(",", 1)[-1]
            png_bytes = base64.b64decode(raw_b64)
            rel_name = f"preview_t{int(preview_theme_idx)}.png"
            (pdir / "assets" / rel_name).write_bytes(png_bytes)
            themes = project.get("themes", [])
            idx = int(preview_theme_idx)
            if 0 <= idx < len(themes) and not themes[idx].get("is_aod"):
                themes[idx]["preview_image"] = rel_name
        except Exception:
            pass

    (pdir / "project.json").write_text(json.dumps(project, ensure_ascii=False, indent=2), encoding="utf-8")
    return _format_response({"ok": True, "project_id": pid})


@watchface_bp.route("/project/<pid>", methods=["DELETE"])
def api_project_delete(pid):
    pdir = _safe_pid(pid)
    if not pdir or not pdir.is_dir():
        return _format_response({"ok": False, "error": "工程不存在"}, 404)
    shutil.rmtree(pdir, ignore_errors=True)
    return _format_response({"ok": True})


@watchface_bp.route("/project/<pid>/asset/<path:relpath>", methods=["GET"])
def api_asset_get(pid, relpath):
    pdir = _safe_pid(pid)
    if not pdir:
        abort(404)
    target = _safe_subpath(pdir / "assets", relpath)
    if not target or not target.is_file():
        abort(404)
    return send_file(target, mimetype="image/png", max_age=60)


@watchface_bp.route("/project/<pid>/asset/upload", methods=["POST"])
def api_asset_upload(pid):
    pdir = _safe_pid(pid)
    if not pdir or not pdir.is_dir():
        return _format_response({"ok": False, "error": "工程不存在"}, 404)
    files = request.files.getlist("files") or request.files.getlist("file")
    if not files:
        return _format_response({"ok": False, "error": "未选择文件"}, 400)

    upload_dir = pdir / "assets" / "uploads"
    upload_dir.mkdir(parents=True, exist_ok=True)
    uploaded = []

    for f in files:
        if not f or not f.filename:
            continue
        raw_name = os.path.basename(f.filename.replace("\\", "/"))
        stem = re.sub(r'[<>:"/\\|?*\x00-\x1f\s]+', "_", Path(raw_name).stem).strip("._") or "img"
        out_name = f"{stem}_{uuid.uuid4().hex[:6]}.png"
        out_path = upload_dir / out_name
        data = f.read()
        if raw_name.lower().endswith(".png"):
            out_path.write_bytes(data)
        else:
            # 非 PNG 自动通过 Pillow 转换为 RGBA PNG
            try:
                from PIL import Image
                im = Image.open(io.BytesIO(data)).convert("RGBA")
                im.save(out_path, format="PNG")
            except Exception as e:
                return _format_response({"ok": False, "error": f"转换图片 {raw_name} 为 PNG 失败: {e}"}, 400)
        uploaded.append({
            "path": f"uploads/{out_name}",
            "name": out_name,
            "category": "upload",
            "size": out_path.stat().st_size,
        })

    return _format_response({"ok": True, "uploaded": uploaded, "assets": _list_project_assets(pdir)})


@watchface_bp.route("/project/<pid>/asset/<path:relpath>", methods=["DELETE"])
def api_asset_delete(pid, relpath):
    pdir = _safe_pid(pid)
    if not pdir:
        return _format_response({"ok": False, "error": "工程不存在"}, 404)
    target = _safe_subpath(pdir / "assets", relpath)
    if not target or not target.is_file():
        return _format_response({"ok": False, "error": "素材不存在"}, 404)
    target.unlink(missing_ok=True)
    return _format_response({"ok": True, "assets": _list_project_assets(pdir)})


@watchface_bp.route("/project/<pid>/export", methods=["POST"])
def api_project_export(pid):
    pdir = _safe_pid(pid)
    if not pdir or not pdir.is_dir():
        return _format_response({"ok": False, "error": "工程不存在"}, 404)

    payload = request.get_json(silent=True) or {}
    # 支持导出前同步保存最新画布配置与预览图
    if isinstance(payload.get("project"), dict):
        project = payload["project"]
        previews = payload.get("previews") or {}
        for tidx_str, b64_str in previews.items():
            try:
                tidx = int(tidx_str)
                raw_b64 = b64_str.split(",", 1)[-1]
                png_bytes = base64.b64decode(raw_b64)
                rel_name = f"preview_t{tidx}.png"
                (pdir / "assets" / rel_name).write_bytes(png_bytes)
                themes = project.get("themes", [])
                if 0 <= tidx < len(themes) and not themes[tidx].get("is_aod"):
                    themes[tidx]["preview_image"] = rel_name
            except Exception:
                pass
        (pdir / "project.json").write_text(json.dumps(project, ensure_ascii=False, indent=2), encoding="utf-8")
    else:
        project = json.loads((pdir / "project.json").read_text(encoding="utf-8"))

    export_dir = pdir / "exports"
    export_dir.mkdir(parents=True, exist_ok=True)
    out_bin = export_dir / "resource.bin"

    ok, result, err = _run_rust(["pack", str(pdir), str(out_bin)])
    if not ok:
        return _format_response({"ok": False, "error": f"编译 resource.bin 失败: {err}"}, 500)

    # 同步打包一个完整 ZIP（含 resource.bin + description.xml + project.json + 预览图）
    safe_title = re.sub(r'[<>:"/\\|?*\x00-\x1f\s]+', "_", project.get("name") or pid).strip("._") or "watchface"
    zip_name = f"{safe_title}.zip"
    zip_path = export_dir / zip_name
    now_iso = datetime.datetime.now().strftime("%Y-%m-%dT%H:%M:%S+08:00")
    desc_xml = f"""<?xml version="1.0" encoding="utf-8"?>
<watch>
\t<shape>square</shape>
\t<name>{project.get('name', 'CustomWatchface')}</name>
\t<deviceType>{project.get('device_type', 'P65')}</deviceType>
\t<version>1.0.0</version>
\t<size>{project.get('width', 432)}x{project.get('height', 514)}</size>
\t<author>{project.get('author', 'Perseus')}</author>
\t<pkgName>{project.get('pkg_name', '120917999999')}</pkgName>
\t<watchOS>vela</watchOS>
\t<imageFormat>indexed8</imageFormat>
\t<imageCompression>true</imageCompression>
\t<watchfaceType>{project.get('watchface_type', 'normal')}</watchfaceType>
\t<webVersionExportAt>{now_iso}</webVersionExportAt>
</watch>
"""
    with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.write(out_bin, "resource.bin")
        zf.writestr("description.xml", desc_xml)
        zf.write(pdir / "project.json", "project.json")
        for th in project.get("themes", []):
            prev = th.get("preview_image")
            if prev and (pdir / "assets" / prev).exists():
                zf.write(pdir / "assets" / prev, f"preview/{prev}")

    return _format_response({
        "ok": True,
        "bin_size": out_bin.stat().st_size,
        "zip_size": zip_path.stat().st_size,
        "elapsed_ms": result.get("elapsed_ms", 0) if isinstance(result, dict) else 0,
        "bin_url": f"/watchface/project/{pid}/download/resource.bin",
        "zip_url": f"/watchface/project/{pid}/download/{zip_name}",
        "bin_filename": f"{safe_title}_resource.bin",
        "zip_filename": zip_name,
    })


@watchface_bp.route("/project/<pid>/download/<filename>", methods=["GET"])
def api_project_download(pid, filename):
    pdir = _safe_pid(pid)
    if not pdir:
        abort(404)
    target = _safe_subpath(pdir / "exports", filename)
    if not target or not target.is_file():
        abort(404)
    as_name = request.args.get("as") or filename
    return send_file(target, as_attachment=True, download_name=as_name)
