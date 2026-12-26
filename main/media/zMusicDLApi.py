import ctypes
import json
import os
import subprocess
import sys
import threading
import time
from flask import Blueprint

try:
    import win32gui
    import win32con
except ImportError:
    win32gui = None
    win32con = None

import media.xMusicDL as zMusicDL
from notify.xBarkCustom import PerseusErrorMsg, PerseusNotifyMsg
from core.xConfig import get_config

musicdl_bp = Blueprint("musicdl_bp", __name__, url_prefix="/music")

# MusicDL 配置
MUSIC_EXE_PATH = get_config("pushserver.music.exe_path")
MUSIC_PORT = get_config("pushserver.music.port", default=37777)
MUSIC_EXE_NAME = os.path.basename(MUSIC_EXE_PATH) if MUSIC_EXE_PATH else "music-dl-desktop-rust.exe"

musicdl_thread = None


def _format_response(result_data, status_code=200):
    if isinstance(result_data, (dict, list)):
        body = json.dumps(result_data, ensure_ascii=False)
    else:
        body = str(result_data)
    return body, status_code, {"Content-Type": "application/json"}


def _get_target_pids(exe_name=None):
    exe_name = exe_name or MUSIC_EXE_NAME
    pids = set()
    if not sys.platform.startswith("win"):
        return pids
    try:
        startupinfo = subprocess.STARTUPINFO()
        startupinfo.dwFlags |= subprocess.STARTF_USESHOWWINDOW
        startupinfo.wShowWindow = 0

        output = subprocess.check_output(
            ["tasklist", "/FI", f"IMAGENAME eq {exe_name}", "/FO", "CSV", "/NH"],
            stdin=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            timeout=5,
            startupinfo=startupinfo,
            creationflags=subprocess.CREATE_NO_WINDOW,
        ).decode("gbk", errors="ignore")

        for line in output.strip().splitlines():
            parts = line.split(",")
            if len(parts) >= 2:
                pid_str = parts[1].replace('"', "").strip()
                if pid_str.isdigit():
                    pids.add(int(pid_str))
    except Exception:
        pass
    return pids


def hide_window_by_process_name(exe_name=None, timeout=20):
    """查找并隐藏指定进程名的 Webview/GUI 窗口，最长重试 timeout 秒"""
    exe_name = exe_name or MUSIC_EXE_NAME
    if win32gui is None or win32con is None:
        print("⚠️ 未安装 pywin32，跳过隐藏 MusicDL 窗口。")
        return False

    start_time = time.time()
    print(f"🔍 正在检索并寻找 {exe_name} 窗口，最长等待 {timeout} 秒...")

    while time.time() - start_time < timeout:
        target_pids = _get_target_pids(exe_name)
        if target_pids:
            found_hwnds = []

            def enum_windows_callback(hwnd, _):
                if win32gui.IsWindowVisible(hwnd):
                    pid_val = ctypes.c_ulong()
                    ctypes.windll.user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid_val))
                    if pid_val.value in target_pids:
                        found_hwnds.append(hwnd)

            win32gui.EnumWindows(enum_windows_callback, None)

            if found_hwnds:
                for hwnd in found_hwnds:
                    win32gui.ShowWindow(hwnd, win32con.SW_HIDE)
                    print(f"🙈 已成功找到并隐藏窗口 (HWND: {hwnd}, PID: {target_pids})")
                return True

        time.sleep(0.5)

    print(f"⚠️ 超过 {timeout} 秒未捕获到可见的 {exe_name} 窗口，跳过隐藏步骤。")
    return False


