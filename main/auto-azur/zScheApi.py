import os
import json
import datetime
import threading
from flask import Blueprint, request, jsonify
from xCommon import logger, debug_log, is_debug_mode, push_markdown_msg
from core.xPath import PROJECT_ROOT

sche_bp = Blueprint("sche_bp", __name__, url_prefix="/sche")

CACHE_DIR = os.path.join(PROJECT_ROOT, "servercache")
SCHE_CONFIG_FILE = os.path.join(CACHE_DIR, "sche_config.json")
sche_lock = threading.Lock()

DEFAULT_WEEKLY = {
    "monday": ["09:00-12:00", "16:00-18:30"],
    "tuesday": ["09:00-12:00", "16:00-18:30"],
    "wednesday": ["09:00-12:00", "16:00-18:30"],
    "thursday": ["09:00-12:00", "16:00-18:30"],
    "friday": ["09:00-12:00", "16:00-18:30"],
    "saturday": [],
    "sunday": []
}

def load_sche_config():
    """加载调度配置：包含 specific_periods, weekly, temp_pause_until, temp_run_until"""
    os.makedirs(CACHE_DIR, exist_ok=True)
    if os.path.exists(SCHE_CONFIG_FILE):
        try:
            with open(SCHE_CONFIG_FILE, "r", encoding="utf-8") as f:
                data = json.load(f)
                if isinstance(data, dict):
                    return {
                        "specific_periods": data.get("specific_periods", []),
                        "weekly": data.get("weekly", DEFAULT_WEEKLY),
                        "temp_pause_until": data.get("temp_pause_until"),
                        "temp_run_until": data.get("temp_run_until")
                    }
        except Exception as e:
            logger.warning(f"⚠️ 读取调度配置失败: {e}")
    return {
        "specific_periods": [],
        "weekly": DEFAULT_WEEKLY,
        "temp_pause_until": None,
        "temp_run_until": None
    }

def save_sche_config(config):
    """保存调度配置到 servercache"""
    os.makedirs(CACHE_DIR, exist_ok=True)
    try:
        with sche_lock:
            with open(SCHE_CONFIG_FILE, "w", encoding="utf-8") as f:
                json.dump(config, f, ensure_ascii=False, indent=2)
        return True
    except Exception as e:
        logger.error(f"❌ 保存调度配置失败: {e}")
        return False

@sche_bp.route("/query", methods=["GET"])
@sche_bp.route("/config", methods=["GET"])
def api_query_schedule():
    """查询当前调度配置与实时状态（包含 schedule_check 的返回值与开关）"""
    try:
        import zMainLoopApi
        # 主动调用一次 schedule_check 确保状态与逻辑实时同步
        schedule_match_result = schedule_check()

        config = load_sche_config()
        # 清理已过期的临时状态
        now = datetime.datetime.now()
        changed = False
        if config.get("temp_pause_until"):
            try:
                if now >= datetime.datetime.fromisoformat(config["temp_pause_until"]):
                    config["temp_pause_until"] = None
                    changed = True
            except Exception:
                config["temp_pause_until"] = None
                changed = True
        if config.get("temp_run_until"):
            try:
                if now >= datetime.datetime.fromisoformat(config["temp_run_until"]):
                    config["temp_run_until"] = None
                    changed = True
            except Exception:
                config["temp_run_until"] = None
                changed = True
        if changed:
            save_sche_config(config)

        runtime_status = {
            "SCHEDULESTOP": getattr(zMainLoopApi, "SCHEDULESTOP", False),
            "HANDLEPUSH": getattr(zMainLoopApi, "HANDLEPUSH", False),
            "SCHEDULEON": getattr(zMainLoopApi, "SCHEDULEON", True),
            "schedule_match": schedule_match_result
        }

        return jsonify({
            "status": "success",
            "data": config,
            "runtime_status": runtime_status
        }), 200
    except Exception as e:
        logger.exception("查询调度配置异常")
        return jsonify({"status": "error", "message": str(e)}), 500

@sche_bp.route("/pause", methods=["POST"])
def api_temp_pause():
    """
    临时暂停调度一段时间（保存到 servercache）
    请求 JSON 示例：
    {
        "minutes": 30,
        "hours": 1
    }
    """
    try:
        data = request.get_json(silent=True) or {}
        minutes = float(data.get("minutes", data.get("duration_minutes", 0)))
        hours = float(data.get("hours", data.get("duration_hours", 0)))
        total_minutes = minutes + hours * 60
        if total_minutes <= 0:
            total_minutes = 60 # 默认暂停 1 小时

        expires = datetime.datetime.now() + datetime.timedelta(minutes=total_minutes)
        config = load_sche_config()
        config["temp_pause_until"] = expires.isoformat()
        config["temp_run_until"] = None # 互斥清除
        save_sche_config(config)
        
        logger.success(f"已设置临时暂停至 {expires.strftime('%Y-%m-%d %H:%M:%S')}")
        return jsonify({
            "status": "success",
            "message": f"成功临时暂停 {total_minutes} 分钟",
            "expires_at": expires.isoformat(),
            "data": config
        }), 200
    except Exception as e:
        logger.exception("临时暂停异常")
        return jsonify({"status": "error", "message": str(e)}), 500

