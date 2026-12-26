import os
import datetime
import threading
import json
from flask import Blueprint, request
from xCommon import (
    logger,
    debug_log,
    is_debug_mode,
    set_debug_mode,
    push_markdown_msg,
    collect_flask_request_dict,
)
from xMainHandler import run_alas_mumu_check, handlerun, Handlepush, get_last_check_analysis
import xAlas as zAlas
import xMumu as zMumu
import integrations.xPGRJZ as zPGRJZ
from notify.xBarkCustom import PerseusErrorMsg, PerseusNotifyMsg
import system.zQbotApi as zQbotApi
from core.xPath import PROJECT_ROOT

try:
    import zScheApi as scheapi
except ImportError:
    try:
        import scheapi
    except ImportError:
        scheapi = None

debugmode = is_debug_mode()

main_loop_bp = Blueprint("main_loop_bp", __name__)

# 定时器相关全局状态控制
timer_thread = None
timer_event = threading.Event()
timer_counter = 15
timer_lock = threading.Lock()

# 全局状态引用
HANDLEPUSH = True
FORCESTOP = False

BASE_DIR = PROJECT_ROOT
STATS_FILE = os.path.join(BASE_DIR, "servercache", "stats.json")
SCHEDULE_CACHE_FILE = os.path.join(BASE_DIR, "servercache", "schedule_status.json")
stats_lock = threading.Lock()
schedule_cache_lock = threading.Lock()

def load_schedule_status():
    """从 servercache 读取 SCHEDULEON 状态，若无缓存文件则默认返回 True"""
    os.makedirs(os.path.dirname(SCHEDULE_CACHE_FILE), exist_ok=True)
    if os.path.exists(SCHEDULE_CACHE_FILE):
        try:
            with open(SCHEDULE_CACHE_FILE, "r", encoding="utf-8") as f:
                data = json.load(f)
                if isinstance(data, dict) and "scheduleon" in data:
                    return bool(data["scheduleon"])
        except Exception as e:
            logger.warning(f"⚠️ 读取定时调度状态缓存失败: {e}")
    return True

def save_schedule_status(status):
    """将 SCHEDULEON 状态保存到 servercache"""
    os.makedirs(os.path.dirname(SCHEDULE_CACHE_FILE), exist_ok=True)
    try:
        with schedule_cache_lock:
            with open(SCHEDULE_CACHE_FILE, "w", encoding="utf-8") as f:
                json.dump({"scheduleon": bool(status)}, f, ensure_ascii=False, indent=2)
    except Exception as e:
        logger.warning(f"⚠️ 保存定时调度状态失败: {e}")

# 关于计划任务
SCHEDULESTOP = False
SCHEDULEON = load_schedule_status()
MYSCHEDULE = ["09:00-12:00", "16:00-18:30"]

def load_stats():
    os.makedirs(os.path.dirname(STATS_FILE), exist_ok=True)
    if os.path.exists(STATS_FILE):
        try:
            with open(STATS_FILE, "r", encoding="utf-8") as f:
                data = json.load(f)
                if isinstance(data, dict):
                    return {
                        "auto_check_count": int(data.get("auto_check_count", 0)),
                        "push_handle_count": int(data.get("push_handle_count", 0)),
                        "total_runtime_seconds": float(data.get("total_runtime_seconds", 0.0))
                    }
        except Exception:
            pass
    return {
        "auto_check_count": 0,
        "push_handle_count": 0,
        "total_runtime_seconds": 0.0
    }

def save_stats(stats):
    os.makedirs(os.path.dirname(STATS_FILE), exist_ok=True)
    try:
        with open(STATS_FILE, "w", encoding="utf-8") as f:
            json.dump(stats, f, ensure_ascii=False, indent=2)
    except Exception as e:
        logger.warning(f"⚠️ 保存统计数据失败: {e}")

def increment_stat(key, amount=1):
    with stats_lock:
        stats = load_stats()
        if key in stats:
            stats[key] += amount
            save_stats(stats)

def set_global_states(hp, fs, qbs):
    global HANDLEPUSH, FORCESTOP
    HANDLEPUSH = hp
    FORCESTOP = fs
    zQbotApi.QBOTSTOP = qbs

def stop_timer(timeout=10):
    """停止后台定时检查线程，并等待线程退出"""
    global timer_thread, timer_event

    with timer_lock:
        event = timer_event
        thread = timer_thread

        if event:
            event.set()

    if thread and thread.is_alive():
        if thread is not threading.current_thread():
            thread.join(timeout=timeout)

    if thread and thread.is_alive():
        logger.warning("⚠️ 定时器线程仍在运行，可能正在执行任务")
        return False

    with timer_lock:
        if timer_thread is thread:
            timer_thread = None

    logger.info("定时器线程已停止")
    return True

