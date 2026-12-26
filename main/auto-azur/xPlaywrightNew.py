import json
import os
import re
import time
import urllib.request
from playwright.sync_api import expect, sync_playwright
from core.xPath import PROJECT_ROOT
from core.xConfig import get_config
from xCommon import logger, debug_log, push_markdown_msg

_PUSHSERVER_PORT = int(get_config("pushserver.listen_port", default=25566) or 25566)


def is_site_accessible(url="http://127.0.0.1:22267/"):
    """
    轻量级检查目标网页是否可访问
    """
    try:
        with urllib.request.urlopen(url, timeout=3) as response:
            return response.status in (200, 301, 302, 401, 403)
    except Exception:
        return False


def wait_for_site_ready(url="http://127.0.0.1:22267/", max_wait_sec=180):
    """
    循环检查网页状态，在最长指定时间内等待网页在线。
    """
    if is_site_accessible(url):
        logger.info(f"🌐 检测到 {url} 已在线。")
        return True

    logger.info(f"⌛ 未检测到网页服务 ({url}) 在线，等待恢复中...")

    start_time = time.time()
    while time.time() - start_time < max_wait_sec:
        elapsed = int(time.time() - start_time)
        debug_log(f"⏳ 正在等待网页响应...（已等待 {elapsed}s / 最多 {max_wait_sec}s）")

        if is_site_accessible(url):
            logger.success("🎉 检测到网页已恢复在线状态！")
            return True

        time.sleep(3)

    logger.error(f"🚨 错误：等待 {url} 超时（>{max_wait_sec}s），网页无响应，任务终止。")
    return False


def fix_and_load_storage(json_path):
    """
    读取并修正 auth.json 的格式问题，确保所有的 localStorage value 都是字符串。
    """
    if not os.path.exists(json_path):
        return None

    try:
        with open(json_path, "r", encoding="utf-8") as f:
            data = json.load(f)

        if "origins" in data:
            for origin in data["origins"]:
                if "localStorage" in origin:
                    for item in origin["localStorage"]:
                        if not isinstance(item.get("value"), str):
                            item["value"] = json.dumps(
                                item["value"], ensure_ascii=False
                            )

        return data
    except Exception as e:
        logger.warning(f"解析 auth.json 失败: {e}")
        return None


def post_data_to_endpoint(url: str, payload_dict: dict) -> bool:
    """
    通用的 HTTP POST 请求提交工具
    """
    try:
        req_data = json.dumps(payload_dict).encode("utf-8")
        req = urllib.request.Request(
            url,
            data=req_data,
            headers={"Content-Type": "application/json"},
            method="POST"
        )
        with urllib.request.urlopen(req, timeout=5) as resp:
            debug_log(f"✅ 数据成功提交至 {url}，响应状态码: {resp.status}")
            return True
    except Exception as e:
        logger.warning(f"⚠️ 提交至 {url} 失败: {e}")
        return False


def check_is_in_instance(page, need_print: bool = False) -> bool:
    """
    核对是否在实例页面（检查 topbar 标题是否为 Overview / 运行总览）
    """
    try:
        title_elem = page.locator(".legacy-topbar-title")

        if not title_elem.is_visible():
            return False

        title = title_elem.inner_text().strip()

        if need_print:
            debug_log(f".legacy-topbar-title --> {title}")

        return title.lower() in ("overview", "运行总览")

    except Exception as e:
        if need_print:
            debug_log(f"实例页面检测异常: {e}")
        return False

