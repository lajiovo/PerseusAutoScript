import sys
import os
import ctypes
import time
import subprocess
import urllib.request
import urllib.error
import win32gui
import win32process
import win32con
import psutil
import pyautogui
from xAlasOCR import check_and_click_updater
from xCommon import logger, debug_log, is_debug_mode, push_markdown_msg
from core.xConfig import get_config
# 路径与进程配置
ALAS_PATH = get_config("alas.alas_path")
TARGET_PROCESS = get_config("alas.target_process")
TARGET_TITLE = get_config("alas.target_title")


# ---------------------------------------------------------------------------
# 0. 管理员权限检查与自动提权
# ---------------------------------------------------------------------------
def is_admin():
    """检查当前进程是否具备管理员权限"""
    try:
        return ctypes.windll.shell32.IsUserAnAdmin() != 0
    except Exception:
        return False


def elevate_privileges():
    """如果不是管理员，自动唤起 UAC 申请管理员权限运行本脚本"""
    if not is_admin():
        logger.warning("🔑 检测到当前未开启管理员权限，正在请求提权...")
        try:
            ctypes.windll.shell32.ShellExecuteW(
                None, "runas", sys.executable, " ".join(f'"{a}"' for a in sys.argv), None, 1
            )
        except Exception as e:
            logger.error(f"❌ 请求管理员权限失败: {e}")
        sys.exit(0)


def _check_admin_or_fail(action_name: str):
    if not is_admin():
        err_msg = f"当前进程缺少管理员权限，已停止执行 {action_name}。"
        logger.error(f"❌ {err_msg}")
        push_markdown_msg(
            "Alas 权限不足",
            err_msg,
            level="error",
            code="0010",
            details={"操作": action_name, "建议": "请以管理员身份运行主程序"},
        )
        return [False, "0010", err_msg]
    return None


def is_process_running():
    """检查 TARGET_PROCESS 是否正在运行"""
    for proc in psutil.process_iter(['name']):
        try:
            if proc.info['name'] and proc.info['name'].lower() == TARGET_PROCESS.lower():
                return True
        except (psutil.NoSuchProcess, psutil.AccessDenied):
            pass
    return False


def is_site_accessible(url="http://127.0.0.1:22267"):
    """轻量级检查目标网页是否可访问"""
    try:
        with urllib.request.urlopen(url, timeout=2) as response:
            ok = response.status in (200, 301, 302, 401, 403)
            debug_log(f"站点可访问性检查 {url} -> status={response.status}, ok={ok}")
            return ok
    except Exception as e:
        debug_log(f"站点可访问性检查 {url} 失败: {e}")
        return False

def click_minimize_by_box(window_title=TARGET_TITLE):
  matching_hwnds = []

  # 枚举所有窗口，找到所有标题匹配的句柄
  def enum_windows_callback(hwnd, extra):
    if win32gui.IsWindow(hwnd):
      title = win32gui.GetWindowText(hwnd)
      if title == window_title:
        matching_hwnds.append(hwnd)
    return True

  win32gui.EnumWindows(enum_windows_callback, None)

  if not matching_hwnds:
    print(f"未找到任何标题为 [{window_title}] 的窗口。")
    return False

  print(f"共找到 {len(matching_hwnds)} 个匹配的窗口，开始依次处理...")
  success_count = 0

  for hwnd in matching_hwnds:
    # 1. 检查窗口是否被完全隐藏（如果 IsWindowVisible 返回 0，说明被隐藏了，跳过）
    if not win32gui.IsWindowVisible(hwnd):
      print(f"窗口句柄 {hwnd} 当前处于隐藏状态，跳过操作。")
      continue

    # 2. 检查窗口是否最小化，如果是则恢复显示
    if win32gui.IsIconic(hwnd):
      print(f"检测到窗口句柄 {hwnd} 已最小化，正在恢复显示...")
      win32gui.ShowWindow(hwnd, win32con.SW_RESTORE)

    try:
      win32gui.SetForegroundWindow(hwnd)
      time.sleep(0.05)  # 稍微等待窗口响应前台焦点
    except Exception as e:
      print(f"设置窗口 {hwnd} 前台焦点失败: {e}")
      continue

    # 3. 获取窗口实时坐标并计算位置
    left, top, right, bottom = win32gui.GetWindowRect(hwnd)
    region_width = 250
    region_height = 60
    region_left = right - region_width
    region_top = top
    target_x = region_left + 45
    target_y = region_top + 22

    print(f"窗口 [{hwnd}] 右上角区域: 左上({region_left}, {region_top})")
    print(f"计算得到的最小化按钮点击坐标: X={target_x}, Y={target_y}")

    # 4. 移动鼠标并执行物理点击
    pyautogui.click(target_x, target_y)
    print(f"已点击窗口 [{hwnd}] 的指定位置。")
    success_count += 1
    time.sleep(0.1)  # 多个窗口连续点击时稍微留出一点间隔

  return success_count > 0


