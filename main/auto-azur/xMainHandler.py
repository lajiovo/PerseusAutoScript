from xCommon import logger, debug_log, is_debug_mode, push_markdown_msg
import traceback
import xAlas as zAlas
import xMumu as zMumu
import xPlaywrightNew as zPlaywrightNew
import integrations.xPGRJZ as zPGRJZ
import re
from notify.xBarkCustom import PerseusErrorMsg, PerseusWarningMsg, PerseusNotifyMsg
from core.xConfig import get_config

LOG_PATH = get_config("alas.alas_log")

from pathlib import Path
from datetime import date

def get_latest_alas_log(LOG_PATH=LOG_PATH, lines=10):
    if not LOG_PATH:
        return None
    log_dir = Path(LOG_PATH)
    if not log_dir.exists() or not log_dir.is_dir():
        debug_log(f"Alas 日志目录不存在: {LOG_PATH}")
        return None
    today = date.today().isoformat()

    pattern = re.compile(r"^(\d{4}-\d{2}-\d{2})_alas\.txt$")
    files = []

    for file in log_dir.iterdir():
        match = pattern.match(file.name)
        if match:
            files.append((match.group(1), file))

    if not files:
        return None

    # 优先今天，否则选择日期最新的
    latest_file = next(
        (f for d, f in files if d == today),
        max(files, key=lambda x: x[0])[1]
    )

    with latest_file.open("r", encoding="utf-8", errors="replace") as f:
        content = f.readlines()[-lines:]

    # 日志等级替换
    level_icons = {
        "TRACE": "🔬",
        "DEBUG": "🔍",
        "INFO": "ℹ️",
        "SUCCESS": "✅",
        "WARNING": "⚠️",
        "ERROR": "❌",
        "CRITICAL": "🚨",
    }

    result = []

    for line in content:
        # 日期剥除，保留时分
        line = re.sub(
            r"\d{4}-\d{2}-\d{2} (\d{2}:\d{2}):\d{2}(?:\.\d+)?",
            r"\1",
            line
        )

        # 日志等级替换
        line = re.sub(
            r"\|\s*(TRACE|DEBUG|INFO|SUCCESS|WARNING|ERROR|CRITICAL)\s*\|",
            lambda m: f"| {level_icons[m.group(1)]} |",
            line
        )

        result.append(line)

    return "".join(result)

def _format_log_block(lines=10):
    """安全获取并格式化 Alas 最近日志代码块。"""
    log_text = get_latest_alas_log(lines=lines)
    if not log_text:
        return ""
    return f"\n\n```Log:\n{log_text}\n```"


def _md_original(title, body):
    """将原始推送附为 Markdown 代码块。"""
    title = title or ""
    body = body or ""
    raw_text = f"Title: {title}\nBody: {body}" if title and body else (title or body)
    return f"\n\n```text\n{raw_text}\n```"


_LAST_CHECK_ANALYSIS: dict = {}

_ERROR_CODE_DIAGNOSIS = {
    "0010": ("权限不足", "当前主进程不具备管理员权限，无法执行窗口隐藏或进程清理，请以管理员身份重启服务。"),
    "0007": ("Alas 路径无效", "未找到 Alas 可执行文件，请检查 config.toml 中 alas.alas_path 配置。"),
    "0008": ("Alas 启动异常", "调用 subprocess 启动 Alas 失败，请检查文件权限、杀软拦截或路径完整性。"),
    "0002": ("Alas 清理异常", "清理 Alas 进程或端口 (22267/22268) 时发生异常。"),
    "0003": ("Alas 窗口检测异常", "枚举或隐藏 AzurPilot 窗口时发生 Win32 API 异常。"),
    "0004": ("Alas 窗口隐藏超时", "在规定时间内未隐藏足够数量的 AzurPilot 窗口，且 WebUI 仍不可访问（可能卡在更新或启动画面）。"),
    "0012": ("MuMu 隐藏超时", "MuMu 多次启动/隐藏均超时，请检查模拟器是否卡死、弹窗阻塞或窗口标题变化。"),
    "0014": ("MuMu 流程异常", "执行 MuMu 启动/隐藏时抛出未预期异常。"),
    "0015": ("MuMu 启动失败", "无法拉起 MuMu 主程序或设备进程，请检查 config.toml 中 mumu.paths 配置。"),
    "0000": ("WebUI 不可访问", "AzurPilot WebUI (127.0.0.1:22267) 超时无响应或页面打开失败。"),
    "0016": ("调度器启动失败", "Playwright 未能点击或确认【启动调度器】，请检查实例状态或页面元素变化。"),
    "0020": ("截图获取异常", "Playwright 获取预览截图超时或失败。"),
    "0098": ("外部中止", "收到 stop_event 停止信号，流程主动中止。"),
}