def nav_to_instance(page):
    """
    ② 函数前往实例页：点击 instance-tabs 中的实例按钮
    点击后通过 check_is_in_instance(page) 确认是否进入实例页
    简称: instance
    """
    try:
        logger.info("🖥️ 正在前往实例页...")

        instance_tab = page.locator(
            '.instance-tabs button.instance-tab[aria-label="alas"]'
        ).first

        instance_tab.wait_for(state="visible", timeout=5000)

        for attempt in range(2):
            debug_log(f"🔄 正在进入实例页（第 {attempt + 1}/2 次）...")

            instance_tab.click(force=True)

            try:
                page.wait_for_function(
                    """() => {
                        const title = document.querySelector('.legacy-topbar-title');
                        if (!title) return false;
                        const text = title.textContent.trim().toLowerCase();
                        return text === 'overview' || text === '运行总览';
                    }""",
                    timeout=3000
                )
            except Exception:
                pass

            if check_is_in_instance(page, True):
                logger.success("✅ 已成功进入实例页")
                return True, "0003", "前往实例页成功"

            logger.warning("⚠️ 尚未进入实例页，准备重试...")

        msg = "前往实例页失败：连续 2 次点击后仍未检测到 Overview 页面"
        logger.warning(f"⚠️ {msg}")
        return False, "0004", msg

    except Exception as e:
        msg = f"前往实例页失败: {e}"
        logger.error(f"⚠️ {msg}")
        return False, "0004", msg


def ensure_instance_page(page):
    """
    位置检查与自动跳转：核对是否在实例页面，否则先跳转至实例页
    """
    if check_is_in_instance(page):
        debug_log("📍 当前已在实例页面。")
        return True
    logger.info("📍 当前不在实例页面，正自动跳转至实例页...")
    success, _, _ = nav_to_instance(page)
    return success


def check_updates(page):
    """
    ③函数检查更新：检查 <a class="update-notice sidebar-update-notice" href="#/updater"...><span>新</span></a>
    如果有那么点击它，然后会跳转到 updater 页，暂时不做处理。
    简称: check_update
    """
    try:
        logger.info("🔍 正在检查更新...")
        update_notice = page.locator('a.update-notice[href="#/updater"], a[href="#/updater"]').first
        if update_notice.is_visible():
            logger.info("📢 检测到新版本更新提示，点击跳转至更新页...")
            update_notice.click(force=True)
            page.wait_for_timeout(1000)
            return True, "0005", "发现新版本并已点击跳转至 Updater 页面"
        else:
            debug_log("✨ 未检测到新版本更新提示。")
            return True, "0006", "未发现新版本"
    except Exception as e:
        msg = f"检查更新执行异常: {e}"
        logger.warning(f"⚠️ {msg}")
        return False, "0007", msg


def get_resource_list(page):
    """
    ④ 函数获取资源列表
    简称: get_resources
    """
    try:
        if not ensure_instance_page(page):
            return False, "0010", "无法进入实例页，放弃获取资源列表"
        logger.info("📦 正在获取资源列表...")

        resource_grid = page.locator(
            ".resource-grid.resource-fit.resource-fit-text.resource-dense"
        ).first

        resource_grid.wait_for(state="visible", timeout=5000)
        resource_html = resource_grid.evaluate("el => el.outerHTML")
        debug_log(f"资源列表 HTML 长度: {len(resource_html)}")

        target_url = f"http://127.0.0.1:{_PUSHSERVER_PORT}/main/ap/set"

        if post_data_to_endpoint(target_url, {"html": resource_html}):
            logger.success("✅ 资源列表获取并提交成功")
            return True, "0008", "获取并提交资源列表成功"
        return False, "0009", "资源列表接口提交失败"

    except Exception as e:
        msg = f"获取资源列表异常: {e}"
        logger.warning(f"⚠️ {msg}")
        return False, "0010", msg


def get_task_list(page):
    """
    ⑤函数获取任务列表
    简称: get_tasks
    """
    try:
        if not ensure_instance_page(page):
            return False, "0013", "无法进入实例页，放弃获取任务列表"
        logger.info("📋 正在获取任务列表...")

        task_list = page.locator(
            'section.rail-schedule[aria-label="任务计划"] .rail-task-list'
        )

        task_list.wait_for(state="attached", timeout=5000)
        task_html = task_list.evaluate("el => el.outerHTML")
        debug_log(f"📦 成功获取任务列表 HTML (长度: {len(task_html)})")

        target_url = f"http://127.0.0.1:{_PUSHSERVER_PORT}/main/ap/set2"

        if post_data_to_endpoint(target_url, {"html": task_html}):
            logger.success("✅ 任务列表获取并提交成功")
            return True, "0011", "获取并提交任务列表成功"
        return False, "0012", "任务列表接口提交失败"

    except Exception as e:
        msg = f"获取任务列表异常: {e}"
        logger.warning(f"⚠️ {msg}")
        return False, "0013", msg