def get_azurpilot_hwnds():
    """获取所有符合条件的 AzurPilot 可见窗口句柄列表"""
    hwnds = []
    def enum_windows_callback(hwnd, extra):
        if win32gui.IsWindow(hwnd) and win32gui.IsWindowVisible(hwnd):
            title = win32gui.GetWindowText(hwnd)
            if TARGET_TITLE.lower() in title.lower():
                _, pid = win32process.GetWindowThreadProcessId(hwnd)
                try:
                    proc = psutil.Process(pid)
                    if proc.name().lower() == TARGET_PROCESS.lower():
                        root_hwnd = win32gui.GetAncestor(hwnd, win32con.GA_ROOT) or hwnd
                        if root_hwnd not in hwnds:
                            hwnds.append(root_hwnd)
                except (psutil.NoSuchProcess, psutil.AccessDenied):
                    pass
        return True
    win32gui.EnumWindows(enum_windows_callback, None)
    return hwnds


def force_hide_window(hwnd):
    """【系统级直接隐藏】底层 Win32 API 强制隐藏"""
    if not hwnd or not win32gui.IsWindow(hwnd):
        return False

    try:
        debug_log(f"🛡️ 正在使用系统底层 API 直接隐藏窗口 (HWND: {hwnd})...")
        win32gui.PostMessage(hwnd, win32con.WM_SYSCOMMAND, win32con.SC_MINIMIZE, 0)
        ctypes.windll.user32.ShowWindowAsync(hwnd, 0)
        win32gui.ShowWindow(hwnd, win32con.SW_HIDE)
        win32gui.SetWindowPos(
            hwnd, 0, -10000, -10000, 0, 0,
            win32con.SWP_NOSIZE | win32con.SWP_NOZORDER | win32con.SWP_HIDEWINDOW
        )
        debug_log(f"✅ 系统底层强制隐藏成功 (HWND: {hwnd})")
        return True
    except Exception as e:
        err_msg = f"系统隐藏窗口失败 (HWND: {hwnd}): {e}"
        logger.error(f"❌ {err_msg}")
        raise RuntimeError(err_msg)

def once_hidealas():
    try:
        visible_hwnds = get_azurpilot_hwnds()
        debug_log(f"once_hidealas 检测到可见窗口: {visible_hwnds}")
        for hwnd in visible_hwnds:
            force_hide_window(hwnd)
            logger.success(f"🎉 成功隐藏窗口 (HWND: {hwnd})")
        return True
    except Exception as e:
        err_msg = f"窗口检测/隐藏阶段发生错误: {e}"
        logger.error(f"❌ {err_msg}")
        return False