def get_last_check_analysis() -> dict:
    """获取最近一次 run_alas_mumu_check 的错误根因分析。"""
    return dict(_LAST_CHECK_ANALYSIS)


def analyze_check_failures(failure_history: list[dict]) -> dict:
    """
    统筹分析 run_alas_mumu_check 过程中的各函数报错，定位根因并给出排查建议。
    """
    if not failure_history:
        return {
            "root_func": "unknown",
            "root_code": "",
            "category": "未知错误",
            "suggestion": "未记录到具体子函数错误，请查看系统日志。",
            "summary": "未记录到具体失败轨迹",
            "trace_md": "- 无失败记录",
        }

    primary = failure_history[-1]
    for item in failure_history:
        if item.get("code") in ("0010", "0007", "0008", "0015"):
            primary = item
            break

    code = str(primary.get("code", ""))
    func_name = primary.get("func", "unknown")
    reason = primary.get("reason", "")
    category, suggestion = _ERROR_CODE_DIAGNOSIS.get(
        code,
        ("运行异常", f"函数 `{func_name}` 返回失败，请结合具体错误信息与 Alas 日志排查。"),
    )

    trace_lines = [
        f"- `{item.get('func')}` `[#{item.get('code', '-')}]`: {item.get('reason', '')}"
        for item in failure_history[-6:]
    ]
    trace_md = "\n".join(trace_lines)
    summary = f"[{category}] `{func_name}` (#{code}): {reason}"

    return {
        "root_func": func_name,
        "root_code": code,
        "category": category,
        "suggestion": suggestion,
        "reason": reason,
        "summary": summary,
        "trace_md": trace_md,
    }