@sche_bp.route("/run", methods=["POST"])
def api_temp_run():
    """
    临时运行调度一段时间（保存到 servercache）
    请求 JSON 示例：
    {
        "minutes": 30,
        "hours": 1
    }
    """
    try:
        data = request.get_json(silent=True) or {}
        minutes = float(data.get("minutes", data.get("duration_minutes", 0)))
        hours = float(data.get("hours", data.get("duration_hours", 0)))
        total_minutes = minutes + hours * 60
        if total_minutes <= 0:
            total_minutes = 60 # 默认运行 1 小时

        expires = datetime.datetime.now() + datetime.timedelta(minutes=total_minutes)
        config = load_sche_config()
        config["temp_run_until"] = expires.isoformat()
        config["temp_pause_until"] = None # 互斥清除
        save_sche_config(config)
        
        logger.success(f"已设置临时运行至 {expires.strftime('%Y-%m-%d %H:%M:%S')}")
        return jsonify({
            "status": "success",
            "message": f"成功临时运行 {total_minutes} 分钟",
            "expires_at": expires.isoformat(),
            "data": config
        }), 200
    except Exception as e:
        logger.exception("临时运行异常")
        return jsonify({"status": "error", "message": str(e)}), 500

@sche_bp.route("/cancel", methods=["POST"])
@sche_bp.route("/temp/cancel", methods=["POST"])
def api_cancel_temp():
    """取消所有临时暂停或临时运行状态"""
    try:
        config = load_sche_config()
        config["temp_pause_until"] = None
        config["temp_run_until"] = None
        save_sche_config(config)
        logger.success("已取消所有临时暂停/运行状态")
        return jsonify({"status": "success", "message": "已恢复正常调度状态", "data": config}), 200
    except Exception as e:
        return jsonify({"status": "error", "message": str(e)}), 500

@sche_bp.route("/specific/add", methods=["POST"])
def api_add_specific():
    """添加具体时间段"""
    try:
        data = request.get_json(silent=True) or {}
        config = load_sche_config()
        
        period = {}
        if "start" in data and "end" in data:
            period["start"] = data["start"]
            period["end"] = data["end"]
        elif "date" in data and "time_range" in data:
            d = data["date"]
            t_range = data["time_range"]
            parts = t_range.split("-")
            if len(parts) == 2:
                period["start"] = f"{d} {parts[0].strip()}"
                period["end"] = f"{d} {parts[1].strip()}"
        else:
            return jsonify({"status": "error", "message": "缺少必要的时间参数 (start/end 或 date/time_range)"}), 400

        period["description"] = data.get("description", "")
        config["specific_periods"].append(period)
        save_sche_config(config)
        logger.success(f"成功添加具体时间段: {period}")
        return jsonify({"status": "success", "message": "添加成功", "data": config}), 200
    except Exception as e:
        logger.exception("添加具体时间段异常")
        return jsonify({"status": "error", "message": str(e)}), 500

@sche_bp.route("/weekly/set", methods=["POST"])
def api_set_weekly():
    """设置周循环每天安排（周一至周日）"""
    try:
        data = request.get_json(silent=True) or {}
        config = load_sche_config()
        weekly = config.get("weekly", DEFAULT_WEEKLY)
        
        days = ["monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"]
        for day in days:
            if day in data and isinstance(data[day], list):
                weekly[day] = data[day]
                
        config["weekly"] = weekly
        save_sche_config(config)
        logger.success("成功更新周循环安排")
        return jsonify({"status": "success", "message": "周循环安排更新成功", "data": config}), 200
    except Exception as e:
        logger.exception("更新周循环安排异常")
        return jsonify({"status": "error", "message": str(e)}), 500

@sche_bp.route("/specific/remove", methods=["POST"])
def api_remove_specific():
    """删除指定的具体时间段（按索引）"""
    try:
        data = request.get_json(silent=True) or {}
        config = load_sche_config()
        idx = data.get("index")
        if idx is not None and isinstance(idx, int):
            if 0 <= idx < len(config["specific_periods"]):
                removed = config["specific_periods"].pop(idx)
                save_sche_config(config)
                return jsonify({"status": "success", "message": f"已删除索引 {idx}", "removed": removed}), 200
        return jsonify({"status": "error", "message": "无效的索引或参数"}), 400
    except Exception as e:
        return jsonify({"status": "error", "message": str(e)}), 500

@sche_bp.route("/clear", methods=["POST"])
def api_clear_schedule():
    """清空所有具体时间段"""
    try:
        config = load_sche_config()
        config["specific_periods"] = []
        save_sche_config(config)
        return jsonify({"status": "success", "message": "已清空所有具体时间段"}), 200
    except Exception as e:
        return jsonify({"status": "error", "message": str(e)}), 500