# ---------------------------------------------------------------------------
# 1. Cleanup 清理逻辑 (包含黑白名单检查与端口清理)
# ---------------------------------------------------------------------------
def cleanup():
    """
    全清逻辑：清理 alas 及 azurpilot 相关的 python 脚本、GUI 界面以及 22267、22268 端口占用
    返回: [bool, str, str] -> [是否成功, 信息代码, 描述详情]
    """
    admin_err = _check_admin_or_fail("cleanup")
    if admin_err:
        return admin_err

    logger.info("🧹 [Cleanup] 开始执行 Alas 后台全清...")
    EXCLUDE_KEYWORDS = {'auto', 'aiot', 'ide'}
    TARGET_KEYWORDS = {'alas', 'azurpilot'}
    killed_count = 0

    try:
        # 1. 清理进程
        for proc in psutil.process_iter(['pid', 'name', 'cmdline']):
            try:
                name_lower = (proc.info['name'] or '').lower()
                cmdline = proc.info['cmdline'] or []
                cmdline_str = " ".join(cmdline).lower()
                full_text = f"{name_lower} {cmdline_str}"

                if any(ex in full_text for ex in EXCLUDE_KEYWORDS):
                    continue

                is_target_py = name_lower.startswith('python') and any(
                    any(kw in arg.lower() for kw in TARGET_KEYWORDS) for arg in cmdline
                )
                is_target_gui = any(kw in full_text for kw in TARGET_KEYWORDS)

                if is_target_py or is_target_gui:
                    logger.info(f"发现目标进程 [{proc.info['name']}] [PID: {proc.pid}]")
                    debug_log(f"准备终止进程 PID={proc.pid}, cmdline={cmdline_str}")
                    proc.kill()
                    killed_count += 1
                    logger.info(f"-> 已成功强行终止 PID: {proc.pid}")
            except (psutil.NoSuchProcess, psutil.AccessDenied):
                pass

        # 2. 清理占用端口
        TARGET_PORTS = {22267, 22268}
        try:
            for conn in psutil.net_connections(kind='inet'):
                if conn.laddr and conn.laddr.port in TARGET_PORTS:
                    port_pid = conn.pid
                    current_port = conn.laddr.port
                    if port_pid:
                        try:
                            p = psutil.Process(port_pid)
                            p_name = p.name().lower()
                            p_cmdline = " ".join(p.cmdline() or []).lower()
                            p_full = f"{p_name} {p_cmdline}"

                            if any(ex in p_full for ex in EXCLUDE_KEYWORDS):
                                continue

                            logger.info(f"发现端口 {current_port} 被进程 '{p.name()}' [PID: {port_pid}] 占用，正在终止...")
                            p.kill()
                            killed_count += 1
                            logger.info(f"-> 已成功释放端口 {current_port} (终止 PID: {port_pid})")
                        except (psutil.NoSuchProcess, psutil.AccessDenied):
                            pass
        except psutil.AccessDenied:
            logger.warning("获取网络连接列表失败，请确保使用管理员权限运行此脚本。")

        detail = f"Alas 后台全清完毕，共清理 {killed_count} 个相关进程/端口占用。"
        logger.success(f"✅ {detail}")
        return [True, "0001", detail]

    except Exception as e:
        err_msg = f"全清过程出现异常: {e}"
        logger.exception(f"❌ {err_msg}")
        push_markdown_msg(
            "Alas Cleanup Error",
            "执行 Alas 后台清理时发生未预期异常。",
            level="error",
            code="0002",
            details={"已清理数量": killed_count},
            exc=e,
        )
        return [False, "0002", err_msg]