def run_alas_mumu_check(stop_event=None):
    """
    通用检查与恢复函数
    按 [ "instance", "start", "get_resources", "get_tasks", "get_screenshot"] 顺序执行 Playwright 操作并根据返回状态自动恢复。
    """
    global _LAST_CHECK_ANALYSIS
    _LAST_CHECK_ANALYSIS = {}
    failure_history: list[dict] = []

    def _record_failure(func_name: str, code: str, reason: str):
        failure_history.append({
            "func": func_name,
            "code": str(code or ""),
            "reason": str(reason or ""),
        })

    def _finish_with_failure(abort_reason: str = ""):
        global _LAST_CHECK_ANALYSIS
        analysis = analyze_check_failures(failure_history)
        _LAST_CHECK_ANALYSIS = analysis
        logger.critical(f"Alas/MuMu 检查失败根因: {analysis['summary']} | 建议: {analysis['suggestion']}")

        if analysis["root_code"] != "0098":
            push_markdown_msg(
                f"Alas/MuMu 自动恢复失败 [{analysis['category']}]",
                abort_reason or f"核心故障定位：`{analysis['root_func']}` 返回异常。",
                level="error",
                code=analysis["root_code"],
                details={
                    "出错函数": analysis["root_func"],
                    "错误分类": analysis["category"],
                    "详细原因": analysis["reason"],
                    "排查建议": analysis["suggestion"],
                },
                extra_blocks=[
                    ("失败轨迹", "markdown", analysis["trace_md"]),
                    ("Alas 最近日志", "text", get_latest_alas_log() or ""),
                ],
            )
        return False

    if not zMumu.is_mumu_running():
        logger.info("检测到 MuMu 未运行")
    if not zAlas.is_site_accessible():
        logger.info("AzurPilot WebUI 不可访问")

    alas_hard_restart_count = 0
    mumu_restart_count = 0

    max_hard_restarts = 3
    max_mumu_restarts = 2
    need_check = False
    logger.info("开始执行 Alas & MuMu 状态自动化检查流程...")
    zMumu.once_hidemumu()
    zAlas.once_hidealas()

    standard_task_list = ["instance", "start", "get_resources", "get_tasks", "get_screenshot"]

    while True:
        if stop_event and stop_event.is_set():
            _record_failure("run_alas_mumu_check", "0098", "收到 stop_event 停止信号")
            logger.warning(f"⚠ 将跳过进行中的 check (开头), stop_event={stop_event.is_set()}")
            return _finish_with_failure("收到停止信号，流程主动中止。")

        if (
            alas_hard_restart_count >= max_hard_restarts
            or mumu_restart_count >= max_mumu_restarts
        ):
            try:
                zAlas.cleanup()
                zMumu.mumu_kill()
                zMumu.once_hidemumu()
                zAlas.once_hidealas()
            except Exception as e:
                logger.exception(f"清理进程时出现异常: {e}")
            return _finish_with_failure(
                f"重启次数达到上限（Alas `{alas_hard_restart_count}/{max_hard_restarts}`, MuMu `{mumu_restart_count}/{max_mumu_restarts}`），已停止重试并清除进程。"
            )

        if not zAlas.is_process_running():
            logger.info("Alas 未在运行，准备重启...")
            clean_res = zAlas.cleanup()
            if not clean_res[0]:
                _record_failure("zAlas.cleanup", clean_res[1], clean_res[2])
                if clean_res[1] == "0010":
                    return _finish_with_failure("缺少管理员权限，无法清理 Alas 进程。")

            use_extra = (alas_hard_restart_count >= 1) or need_check
            debug_log(f"调用 zAlas.start(extra={use_extra})")
            start_res = zAlas.start(extra=use_extra, stop_event=stop_event)
            alas_hard_restart_count += 1
            if start_res[0]:
                logger.success("Alas 重启成功")
            else:
                _record_failure("zAlas.start", start_res[1], start_res[2])
                if start_res[1] in ("0010", "0098"):
                    return _finish_with_failure(start_res[2])
                if not zAlas.is_site_accessible():
                    logger.error(f"Alas 重启失败 [{start_res[1]}]: {start_res[2]}")
                    need_check = True
                else:
                    logger.info("网页可以访问，继续后续检查")

        if stop_event and stop_event.is_set():
            _record_failure("run_alas_mumu_check", "0098", "收到 stop_event 停止信号")
            logger.warning(f"⚠ 将跳过进行中的 check (alas-mumu), stop_event={stop_event.is_set()}")
            return _finish_with_failure("收到停止信号，流程主动中止。")

        if not zMumu.is_mumu_running():
            logger.info("检测到 MuMu 不在运行，准备拉起...")
            zMumu.mumu_kill()
            mumu_res = zMumu.hidemumu(stop_event=stop_event)
            if not mumu_res[0]:
                _record_failure("zMumu.hidemumu", mumu_res[1], mumu_res[2])
                if mumu_res[1] in ("0010", "0098"):
                    return _finish_with_failure(mumu_res[2])
                logger.error(f"MuMu 未能正常重启 [{mumu_res[1]}]: {mumu_res[2]}")
                mumu_restart_count += 2
            else:
                logger.success("MuMu 正常重启")
                mumu_restart_count += 1

        if stop_event and stop_event.is_set():
            _record_failure("run_alas_mumu_check", "0098", "收到 stop_event 停止信号")
            logger.warning(f"⚠ 将跳过进行中的 check (mumu-site), stop_event={stop_event.is_set()}")
            return _finish_with_failure("收到停止信号，流程主动中止。")

        if zAlas.is_site_accessible():
            logger.info(
                f"网页正常，开始运行 Playwright 任务... "
                f"(Alas 硬重启: {alas_hard_restart_count}/{max_hard_restarts}, MuMu 重启: {mumu_restart_count}/{max_mumu_restarts})"
            )
            is_all_success, task_results = zPlaywrightNew.main(
                headless=True,
                task_list=standard_task_list,
            )
            debug_log(f"Playwright 返回结果: is_all_success={is_all_success}, task_results={task_results}")
            codes = [item[1] for item in task_results]
            for item in task_results:
                if not item[0]:
                    _record_failure("zPlaywrightNew.main", item[1], item[2])
            if "0000" in codes:
                logger.warning("检测到页面无响应/无法访问状态码 (0000)，触发 Alas 重启...")
                zAlas.cleanup()
                continue
            if not is_all_success:
                failed_items = [item for item in task_results if not item[0]]
                logger.warning(f"Playwright 部分任务未成功（继续运行不中断）: {failed_items}")
            else:
                logger.success("Playwright 全部任务执行成功")
            return True
        else:
            _record_failure("zAlas.is_site_accessible", "0000", "AzurPilot WebUI (22267) 不可访问")
            logger.error("网页无法访问，结束 Alas 进程并重试")
            zAlas.cleanup()

