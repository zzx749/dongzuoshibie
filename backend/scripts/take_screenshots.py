"""用 Playwright + 本机 Edge 截取系统界面截图 → docs/screenshots/（文档用）。

前置：后端 8000、前端 5173 已启动。
用法：../.venv/Scripts/python.exe scripts/take_screenshots.py
"""
import time
from pathlib import Path

from playwright.sync_api import sync_playwright

BASE = "http://127.0.0.1:5173"
OUT = Path(__file__).resolve().parents[2] / "docs" / "screenshots"
OUT.mkdir(parents=True, exist_ok=True)
W, H = 1440, 900


def shot(page, name):
    page.wait_for_timeout(600)
    path = OUT / name
    page.screenshot(path=str(path), full_page=False)
    print("saved", name)


def select_option(page, text_substr):
    """点击页面第一个 el-select 并选择包含指定文本的选项。"""
    page.locator(".el-select").first.click()
    page.wait_for_timeout(400)
    opt = page.locator(".el-select-dropdown__item", has_text=text_substr).first
    opt.wait_for(state="visible", timeout=5000)
    opt.click()
    page.wait_for_timeout(1200)


def main():
    with sync_playwright() as p:
        browser = p.chromium.launch(channel="msedge", headless=True)
        ctx = browser.new_context(viewport={"width": W, "height": H}, device_scale_factor=1)
        page = ctx.new_page()
        page.on("dialog", lambda d: d.accept())

        # 1 视频管理
        page.goto(f"{BASE}/videos", wait_until="networkidle")
        page.wait_for_timeout(1200)
        shot(page, "01-video-manage.png")

        # 2 人员档案
        page.goto(f"{BASE}/persons", wait_until="networkidle")
        page.wait_for_timeout(1000)
        shot(page, "02-persons.png")

        # 3 照护工单
        page.goto(f"{BASE}/orders", wait_until="networkidle")
        page.wait_for_timeout(1000)
        shot(page, "03-care-orders.png")
        # 3b 工单「更多」菜单（已关联视频、待检测的工单：关联视频/去检测分析/取消工单）
        try:
            import re

            row = page.locator("tr.el-table__row").filter(
                has=page.locator("td").filter(has_text=re.compile(r"^66$"))
            )
            if row.count() == 0:
                row = page.locator("tr.el-table__row").first
            row.get_by_role("button", name="更多").click()
            page.wait_for_timeout(400)
            shot(page, "03b-order-actions.png")
            page.keyboard.press("Escape")
            page.wait_for_timeout(300)
        except Exception as exc:  # noqa: BLE001
            print("order actions warn:", str(exc)[:120])

        # 4 视频检测（选 sintel → 开始检测 → 等完成 → 叠加检测框）
        page.goto(f"{BASE}/detect", wait_until="networkidle")
        page.wait_for_timeout(1500)
        try:
            select_option(page, "sintel")
            page.get_by_role("button", name="开始检测").click()
            page.wait_for_timeout(1200)
            shot(page, "04-video-detect-running.png")
            page.wait_for_selector("text=检测完成", timeout=60000)
            page.get_by_role("button", name="叠加检测框").click()
            page.wait_for_timeout(500)
            page.wait_for_function("document.querySelector('video') && document.querySelector('video').readyState >= 1", timeout=10000)
            page.evaluate("document.querySelector('video').currentTime = 6.0")
            page.wait_for_timeout(1500)
            page.locator("video").first.scroll_into_view_if_needed()
            page.wait_for_timeout(500)
            shot(page, "05-video-detect-result.png")
        except Exception as exc:  # noqa: BLE001
            print("detect page warn:", str(exc)[:120])
            shot(page, "04-video-detect.png")

        # 6 摄像头监测（设备列表与操作按钮，不启动实时预览）
        page.goto(f"{BASE}/cameras", wait_until="networkidle")
        page.wait_for_timeout(2500)
        shot(page, "06-camera-monitor.png")
        # 6b 录制中状态（仅截设备卡片，避免出现摄像头画面）
        try:
            page.get_by_role("button", name="开始录制").click()
            page.wait_for_selector(".record-status", timeout=10000)
            page.wait_for_timeout(2200)
            page.locator(".el-card").first.screenshot(path=str(OUT / "06b-camera-recording.png"))
            print("saved 06b-camera-recording.png")
            # 6c 停止录制并保存 → 视频入库提示
            page.get_by_role("button", name="停止录制并保存").click()
            page.wait_for_selector("text=录制已保存", timeout=30000)
            page.wait_for_timeout(600)
            shot(page, "06c-camera-record-saved.png")
        except Exception as exc:  # noqa: BLE001
            print("camera record warn:", str(exc)[:120])
            try:
                page.get_by_role("button", name="停止录制并保存").click(timeout=2000)
            except Exception:  # noqa: BLE001
                pass

        # 7 摄像头检测（设备列表）
        page.goto(f"{BASE}/camera-detect", wait_until="networkidle")
        page.wait_for_timeout(2500)
        shot(page, "07-camera-detect.png")

        # 8 身份绑定（选 ORDER-V7-001）
        page.goto(f"{BASE}/binding", wait_until="networkidle")
        page.wait_for_timeout(1000)
        try:
            select_option(page, "ORDER-V7-001")
            page.wait_for_timeout(2000)
            shot(page, "08-identity-binding.png")
        except Exception as exc:  # noqa: BLE001
            print("binding warn:", str(exc)[:120])
            shot(page, "08-identity-binding.png")

        # 9 交互状态分析（选 ORDER-V7-001）
        page.goto(f"{BASE}/interactions", wait_until="networkidle")
        page.wait_for_timeout(1000)
        try:
            select_option(page, "ORDER-V7-001")
            page.wait_for_timeout(2000)
            page.wait_for_function("document.querySelector('video') && document.querySelector('video').readyState >= 1", timeout=10000)
            page.evaluate("document.querySelector('video').currentTime = 58.3")  # 帧1749: CONTACT
            page.wait_for_timeout(1500)
            shot(page, "09-interaction-analysis.png")
            page.locator(".block-title", has_text="状态时间轴").first.scroll_into_view_if_needed()
            page.wait_for_timeout(600)
            shot(page, "09b-interaction-timeline.png")
        except Exception as exc:  # noqa: BLE001
            print("interaction warn:", str(exc)[:120])
            shot(page, "09-interaction-analysis.png")

        # 10 姿态与动作分析（选 ORDER-V7-001）
        page.goto(f"{BASE}/pose", wait_until="networkidle")
        page.wait_for_timeout(1000)
        try:
            select_option(page, "ORDER-V7-001")
            page.wait_for_timeout(2500)
            page.wait_for_function("document.querySelector('video') && document.querySelector('video').readyState >= 1", timeout=10000)
            page.evaluate("document.querySelector('video').currentTime = 1.0")
            page.wait_for_timeout(1500)
            page.locator("video").first.scroll_into_view_if_needed()
            page.wait_for_timeout(500)
            shot(page, "10-pose-action-analysis.png")
            page.locator(".block-title", has_text="低质帧处理").first.scroll_into_view_if_needed()
            page.wait_for_timeout(600)
            shot(page, "10b-pose-quality-action.png")
        except Exception as exc:  # noqa: BLE001
            print("pose warn:", str(exc)[:120])
            shot(page, "10-pose-action-analysis.png")

        # 11 接口文档
        try:
            page.goto("http://127.0.0.1:8000/docs", wait_until="networkidle")
            page.wait_for_timeout(2000)
            shot(page, "11-api-docs.png")
        except Exception as exc:  # noqa: BLE001
            print("docs warn:", str(exc)[:120])

        browser.close()


if __name__ == "__main__":
    main()