def start_alas_mumu_check_timer():
    """启动/重启后台定时任务线程"""
    global timer_thread, timer_event,HANDLEPUSH,FORCESTOP

    if FORCESTOP :
        return False

    # 先停止旧线程
    if not stop_timer(timeout=10):
        logger.error("旧定时器尚未退出，取消本次启动")
        return False

    with timer_lock:
        stop_event = threading.Event()
        timer_event = stop_event

        def timer_loop(stop_event):
            global timer_counter,HANDLEPUSH,FORCESTOP

            while not stop_event.is_set():

                # 等待120秒，支持随时响应停止信号
                if stop_event.wait(120):
                    break

                if not HANDLEPUSH:
                    logger.warning("HANDLEPUSH已关闭但仍在执行循环")
                    continue
                try:
                    debug_log(f"⏰ 触发定时任务: counter={timer_counter}, HANDLEPUSH={HANDLEPUSH}, FORCESTOP={FORCESTOP}")
                    if timer_counter < 0:
                        timer_counter = 0
                    elif timer_counter < 15:
                        zMumu.once_hidemumu()
                        zAlas.once_hidealas()
                        timer_counter += 1
                        debug_log(f"已完成常规隐藏任务 ({timer_counter}/15)")
                    else:
                        response = run_alas_mumu_check(stop_event=stop_event)
                        if response:
                            logger.success("自动化检查成功，返回为 {}", response)
                        else:
                            HANDLEPUSH = False
                            logger.error("自动化检查报错, HANDLEPUSH已设置为 {}", HANDLEPUSH)
                        timer_counter = 0
                        logger.success("已完成完整检查任务")

                        increment_stat("auto_check_count")

                        current_dir = PROJECT_ROOT
                        log_path = str(os.path.join(current_dir, 'last_checkin.txt'))
                        today_str = datetime.date.today().isoformat()

                        if not os.path.exists(log_path):
                            with open(log_path, 'w', encoding='utf-8') as f:
                                pass
                            last_date = ''
                        else:
                            with open(log_path, 'r', encoding='utf-8') as f:
                                last_date = f.read().strip()

                        if last_date != today_str:
                            try:
                                if not zQbotApi.QBOTSTOP:
                                    logger.info("执行Qbot重启")
                                    zQbotApi.start_qbot_process()
                                logger.info("正在处理自动化签到")
                                zPGRJZ.run(headless=True)
                            except Exception as e:
                                logger.warning("自动签到异常: {}", e)
                            with open(log_path, 'w', encoding='utf-8') as f:
                                f.write(today_str)
                except Exception as e:
                    logger.exception("⚠️ 定时运行 alas_mumu_check 出现异常: {}", e)
                    push_markdown_msg(
                        "定时运行 alas_mumu_check 出现异常",
                        f"后台定时检查线程捕获异常: `{e}`",
                        level="error",
                        details={"timer_counter": timer_counter, "HANDLEPUSH": HANDLEPUSH},
                        exc=e,
                    )
                    
        timer_thread = threading.Thread(
            target=timer_loop,
            args=(stop_event,),
            name="AlasMumuCheckTimer",
            daemon=True
        )

        timer_thread.start()

    logger.success("后台定时器已启动")
    return True

def enter_standby():
    """进入待机状态：停止 loop 并清理进程"""
    global HANDLEPUSH
    HANDLEPUSH = False
    stop_timer()

    try:
        zAlas.cleanup()
    except Exception as e:
        logger.error("zAlas.cleanup() 失败: {}", e)
    try:
        zMumu.mumu_kill()
    except Exception as e:
        logger.error("zMumu.mumu_kill() 失败: {}", e)
    try:
        zAlas.once_hidealas()
        zMumu.once_hidemumu()
    except Exception as e:
        logger.error("兜底窗口隐藏失败: {}", e)

def schedule_check(time_ranges=MYSCHEDULE):
    if scheapi and hasattr(scheapi, "schedule_check"):
        return scheapi.schedule_check(time_ranges)
    logger.warning("zScheApi 未加载，跳过 schedule_check")
    return False

def format_response(data, status_code=200):
    return data, status_code

@main_loop_bp.route("/stop", methods=["GET", "POST"])
@main_loop_bp.route("/main/stop", methods=["GET", "POST"])
def handle_stop():
    enter_standby()
    return format_response({"status": "ok", "message": "服务已进入待机状态"}, 200)

@main_loop_bp.route("/forcestop", methods=["GET", "POST"])
@main_loop_bp.route("/main/forcestop", methods=["GET", "POST"])
def force_stop():
    global FORCESTOP
    enter_standby()
    FORCESTOP = True
    return format_response({"status": "ok", "message": "服务已进入待机状态"}, 200)

@main_loop_bp.route("/debug", methods=["GET", "POST"])
@main_loop_bp.route("/main/debug", methods=["GET", "POST"])
def handle_debug_toggle():
    """查询或切换 auto-azur debug 模式"""
    global debugmode
    req_data = collect_flask_request_dict(request)
    if "enable" in req_data or "debug" in req_data:
        raw_val = req_data.get("enable", req_data.get("debug"))
        if isinstance(raw_val, bool):
            target = raw_val
        else:
            target = str(raw_val).strip().lower() in ("1", "true", "yes", "on")
    elif request.method == "POST":
        target = not is_debug_mode()
    else:
        return format_response({"status": "ok", "debug": is_debug_mode()}, 200)

    debugmode = set_debug_mode(target)
    return format_response({"status": "ok", "debug": debugmode}, 200)