def _recover_emulator(raw_msg: str, warn_title: str, warn_summary: str) -> bool:
    """统一的模拟器异常恢复流程（kill -> hidemumu -> playwright start -> run_alas_mumu_check）。"""
    PerseusWarningMsg(
        warn_title,
        f"{warn_summary}\n\n{raw_msg}{_format_log_block()}",
    )

    logger.info("[执行动作] 清理并重启隐藏 MuMu 模拟器...")
    zMumu.mumu_kill()
    zMumu.hidemumu()
    zPlaywrightNew.main(task_list=["start"])

    logger.info("[执行动作] 调用 Alas & MuMu 检查恢复流程...")
    if not run_alas_mumu_check():
        logger.error("[修复结果] ❌ 模拟器拉起/修复失败")
        PerseusErrorMsg(
            "Emulator Recovery Failed",
            f"❌ **[恢复失败]** 模拟器自动拉起/修复失败，需人工干预。\n\n{raw_msg}{_format_log_block()}",
        )
        return False

    logger.success("[修复结果] 模拟器已成功拉起并修复！")
    PerseusNotifyMsg(
        "Emulator Recovered",
        f"✅ **[模拟器恢复]** **Emulator** 已经成功重启并恢复运行。\n\n{raw_msg}",
    )
    return True