def schedule_check(default_ranges=None):
    """
    主检查函数：支持临时暂停、临时运行、具体时间段、周循环安排
    """
    import zMainLoopApi
    import xMumu as zMumu
    import xAlas as zAlas
    from random import randint
    from notify.xBarkCustom import PerseusNotifyMsg

    if is_debug_mode():
        debug_id = randint(1, 100)
        debug_log(f"👇id:{debug_id}, sche(zScheApi):{zMainLoopApi.SCHEDULESTOP}, push:{zMainLoopApi.HANDLEPUSH}")

    now = datetime.datetime.now()
    now_time = now.time()
    current_minutes = now_time.hour * 60 + now_time.minute
    weekday_names = ["monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"]
    current_weekday = weekday_names[now.weekday()]

    config = load_sche_config()
    time_matched = False
    config_changed = False

    # 0. 检查临时状态 (临时暂停 / 临时运行)
    temp_pause_until = config.get("temp_pause_until")
    temp_run_until = config.get("temp_run_until")
    
    force_paused = False
    force_run = False

    if temp_pause_until:
        try:
            dt_pause = datetime.datetime.fromisoformat(temp_pause_until)
            if now < dt_pause:
                force_paused = True
            else:
                config["temp_pause_until"] = None
                config_changed = True
        except Exception:
            config["temp_pause_until"] = None
            config_changed = True

    if not force_paused and temp_run_until:
        try:
            dt_run = datetime.datetime.fromisoformat(temp_run_until)
            if now < dt_run:
                force_run = True
            else:
                config["temp_run_until"] = None
                config_changed = True
        except Exception:
            config["temp_run_until"] = None
            config_changed = True

    if config_changed:
        save_sche_config(config)

    if force_paused:
        time_matched = False
    elif force_run:
        time_matched = True
    else:
        # 1. 检查具体时间段 (specific_periods)
        for period in config.get("specific_periods", []):
            try:
                start_str = period.get("start")
                end_str = period.get("end")
                if start_str and end_str:
                    dt_start = datetime.datetime.strptime(start_str, "%Y-%m-%d %H:%M")
                    dt_end = datetime.datetime.strptime(end_str, "%Y-%m-%d %H:%M")
                    if dt_start <= now <= dt_end:
                        time_matched = True
                        break
            except Exception:
                continue

        # 2. 检查周循环安排 (weekly)
        if not time_matched:
            weekly = config.get("weekly", DEFAULT_WEEKLY)
            day_ranges = weekly.get(current_weekday, [])
            if not day_ranges and default_ranges and current_weekday in ["monday", "tuesday", "wednesday", "thursday", "friday"]:
                day_ranges = default_ranges

            for time_range in day_ranges:
                try:
                    s_str, e_str = time_range.split("-")
                    s_h, s_m = map(int, s_str.split(":"))
                    e_h, e_m = map(int, e_str.split(":"))
                    start_m = s_h * 60 + s_m
                    end_m = e_h * 60 + e_m

                    if start_m <= end_m:
                        matched = start_m <= current_minutes <= end_m
                    else:
                        matched = current_minutes >= start_m or current_minutes <= end_m

                    if matched:
                        time_matched = True
                        break
                except Exception:
                    continue

    # 3. 状态联动逻辑
    if zMainLoopApi.SCHEDULESTOP is True:
        if zMainLoopApi.HANDLEPUSH is False:
            if zMainLoopApi.SCHEDULEON:
                if time_matched:
                    try:
                        zMainLoopApi.HANDLEPUSH = True
                        zMainLoopApi.start_alas_mumu_check_timer()
                        zMainLoopApi.SCHEDULESTOP = False
                        logger.success("Schedule start success (zScheApi)")
                        PerseusNotifyMsg("Schedule", "Schedule start success")
                    except Exception as e:
                        logger.exception(f"❌ Schedule start error: {e}")
                        push_markdown_msg("Schedule Start Error", f"定时调度启动失败: `{e}`", level="error", exc=e)
                else:
                    try:
                        zMumu.once_hidemumu()
                        zAlas.once_hidealas()
                        debug_log("Schedule hide success (zScheApi)")
                    except Exception as e:
                        logger.error(f"❌ Schedule hide error: {e}")
            else:
                zMainLoopApi.SCHEDULESTOP = False
                logger.info("Release schedulestop")
        else:
            zMainLoopApi.SCHEDULESTOP = False
            logger.info("schedule recovered.")
    else:
        if zMainLoopApi.HANDLEPUSH is True:
            if zMainLoopApi.SCHEDULEON:
                if not time_matched:
                    try:
                        zMainLoopApi.enter_standby()
                        zMainLoopApi.SCHEDULESTOP = True
                        logger.success("Schedule stop success (zScheApi)")
                        PerseusNotifyMsg("Schedule", "Schedule stop success")
                    except Exception as e:
                        logger.exception(f"❌ Schedule stop error: {e}")
                        push_markdown_msg("Schedule Stop Error", f"定时调度停止失败: `{e}`", level="error", exc=e)

    if is_debug_mode():
        debug_log(f"👆id:{debug_id if 'debug_id' in locals() else 0}, sche(zScheApi):{zMainLoopApi.SCHEDULESTOP}, time:{time_matched}, push:{zMainLoopApi.HANDLEPUSH}")
    return time_matched