def start_scheduler(page):
    """
    ⑥ 函数启动调度器
    简称: start
    """
    try:
        if not ensure_instance_page(page):
            return False, "0016", "无法进入实例页，放弃启动调度器"
        logger.info("⚡ 正在检查调度器状态...")

        stop_btn = page.locator(
            'button.scheduler-toggle.danger:not([disabled])'
        ).filter(has_text="停止运行")

        processing_btn = page.locator(
            'button.scheduler-toggle.danger[disabled]'
        ).filter(has_text="正在处理")

        start_btn = page.locator(
            'button.scheduler-toggle.primary'
        ).filter(has_text="启动调度器")

        if stop_btn.is_visible():
            logger.info("▶️ 调度器当前已处于运行状态。")
            return True, "0014", "调度器已在运行状态"

        if processing_btn.is_visible():
            logger.info("⏳ 调度器正在处理，等待状态结束（最多 5 秒）...")
            try:
                processing_btn.wait_for(state="hidden", timeout=5000)
            except Exception:
                msg = "调度器处理状态等待超时（5 秒）"
                logger.warning(f"⚠️ {msg}")
                return False, "0016", msg

            debug_log("🔄 处理状态已消失，重新检查调度器状态...")
            if stop_btn.is_visible():
                logger.success("🎉 调度器已进入运行状态！")
                return True, "0015", "成功启动调度器"

        start_btn.wait_for(state="visible", timeout=5000)
        logger.info("🚀 点击【启动调度器】按钮...")
        start_btn.click(force=True)

        stop_btn.wait_for(state="visible", timeout=15000)
        logger.success("🎉 确认调度器已进入【停止运行】状态！")
        return True, "0015", "成功启动调度器"

    except Exception as e:
        msg = f"启动调度器失败: {e}"
        logger.warning(f"⚠️ {msg}")
        return False, "0016", msg


def get_screenshot(page):
    """
    ⑦函数获取截图
    简称: get_screenshot
    """
    try:
        if not ensure_instance_page(page):
            return False, "0020", "无法进入实例页，放弃获取截图"
        logger.info("📸 正在检查页面截图...")

        screenshot_btn = page.locator(
            'button[role="tab"]'
        ).filter(has_text="截图").first

        screenshot_btn.wait_for(state="visible", timeout=5000)
        screenshot_btn.click(force=True)

        preview = page.locator(".preview-screen")
        preview.wait_for(state="attached", timeout=5000)

        screenshot_img = preview.locator("img")
        screenshot_img.wait_for(state="attached", timeout=20000)

        page.wait_for_function(
            """() => {
                const img = document.querySelector('.preview-screen img');
                return img &&
                    img.getAttribute('src') &&
                    img.getAttribute('src').startsWith('data:image/jpeg;base64,');
            }""",
            timeout=20000
        )

        image_src = screenshot_img.get_attribute("src")
        if not image_src or "," not in image_src:
            return False, "0017", "未能获取截图 Base64 数据"

        base64_data = image_src.split(",", 1)[1]
        debug_log(f"🖼️ 成功捕获 Base64 图片数据 (长度: {len(base64_data)})")

        target_url = f"http://127.0.0.1:{_PUSHSERVER_PORT}/main/ap/set3"

        if post_data_to_endpoint(target_url, {"image": base64_data}):
            logger.success("✅ 截图获取并提交成功")
            return True, "0018", "获取并提交截图成功"

        return False, "0019", "截图接口提交失败"

    except Exception as e:
        msg = f"获取截图过程出现异常: {e}"
        logger.warning(f"⚠️ {msg}")
        return False, "0020", msg