def Handlepush(msg_dict: dict):
    try:
        title = msg_dict.get("title", "")
        body = msg_dict.get("body", "")

        raw_msg = _md_original(title, body)
        log_block = _format_log_block()

        logger.info(f"[消息接收] 收到新推送通知 | 标题: 『{title}』")
        debug_log(f"Handlepush 原始消息: {msg_dict}")

        if "AzurPilot" in title:
            debug_log("[状态检测] 判定为 AzurPilot 相关消息，正在解析...")

            if "警告" in body or "崩溃" in body or "警告" in title or "崩溃" in title:
                logger.warning("[风险预警] 检测到运行异常状态！")

                if "自动重启" in body:
                    logger.info(" -> 触发机制: 自动重启流程（轻度异常）")
                    PerseusNotifyMsg(
                        "Auto-restart Triggered",
                        f"🔄 **[自动重启]** **AzurPilot** 正在自动重启游戏...\n\n{raw_msg}{log_block}",
                    )
                    if not zMumu.hidemumu()[0]:
                        logger.warning("隐藏 MuMu 窗口失败")
                        PerseusWarningMsg(
                            "Failed to hide mumu window",
                            f"⚠️ **[隐藏失败]** 尝试隐藏 MuMu 窗口失败，请检查模拟器状态。\n\n{raw_msg}{log_block}",
                        )
                    else:
                        logger.success("已确保 MuMu 窗口隐藏无问题")

                elif "RequestHumanTakeover" in body or "RequestHumanTakeover" in title:
                    logger.warning(" -> 触发机制: 需要人工接管 (RequestHumanTakeover)")
                    PerseusWarningMsg(
                        "Human Takeover Requested",
                        f"⚠️ **[接管请求]** AzurPilot 请求人工干预。\n\n> 🔄 **正在尝试自动恢复流程...**\n\n{raw_msg}{log_block}",
                    )

                    logger.info("[执行动作] 调用 Alas & MuMu 检查恢复流程...")
                    if not run_alas_mumu_check():
                        logger.error("[修复结果] ❌ 修复失败，需人工干预")
                        PerseusErrorMsg(
                            "Recovery Failed",
                            f"❌ **[恢复失败]** 自动恢复流程已结束，但未能解决问题，需人工干预！\n\n{raw_msg}{_format_log_block()}",
                        )
                        return False
                    else:
                        logger.success("[修复结果] 清除障碍，运行恢复正常！")
                        PerseusNotifyMsg(
                            "Recovery Successful",
                            f"✅ **[恢复成功]** AzurPilot 问题已成功解决，恢复正常运行。\n\n{raw_msg}{_format_log_block()}",
                        )

                elif "EmulatorNotRunningError" in body or "EmulatorNotRunningError" in title:
                    logger.warning(" -> 触发机制: 模拟器未运行 (EmulatorNotRunningError)")
                    return _recover_emulator(
                        raw_msg,
                        "Emulator Stopped",
                        "⚠️ **[模拟器异常]** 检测到模拟器停止运行，正在尝试重启并检查状态...",
                    )

                elif "模拟器离线" in body or "正在尝试重启模拟器" in body:
                    logger.warning(" -> 触发机制: 模拟器离线")
                    return _recover_emulator(
                        raw_msg,
                        "Emulator offline",
                        "⚠️ **[模拟器离线]** 检测到模拟器已离线，正在重新拉起...",
                    )

                else:
                    logger.warning(" -> 触发机制: 未知警告/错误")
                    PerseusWarningMsg(
                        "Unknown Error Detected",
                        f"⚠️ **[未知异常]** 检测到非预期错误，正在尝试通用的自动恢复流程...\n\n{raw_msg}{log_block}",
                    )

                    logger.info("[执行动作] 调用 Alas & MuMu 检查恢复流程...")
                    if not run_alas_mumu_check():
                        logger.error("[修复结果] ❌ 未知错误修复失败")
                        PerseusErrorMsg(
                            "Recovery Failed",
                            f"❌ **[恢复失败]** 无法自动解决该未知错误，请手动检查日志。\n\n{raw_msg}{_format_log_block()}",
                        )
                        return False
                    else:
                        logger.success("[修复结果] 异常已顺利排查！")
                        PerseusNotifyMsg(
                            "Recovery Successful",
                            f"✅ **[恢复成功]** **Unknown error** 已经排查并解决成功。\n\n{raw_msg}",
                        )

            else:
                if "顶级奖励" in title or "钻石" in body:
                    logger.success("Good News! 💎 红尖尖委托大成功！")
                    match = re.search(r"本次获得钻石\s*\*\s*(\d+)", body)
                    if match:
                        diamond_count = match.group(1)
                        logger.info(f" -> 解析成功: 获得钻石 * {diamond_count}")
                        PerseusNotifyMsg(
                            "Gems Obtained!",
                            f"💎 **[委托大成功]** **Gems commission successful!**\n\n- **获得奖励**: 💎 `x{diamond_count}`",
                        )
                    else:
                        logger.info(" -> 解析成功: 获得钻石奖励（未匹配到具体数值）")
                        PerseusNotifyMsg(
                            "Gems Obtained!",
                            f"💎 **[委托]** **Commission**\n\n{raw_msg}",
                        )

                elif "行动力出现变化" in title or ("行动力" in title and ("下跌" in body or "上涨" in body)):
                    debug_log("[AP Update] 收到行动力变化通知")
                    match = re.search(r"总行动力:\s*(\d+)\s*(上涨|下跌)\s*(\d+)行动力", body)
                    if match:
                        total_ap, direction, change_amount = match.groups()
                        debug_log(f" -> 解析成功: 总AP {total_ap}, {direction} {change_amount}")
                    else:
                        debug_log(" -> 行动力变化未精确匹配")

                elif "行动力不足" in title or "低于最低保留" in title or "行动力不足" in body or "低于最低保留" in body:
                    logger.warning("[AP Alert] 收到行动力不足/推迟任务通知")
                    match = re.search(r"总行动力\s*(\d+)\s*低于最低保留\s*(\d+)[，,]?\s*(.*)", body)
                    if match:
                        total_ap, min_reserve, action_taken = match.groups()
                        logger.info(f" -> 当前AP={total_ap}, 保留上限={min_reserve}, 处置={action_taken.strip()}")
                    else:
                        debug_log(" -> 低于保留值未精确匹配")

                elif "舰船经验检测报告" in title:
                    logger.info("[EXP Report] 收到舰船经验检测报告")
                    fleet_match = re.search(r"检测舰队:\s*(.+)", body)
                    unfilled_match = re.search(r"未满经验舰位:\s*(\d+)\s*艘", body)

                    fleet_name = fleet_match.group(1).strip() if fleet_match else "未知舰队"
                    unfilled_count = unfilled_match.group(1) if unfilled_match else "0"

                    ship_matches = re.findall(
                        r"舰位(\d+):\s*(Lv\.\d+)\s*\|\s*经验：([^\|]+)\s*\|\s*进度：([^│\|]+)\s*│\s*预计时间：([^\n]+)",
                        body
                    )

                    details = []
                    for pos, lv, exp, progress, eta in ship_matches:
                        progress_clean = progress.strip()
                        if progress_clean != "已满":
                            details.append(f"  • **舰位 {pos}** (`{lv}`): 进度 `{progress_clean}` | ⏱️ 预计剩余 `{eta.strip()}`")

                    detail_text = "\n".join(details) if details else "  • ✨ 全员经验已满"

                    notify_title = f"📊 经验检测报告 ({fleet_name})"
                    notify_body = (
                        f"📊 **[舰船经验检测报告]**\n"
                        f"- **检测舰队**: `{fleet_name}`\n"
                        f"- **未满经验舰位**: `{unfilled_count}` 艘\n\n"
                        f"**详细进度**: \n{detail_text}"
                    )

                    logger.info(f" -> 解析成功: 舰队={fleet_name}, 未满={unfilled_count}艘")
                    PerseusNotifyMsg(notify_title, notify_body)

                elif "成功" in title or "成功" in body:
                    logger.success("[Task Complete] 收到任务完成通知")
                    has_warning = "有可恢复错误" in title or "有可恢复错误" in body

                    task_match = re.search(r"任务\s*([^\s—–-]+)", body)
                    if not task_match:
                        task_match = re.search(r"<alas>\s*([^\s—–-]+)\s*成功", title)

                    task_name = task_match.group(1).strip() if task_match else "自动化任务"
                    status_str = "成功 (存在待关注的可恢复错误)" if has_warning else "顺利完成"
                    icon = "⚠️" if has_warning else "✅"

                    notify_title = f"{icon} 任务完成: {task_name}"
                    notify_body = (
                        f"📌 **[任务执行报告]**\n"
                        f"- **任务名称**: `{task_name}`\n"
                        f"- **执行状态**: {status_str}"
                        f"{log_block}"
                    )

                    logger.info(f" -> 解析成功: 任务={task_name}, 存在警告={has_warning}")
                    PerseusNotifyMsg(notify_title, notify_body)

                else:
                    logger.info("[日常通知] 常规推送消息，原样转发")
                    PerseusNotifyMsg(title, f"{body}")
        else:
            logger.info("[未知通知] 非 AzurPilot 消息，原样转发")
            PerseusNotifyMsg(title, f"{body}")

        return True

    except Exception as e:
        error_type = type(e).__name__
        logger.exception("💥 Handlepush 执行过程中抛出异常！")
        push_markdown_msg(
            f"Handlepush Script Error [{error_type}]",
            "处理推送消息时发生脚本异常。",
            level="error",
            details={
                "错误类型": error_type,
                "原始标题": msg_dict.get("title", ""),
                "原始内容": msg_dict.get("body", "")[:300],
            },
            exc=e,
        )
        return False