def _async_start_flow(action_name: str):
    """在后台线程中异步执行启动检查，避免阻塞 HTTP 请求，并支持 stop_event 中止。"""
    start_alas_mumu_check_timer()
    stop_event = timer_event

    def _worker():
        global HANDLEPUSH
        try:
            logger.info(f"🚀 [{action_name}] 后台异步启动检查开始...")
            ok = run_alas_mumu_check(stop_event=stop_event)
            if not ok and not (stop_event and stop_event.is_set()):
                HANDLEPUSH = False
                analysis = get_last_check_analysis()
                logger.error(f"❌ [{action_name}] 后台启动检查失败: {analysis.get('summary', '')}")
        except Exception as e:
            logger.exception(f"❌ [{action_name}] 后台启动异常: {e}")
            push_markdown_msg(f"{action_name} 异常", f"后台启动流程发生异常: `{e}`", level="error", exc=e)

    threading.Thread(target=_worker, name=f"AsyncStart-{action_name}", daemon=True).start()


@main_loop_bp.route("/forcestart", methods=["GET", "POST"])
@main_loop_bp.route("/main/forcestart", methods=["GET", "POST"])
def force_start():
    global FORCESTOP, HANDLEPUSH
    enter_standby()
    FORCESTOP = False
    HANDLEPUSH = True
    _async_start_flow("forcestart")
    return format_response({"status": "ok", "message": "服务正在后台异步恢复，定时器已启动"}, 200)

@main_loop_bp.route("/start", methods=["GET", "POST"])
@main_loop_bp.route("/main/start", methods=["GET", "POST"])
def handle_start():
    global HANDLEPUSH, FORCESTOP
    if FORCESTOP:
        return format_response({"status": "error", "message": "服务已被强制禁用"}, 200)
    HANDLEPUSH = True
    _async_start_flow("start")
    return format_response({"status": "ok", "message": "服务正在后台异步启动并恢复处理"}, 200)

# 推送接收接口
@main_loop_bp.route("/push", methods=["GET", "POST"])
def receive_push():
    msg_dict = collect_flask_request_dict(request)

    logger.info("【新OnePush推送】标题: {}", msg_dict.get("title", ""))
    debug_log("推送完整字典:\n{}", json.dumps(msg_dict, ensure_ascii=False, indent=4))

    increment_stat("push_handle_count")
    debug_log("⏱️ [统计模块] push 处理次数 +1")

    if HANDLEPUSH:
        push_res = Handlepush(msg_dict)
        if not push_res:
            logger.error("❌ Handlepush 处理失败，进入待机状态...")
            enter_standby()

            push_markdown_msg(
                "Handlepush 处理失败",
                "Push 消息处理异常，服务已自动进入待机状态并清理进程！",
                level="error",
                details={"标题": msg_dict.get("title", ""), "内容": str(msg_dict.get("body", ""))[:200]},
            )

            fail_resp = {
                "status": "error",
                "code": 500,
                "message": "推送处理失败，服务已转入待机状态",
                "data": msg_dict
            }
            return format_response(fail_resp, 500)
        ok_resp = {
            "status": "ok",
            "code": 200,
            "message": "Handlepush 处理成功",
            "data": msg_dict
        }
        return format_response(ok_resp, 200)

    title = msg_dict.get("title", "")
    body = msg_dict.get("body", "")
    PerseusNotifyMsg(title, body)

    default_resp = {
        "status": "ok",
        "code": 200,
        "message": "消息已转发（处于待机状态，未开启 Handlepush）",
        "data": msg_dict
    }
    return format_response(default_resp, 200)

@main_loop_bp.route("/run", methods=["GET", "POST"])
def handle_run():
    req_data = collect_flask_request_dict(request)

    logger.info("【/run 收到消息】task={}", req_data.get("task", ""))
    debug_log("【/run 完整内容】:\n{}", json.dumps(req_data, ensure_ascii=False, indent=4))

    run_result = handlerun(req_data)
    PerseusNotifyMsg(str(run_result), "")
    return format_response(run_result, 200)

@main_loop_bp.route("/sch/start", methods=["GET", "POST"])
@main_loop_bp.route("/main/sch/start", methods=["GET", "POST"])
def handle_schedule_start():
    global SCHEDULEON

    SCHEDULEON = True
    save_schedule_status(SCHEDULEON)
    schedule_check(MYSCHEDULE)

    return format_response({
        "status": "ok",
        "message": "定时调度已启用"
    }, 200)


@main_loop_bp.route("/sch/stop", methods=["GET", "POST"])
@main_loop_bp.route("/main/sch/stop", methods=["GET", "POST"])
def handle_schedule_stop():
    global SCHEDULEON

    SCHEDULEON = False
    save_schedule_status(SCHEDULEON)
    schedule_check(MYSCHEDULE)

    return format_response({
        "status": "ok",
        "message": "定时调度已停止"
    }, 200)