# ---------------------------------------------------------------------------
# 2. Hide 监控并强制隐藏窗口
# ---------------------------------------------------------------------------
def hide(target_count=3, stop_event=None):
    """
    智能隐藏 AzurPilot 窗口主逻辑
    :param target_count: 期望隐藏的目标窗口数量（1 或 2）
    :param stop_event: 可选 threading.Event，用于随时中断等待
    返回: [bool, str, str] -> [是否成功, 信息代码, 描述详情]
    """
    admin_err = _check_admin_or_fail("hide")
    if admin_err:
        return admin_err

    start_time = time.time()
    total_timeout = 300.0  # 默认 5 分钟超时时间

    hidden_hwnds = set()
    reduced_by_count = False
    reduced_by_site_accessible = False

    logger.info(f"⏳ [Hide] 开始监测并强制隐藏 AzurPilot 窗口（目标隐藏至少 {target_count} 个窗口，总超时 5 分钟）...")

    try:
        while True:
            if stop_event and stop_event.is_set():
                msg = "收到停止信号，已中止 Alas 窗口隐藏等待"
                logger.warning(f"⚠️ {msg}")
                return [False, "0098", msg]

            current_time = time.time()
            elapsed_time = current_time - start_time
            remaining_time = total_timeout - elapsed_time

            # 1. 超时检测：倒计时结束时，判定是否达到了指定的窗口数量 target_count
            if remaining_time <= 0:
                is_success = len(hidden_hwnds) >= target_count
                detail = f"监测结束，设定目标为 {target_count} 个窗口，实际隐藏 {len(hidden_hwnds)} 个窗口"
                if is_success:
                    logger.success(f"✅ {detail}")
                else:
                    logger.warning(f"⏰ {detail}")
                code = "0005" if is_success else "0004"
                if is_site_accessible():
                    return [True, code, detail]
                return [is_success, code, detail]

            # 2. 检测并处理出现的窗口
            try:
                visible_hwnds = get_azurpilot_hwnds()
                debug_log(f"[Hide] elapsed={elapsed_time:.1f}s, visible_hwnds={visible_hwnds}, hidden={len(hidden_hwnds)}/{target_count}")
                for hwnd in visible_hwnds:
                    if hwnd not in hidden_hwnds:
                        if force_hide_window(hwnd):
                            hidden_hwnds.add(hwnd)
                            logger.success(f"🎉 成功隐藏第 {len(hidden_hwnds)} 个窗口 (HWND: {hwnd})")
            except Exception as e:
                err_msg = f"窗口检测/隐藏阶段发生错误: {e}"
                logger.exception(f"❌ {err_msg}")
                return [False, "0003", err_msg]

            # 3. 条件一：隐藏数量达到 target_count -> 剩余时间上限调整为 <= 10s（仅执行一次）
            if len(hidden_hwnds) >= target_count and not reduced_by_count:
                reduced_by_count = True
                new_remaining = min(remaining_time, 10.0)
                total_timeout = elapsed_time + new_remaining
                logger.info(f"⚡ 已成功隐藏达到目标的 {target_count} 个窗口！剩余超时时间收窄为 {new_remaining:.1f} 秒。")

            # 4. 条件二：is_site_accessible 返回 True -> 剩余时间上限调整为 <= 30s（仅执行一次）
            if not reduced_by_site_accessible:
                try:
                    if is_site_accessible():
                        reduced_by_site_accessible = True
                        current_remaining = total_timeout - (time.time() - start_time)
                        new_remaining = min(current_remaining, 30.0)
                        total_timeout = (time.time() - start_time) + new_remaining
                        logger.info(f"🌐 站点可访问检测通过 (True)！剩余超时时间收窄为 {new_remaining:.1f} 秒。")
                except Exception as e:
                    logger.warning(f"⚠️ 站点可访问性检查捕获到异常: {e}")

            if stop_event:
                if stop_event.wait(1):
                    msg = "收到停止信号，已中止 Alas 窗口隐藏等待"
                    logger.warning(f"⚠️ {msg}")
                    return [False, "0098", msg]
            else:
                time.sleep(1)

    except Exception as e:
        detail = f"隐藏过程中出现未捕获的异常: {e}"
        logger.exception(f"❌ {detail}")
        return [False, "0006", detail]