def start_musicdl_services():
    """正常/前台启动程序 -> 20s内查找并隐藏其Webview窗口 -> 单开线程运行 zMusicDL.main()"""
    global musicdl_thread
    stop_musicdl_services()

    if not MUSIC_EXE_PATH or not os.path.exists(MUSIC_EXE_PATH):
        raise FileNotFoundError(f"未找到路径: {MUSIC_EXE_PATH}")

    # 1. 普通拉起进程，不带 SW_HIDE，以便其渲染加载 Webview 窗口
    print(f"🚀 正在启动音乐客户端程序: {MUSIC_EXE_PATH}")
    subprocess.Popen(
        [MUSIC_EXE_PATH],
        cwd=os.path.dirname(MUSIC_EXE_PATH),
    )

    # 2. 单开独立后台线程轮询 20s 来查找并隐藏窗口
    threading.Thread(
        target=hide_window_by_process_name,
        args=(MUSIC_EXE_NAME, 20),
        daemon=True,
    ).start()

    # 3. 单开独立线程运行 zMusicDL.main()
    print("🧵 正在单开线程运行 zMusicDL.main()...")
    musicdl_thread = threading.Thread(target=zMusicDL.main, daemon=True)
    musicdl_thread.start()


def stop_musicdl_services():
    """强杀 MusicDL 进程，并关闭/重置 musicdl 线程引用"""
    global musicdl_thread

    try:
        if sys.platform.startswith("win"):
            startupinfo = subprocess.STARTUPINFO()
            startupinfo.dwFlags |= subprocess.STARTF_USESHOWWINDOW
            startupinfo.wShowWindow = 0
            creationflags = subprocess.CREATE_NO_WINDOW

            print(f"🧹 正在清杀 {MUSIC_EXE_NAME} 进程...")
            subprocess.run(
                ["taskkill", "/F", "/IM", MUSIC_EXE_NAME],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                startupinfo=startupinfo,
                creationflags=creationflags,
            )
    except Exception as e:
        print(f"⚠️ 清理 music-dl 进程发生异常: {e}")

    if musicdl_thread and musicdl_thread.is_alive():
        print("⏸️ 正在关闭/重置 musicdl 线程引用...")
        musicdl_thread = None


@musicdl_bp.route("/start", methods=["GET", "POST"])
def handle_music_start():
    """接收 /music/start 请求：启动程序、20s内寻找并隐藏窗口，运行 zMusicDL.main()"""
    try:
        start_musicdl_services()
        payload = {
            "status": "ok",
            "message": "MusicDL 已启动，正在轮询隐藏 Webview 窗口并拉起主逻辑",
        }
        PerseusNotifyMsg(str(payload), "")
        return _format_response(payload, 200)
    except Exception as e:
        print(f"❌ MusicDL 启动失败: {e}")
        payload = {
            "status": "error",
            "message": f"MusicDL 启动失败: {str(e)}",
        }
        PerseusErrorMsg(str(payload), "")
        return _format_response(payload, 500)


@musicdl_bp.route("/stop", methods=["GET", "POST"])
def handle_music_stop():
    """接收 /music/stop 请求：清理进程并关闭 musicdl 线程"""
    try:
        stop_musicdl_services()
        payload = {
            "status": "ok",
            "message": f"MusicDL 进程及 {MUSIC_PORT} 端口服务已清理，MusicDL 线程已停止",
        }
        PerseusNotifyMsg(str(payload), "")
        return _format_response(payload, 200)
    except Exception as e:
        print(f"❌ MusicDL 终止失败: {e}")
        payload = {
            "status": "error",
            "message": f"MusicDL 终止失败: {str(e)}",
        }
        PerseusErrorMsg("", str(payload))
        return _format_response(payload, 500)


@musicdl_bp.route("/dl/status", methods=["GET"])
def handle_music_dl_status():
    """查询 MusicDL 运行状态"""
    pids = _get_target_pids()
    thread_alive = bool(musicdl_thread and musicdl_thread.is_alive())
    return _format_response(
        {
            "status": "ok",
            "running": bool(pids),
            "pids": sorted(pids),
            "thread_alive": thread_alive,
            "port": MUSIC_PORT,
            "exe_path": MUSIC_EXE_PATH or "",
            "exe_exists": bool(MUSIC_EXE_PATH and os.path.exists(MUSIC_EXE_PATH)),
        },
        200,
    )