def main(
    headless: bool = True,
    task_list: list = None,
    base_url: str = "http://127.0.0.1:22267/",
):
    """
    任务简称对照表：
    - 'instance': 前往实例页 (②)
    - 'check_update': 检查更新 (③)
    - 'get_resources': 获取资源列表 (④)
    - 'get_tasks': 获取任务列表 (⑤)
    - 'start': 启动调度器 (⑥)
    - 'get_screenshot': 获取截图 (⑦)
    """
    if task_list is None:
        task_list = ["instance", "start", "get_resources", "get_tasks"]

    if not wait_for_site_ready(base_url, max_wait_sec=180):
        err_msg = f"目标网址 {base_url} 无法访问"
        push_markdown_msg(
            "Playwright 站点不可达",
            err_msg,
            level="error",
            code="0000",
            details={"URL": base_url, "任务列表": ", ".join(task_list)},
        )
        return [False, [[False, "0000", f"错误：{err_msg}"]]]

    task_results = []
    task_handlers = {
        "instance": nav_to_instance,
        "check_update": check_updates,
        "get_resources": get_resource_list,
        "get_tasks": get_task_list,
        "start": start_scheduler,
        "get_screenshot": get_screenshot,
    }

    with sync_playwright() as p:
        browser = p.chromium.launch(headless=headless)
        try:
            current_dir = PROJECT_ROOT
            auth_json_path = os.path.join(current_dir, "auth.json")

            storage_data = fix_and_load_storage(auth_json_path)
            if storage_data:
                debug_log("🔐 正在加载 auth.json 登录凭证...")
                context = browser.new_context(storage_state=storage_data)
            else:
                debug_log("ℹ️ 未找到有效 auth.json，使用全新上下文打开...")
                context = browser.new_context()

            page = context.new_page()

            try:
                logger.info(f"🚀 打开目标页面: {base_url}")
                page.goto(base_url, timeout=30000)
                page.wait_for_load_state("domcontentloaded")
            except Exception as load_err:
                logger.exception(f"🚨 打开网页异常: {load_err}")
                push_markdown_msg(
                    "Playwright 页面打开失败",
                    f"打开目标页面 `{base_url}` 时发生异常。",
                    level="error",
                    code="0000",
                    exc=load_err,
                )
                return [False, [[False, "0000", f"页面打开失败: {load_err}"]]]

            for task in task_list:
                task_key = str(task).lower().strip()
                t0 = time.time()
                logger.info(f"📋 执行 Playwright 任务: [{task_key}]")

                handler = task_handlers.get(task_key)
                if handler:
                    success, code, msg = handler(page)
                else:
                    success, code, msg = False, "0099", f"未知的任务简称: {task}"
                    logger.warning(f"⚠️ {msg}")

                task_results.append([success, code, msg])
                debug_log(f"任务 [{task_key}] 耗时 {time.time() - t0:.2f}s -> success={success}, code={code}, msg={msg}")

            if not headless:
                page.wait_for_timeout(2000)
        finally:
            browser.close()

    is_all_success = all(item[0] for item in task_results)
    return [is_all_success, task_results]


if __name__ == "__main__":
    # 默认按顺序执行：前往主页 -> 前往实例页 -> 启动调度器 -> 获取资源列表 -> 获取任务列表
    # 如需额外任务可添加 'get_screenshot' 或 'check_update'
    default_tasks = ["instance", "start", "get_resources", "get_tasks","get_screenshot"]
    
    result = main(
        headless=False,
        task_list=default_tasks,
        base_url="http://127.0.0.1:22267/"
    )
    
    print("\n" + "="*40)
    print("📊 最终运行结果总结:")
    print(f"整体执行是否成功: {result[0]}")
    print("详细任务日志:")
    for res in result[1]:
        print(f"  - 状态: {'SUCCESS' if res[0] else 'FAILED'} | 编号: {res[1]} | 信息: {res[2]}")
    print("="*40)