# ---------------------------------------------------------------------------
# 3. Start 启动程序并自动调用 hide()
# ---------------------------------------------------------------------------
def start(alas_path=ALAS_PATH, show_window=True, extra: bool = False, target_count: int = 3, debugmode: bool = None, stop_event=None):
    """
    主控启动逻辑：先检测是否已运行，已运行传入 hide(1)，未运行拉起后传入 hide(target_count)
    返回: [bool, str, str] -> [是否成功, 信息代码, 描述详情]
    """
    admin_err = _check_admin_or_fail("start")
    if admin_err:
        return admin_err

    if stop_event and stop_event.is_set():
        return [False, "0098", "收到停止信号，已中止 Alas 启动"]

    effective_debug = is_debug_mode(debugmode)

    logger.info(f"🚀 [Start] zAlas.start(extra={extra}, debug={effective_debug}) 检测进程 '{TARGET_PROCESS}'...")
    is_running = is_process_running()

    if is_running:
        logger.info(f"ℹ️ 检测到 {TARGET_PROCESS} 已经在后台运行，跳过启动，调用 hide(1)...")
        target_hide_count = 1
    else:
        target_hide_count = target_count
        if not alas_path or not os.path.exists(alas_path):
            err_msg = f"未找到 Alas 可执行文件，路径不存在: {alas_path}"
            logger.error(f"❌ {err_msg}")
            push_markdown_msg(
                "Alas Launch Failed",
                "无法启动 Alas：可执行文件路径不存在。",
                level="error",
                code="0007",
                details={"路径": alas_path, "目标进程": TARGET_PROCESS},
            )
            return [False, "0007", err_msg]

        alas_dir = os.path.dirname(os.path.abspath(alas_path))
        CREATE_NEW_CONSOLE = 0x00000010
        DETACHED_PROCESS = 0x00000008
        creationflags = CREATE_NEW_CONSOLE if show_window else DETACHED_PROCESS

        try:
            logger.info(f"▶️ 未检测到运行进程，正在剥离启动 Alas: {alas_path}")
            debug_log(f"Popen cwd={alas_dir}, creationflags={creationflags}", debug=effective_debug)
            subprocess.Popen(
                [alas_path],
                cwd=alas_dir,
                creationflags=creationflags,
                close_fds=True,
            )
            logger.success(f"✅ Alas 已成功发送剥离启动命令，准备调用 hide({target_hide_count})...")
        except Exception as e:
            err_msg = f"启动 Alas 过程出现异常: {e}"
            logger.exception(f"❌ {err_msg}")
            push_markdown_msg(
                "Alas Launch Exception",
                "调用进程启动 Alas 时发生异常。",
                level="error",
                code="0008",
                details={"路径": alas_path},
                exc=e,
            )
            return [False, "0008", err_msg]

    if extra:
        logger.info("🔍 正在检查启动器更新 (OCR)...")
        try:
            success_count = 0
            try_count = 0

            while try_count < 4:
                if stop_event and stop_event.is_set():
                    return [False, "0098", "收到停止信号，已中止 Alas 更新检查"]
                if try_count > 0:
                    if stop_event:
                        if stop_event.wait(1):
                            return [False, "0098", "收到停止信号，已中止 Alas 更新检查"]
                    else:
                        time.sleep(1)
                    logger.info(f"再尝试一次, 当前第 {try_count} 次")

                response = check_and_click_updater(debugmode=effective_debug)
                debug_log(f"check_and_click_updater -> {response}", debug=effective_debug)

                if response is True:
                    success_count += 1
                    logger.success(f"check_and_click_updater 成功 ({success_count}/2)")
                    if success_count >= 2:
                        logger.info("连续两次检查成功，退出检查")
                        break
                else:
                    logger.warning(f"check_and_click_updater 返回: {response}")

                try_count += 1
            else:
                logger.info("已达到最大尝试次数，结束检查")

        except Exception as e:
            logger.exception(f"启动器更新检查异常: {e}")

        if not is_running:
            target_hide_count = 2
    else:
        debug_log("跳过启动更新检查 (extra=False)", debug=effective_debug)

    hide_result = hide(target_count=target_hide_count, stop_event=stop_event)

    if not hide_result[0] and hide_result[1] != "0098":
        push_markdown_msg(
            "Alas 窗口隐藏失败",
            hide_result[2],
            level="error",
            code=hide_result[1],
            details={"目标窗口数": target_hide_count, "extra": extra},
        )

    return hide_result


if __name__ == "__main__":
    print("1->start")
    print("2->hide")
    print("3->cleanup")
    print("4->start+ocr")
    print("5->start+ocr (debug)")
    a = input(">>")
    if a == "1" :
        result = start()
    elif a == "2" :
        result = hide()
    elif a == "3" :
        result = cleanup()
    elif a == "4":
        result = start(extra=True)
    elif a == "5":
        result = start(extra=True,debugmode=True)
    print(f"\n执行结果: {result}")