def parse_task_list(arg):
    """
    将传入的 arg 解析并强转为包含字符串的 list
    """
    default_list = [ "instance", "start", "get_resources", "get_tasks"]

    if not arg:
        return default_list

    # 1. 如果已经是 list，过滤确保元素全为 str
    if isinstance(arg, list):
        res = [str(x).strip() for x in arg if str(x).strip()]
        return res if res else default_list

    # 2. 如果是字符串，尝试解析
    if isinstance(arg, str):
        arg_str = arg.strip()
        # 尝试解析 JSON 格式的列表字符串，例如 '["check", "start"]'
        if arg_str.startswith("[") and arg_str.endswith("]"):
            try:
                parsed = json.loads(arg_str)
                if isinstance(parsed, list):
                    res = [str(x).strip() for x in parsed if str(x).strip()]
                    return res if res else default_list
            except Exception:
                pass

        # 否则按逗号/空格分隔处理，例如 "check, start, wait"
        res = [x.strip() for x in arg_str.replace(",", " ").split() if x.strip()]
        return res if res else default_list

    return default_list

def handlerun(data: dict):
    """
    用于处理 /run 收到的指令数据
    :data: 解析后的消息字典/数据结构
    :return: [bool, msg/result]
    """
    try:
        task = str(data.get("task", "")).lower().strip()
        debug_log(f"handlerun 收到指令: data={data}")

        # 0. 特殊快捷任务
        if "ikun" in task:
            res = run_alas_mumu_check()
            if not res:
                analysis = get_last_check_analysis()
                return [False, f"run_alas_mumu_check() -> False | {analysis.get('summary', '')}"]
            return [True, f"run_alas_mumu_check() -> {res}"]
        elif "admin" in task:
            res = zAlas.is_admin()
            return [True, f"zAlas.is_admin() -> {res}"]

        # 1. 处理 Alas 相关任务（注意：restart 必须在 start 之前匹配）
        elif "alas" in task:
            if "kill" in task or "cleanup" in task:
                res = zAlas.cleanup()
                return [True, f"zAlas.cleanup() -> {res}"]
            elif "restart" in task:
                res_cleanup = zAlas.cleanup()
                res_start = zAlas.start()
                return [True, f"zAlas.cleanup() -> {res_cleanup}, zAlas.start() -> {res_start}"]
            elif "start" in task:
                res = zAlas.start()
                return [True, f"zAlas.start() -> {res}"]
            elif "hidenow" in task:
                res = zAlas.once_hidealas()
                return [True, f"zAlas.once_hidealas() -> {res}"]
            elif "hide" in task:
                res = zAlas.hide()
                return [True, f"zAlas.hide() -> {res}"]
            elif "online" in task:
                res = zAlas.is_process_running()
                return [True, f"zAlas.is_process_running() -> {res}"]
            elif "ping" in task:
                res = zAlas.is_site_accessible()
                return [True, f"zAlas.is_site_accessible() -> {res}"]

        # 2. 处理 MuMu 相关任务
        elif "mumu" in task:
            if "kill" in task:
                res = zMumu.mumu_kill()
                return [True, f"zMumu.mumu_kill() -> {res}"]
            elif "hidenow" in task:
                res = zMumu.once_hidemumu()
                return [True, f"zMumu.once_hidemumu() -> {res}"]
            elif "start" in task or "hide" in task:
                res = zMumu.hidemumu()
                return [True, f"zMumu.hidemumu() -> {res}"]
            elif "online" in task:
                res = zMumu.is_mumu_running()
                return [True, f"zMumu.is_mumu_running() -> {res}"]

        # 3. 处理 Playwright 相关任务（支持 playwright 和 pw）
        elif "playwright" in task or "pw" in task:
            arg = data.get("arg")
            task_list = parse_task_list(arg)

            res = zPlaywrightNew.main(headless=True, task_list=task_list)
            return [True, f"zPlaywrightNew.main(task_list={task_list}) -> {res}"]

        # 4. 处理 PGRJZ 相关任务（支持 pgrjz 和 pg）
        elif "pgrjz" in task or "pg" in task:
            res = zPGRJZ.run()
            return [True, f"zPGRJZ.run() -> {res}"]

    except Exception as e:
        error_type = type(e).__name__
        error_detail = str(e)
        logger.exception("💥 handlerun 执行过程中抛出异常！")
        push_markdown_msg(
            f"Handlerun Error [{error_type}]",
            f"执行指令 `{data.get('task', '')}` 时发生异常。",
            level="error",
            details={"错误类型": error_type, "请求参数": str(data)[:300]},
            exc=e,
        )
        return [False, f"Handlerun Error ({error_type}): {error_detail}"]

    logger.warning(f"handlerun 收到未知任务: {data.get('task')}")
    return [False, f"Unknown Task: {data.get('task')}"]


if __name__ == "__main__":
    # run_alas_mumu_check()
    print(f"\n\n```Log:\n{get_latest_alas_log()}\n```")