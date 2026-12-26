import datetime
import json
import os
import re
import sys
from pathlib import Path
from playwright.sync_api import sync_playwright

_MAIN_DIR = Path(__file__).resolve().parent.parent
for _p in (str(_MAIN_DIR / "auto-azur"), str(_MAIN_DIR)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from core.xPath import PROJECT_ROOT
from xCommon import logger, debug_log, push_markdown_msg

def run(headless: bool = True) -> bool:
    """
    签到自动化执行函数
    :param headless: 是否使用无头模式
    :return: 执行成功/跳过返回 True，发生任何异常返回 False
    """
    try:
        # 1. 运行前检查签到记录文件
        current_dir = PROJECT_ROOT
        log_path = str(os.path.join(current_dir, 'last_checkin.txt'))
        today_str = datetime.date.today().isoformat()  # YYYY-MM-DD

        # 如果文件不存在，新建空文件
        if not os.path.exists(log_path):
            with open(log_path, 'w', encoding='utf-8') as f:
                pass
            last_date = ''
        else:
            with open(log_path, 'r', encoding='utf-8') as f:
                last_date = f.read().strip()

        # 如果记录的时间是今天，直接跳过任务并返回 True
        if last_date == today_str:
            debug_log("今日已完成签到，跳过任务。")
            return True

        """
        # 无须确认签到成功与否，运行到此处即记录今天日期
        with open(log_path, 'w', encoding='utf-8') as f:
            f.write(today_str)
        print("已更新今日签到记录文件。")
        """

        # 2. Playwright 自动化任务
        auth_file = str(os.path.join(current_dir, 'pgrjzauth.json'))

        VIEW_WIDTH = 380
        VIEW_HEIGHT = 750

        with sync_playwright() as p:
            iphone_config = {
                'user_agent': (
                    'Mozilla/5.0 (iPhone; CPU iPhone OS 17_0 like Mac OS X) '
                    'AppleWebKit/605.1.15 (KHTML, like Gecko) Version/17.0 Mobile/15E148 Safari/604.1'
                ),
                'viewport': {'width': VIEW_WIDTH, 'height': VIEW_HEIGHT},
                'device_scale_factor': 2,
                'is_mobile': True,
                'has_touch': True,
            }

            browser = p.chromium.launch(
                headless=headless,
                args=[
                    '--window-size=380,800',
                    '--force-device-scale-factor=1',
                ]
            )

            has_auth = os.path.exists(auth_file)
            if not has_auth:
                logger.warning("未检测到 PGRJZ 历史凭证 pgrjzauth.json！")
                push_markdown_msg(
                    "PGRJZ 签到失败",
                    "未检测到登录凭证文件 `pgrjzauth.json`，请重新登录。",
                    level="warning",
                    details={"凭证路径": auth_file},
                )
                browser.close()
                return False

            context = browser.new_context(
                **iphone_config,
                storage_state=auth_file
            )

            context.add_init_script("""
                Object.defineProperty(window.navigator, 'standalone', {
                    get: () => true
                });
            """)

            page = context.new_page()

            def navigate_to_points():
                debug_log("正在打开主页 https://www.iios.fun/ ...")
                page.goto('https://www.iios.fun/', wait_until='domcontentloaded')
                page.wait_for_timeout(1000)

                debug_log("正在跳转至签到页面 https://www.iios.fun/#/points ...")
                page.goto("https://www.iios.fun/#/points", wait_until='domcontentloaded')

            try:
                navigate_to_points()
                page.wait_for_selector("text=每日签到", timeout=10000)

                btn_sign_in = page.locator(".fPDpFDzb", has_text="立即签到")
                text_completed = page.get_by_text("已完成")

                if not btn_sign_in.is_visible() or text_completed.is_visible():
                    logger.info("【PGRJZ】检测到网页当前已显示『已完成/已签到』，无需重复签到。")
                else:
                    logger.info("【PGRJZ】检测到未签到，正在触发点击【立即签到】...")

                    btn_sign_in.scroll_into_view_if_needed()
                    page.wait_for_timeout(500)

                    try:
                        btn_sign_in.tap(force=True, timeout=2000)
                    except Exception:
                        pass

                    btn_sign_in.evaluate("el => el.click()")

                    debug_log("已触发点击，停顿 3 秒供页面响应...")
                    page.wait_for_timeout(3000)

                    debug_log("重新载入页面确认后台签到状态...")
                    navigate_to_points()
                    page.wait_for_selector("text=每日签到", timeout=10000)

                    btn_sign_in_re = page.locator(".fPDpFDzb", has_text="立即签到")
                    if not btn_sign_in_re.is_visible() or page.get_by_text("已完成").is_visible():
                        logger.success("【PGRJZ】签到成功！界面已更新为『已完成』状态。")
                    else:
                        logger.warning("【PGRJZ】未检测到状态更新，请检查登录 Cookie 是否有效或是否有弹窗拦截。")
                        push_markdown_msg(
                            "PGRJZ 签到状态未更新",
                            "点击签到后未检测到『已完成』状态，请检查 Cookie 是否过期。",
                            level="warning",
                        )

                debug_log("处理完成，保持界面 5 秒后自动退出...")
                page.wait_for_timeout(5000)

            finally:
                browser.close()

        return True

    except Exception as e:
        logger.exception(f"【错误】PGRJZ 签到任务执行异常: {e}")
        push_markdown_msg(
            "PGRJZ 签到异常",
            f"执行自动签到任务时发生异常: `{e}`",
            level="error",
            exc=e,
        )
        return False


if __name__ == '__main__':
    # 当直接运行当前脚本时，设置 headless=False 显示界面
    result = run(headless=False)
    print(f"执行结果: {result}")
