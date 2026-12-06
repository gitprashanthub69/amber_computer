"""Generate README hero screenshots of the Swiss Amber Cockpit UI (optional Playwright dependency).

Usage:
  python scripts/make_screenshots.py

Skips cleanly with exit code 0 when Playwright or its Chromium binary is unavailable (e.g. minimal CI).
"""
import contextlib
import http.server
import os
import shutil
import sys
import tempfile
import threading

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)


def main() -> int:
    try:
        from playwright.sync_api import sync_playwright
    except ImportError:
        print("Playwright not installed (optional dependency); skipping screenshot generation.")
        return 0

    from amber import dataset, ui
    from amber.demo import run_demo

    out_dir = os.path.join(ROOT, "docs", "img")
    os.makedirs(out_dir, exist_ok=True)

    tmp_root = tempfile.mkdtemp(prefix="amber_shot_")
    ws_dir = os.path.join(tmp_root, "workspace")
    demo_out = os.path.join(tmp_root, "outputs")
    prev_work = os.environ.get("AMBER_WORK")
    server = None
    try:
        os.environ["AMBER_WORK"] = ws_dir
        with contextlib.redirect_stdout(open(os.devnull, "w", encoding="utf-8")):
            run_demo(planner="offline", out_dir=demo_out)

        handler = ui.make_cockpit_handler(approver="pm@projectalpha.local")
        server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), handler)
        port = server.server_address[1]
        threading.Thread(target=server.serve_forever, daemon=True).start()
        base_url = f"http://127.0.0.1:{port}/"

        with sync_playwright() as p:
            try:
                browser = p.chromium.launch(headless=True)
            except Exception as exc:
                print(f"Playwright Chromium unavailable ({exc}); skipping screenshot generation.")
                return 0
            page = browser.new_page(viewport={"width": 1440, "height": 900}, device_scale_factor=1)
            page.goto(base_url, wait_until="networkidle")
            page.wait_for_selector("#jobs-list .job-item")

            # 1) Job #1 multi-day brief + highlighted table provenance
            job1 = page.locator("#jobs-list .job-item", has_text="#1").first
            job1.click()
            page.wait_for_selector("#main-stage button.cite-btn[data-cite^='submittals.csv:row']")
            page.locator("#main-stage button.cite-btn[data-cite^='submittals.csv:row']").first.click()
            page.wait_for_selector("#inspector tr.hl")
            page.wait_for_timeout(150)
            brief_path = os.path.join(out_dir, "cockpit_brief.png")
            page.screenshot(path=brief_path, full_page=False)

            # 2) Job #3 Track 1.2 conflicts + Voltera Q-01 PDF Page 2 inspector
            job3 = page.locator("#jobs-list .job-item", has_text="#3").first
            job3.click()
            page.wait_for_selector("#main-stage", timeout=5000)
            page.wait_for_function(
                "() => document.getElementById('main-stage').innerText.includes('PKG-SG480')"
            )
            page.locator("#docs-list .doc-item[data-cite^='Q-01_Voltera_Switchgear_Co_Quote.pdf']").first.click()
            page.wait_for_selector("#inspector button[data-cite='Q-01_Voltera_Switchgear_Co_Quote.pdf:page 2']")
            page.locator("#inspector button[data-cite='Q-01_Voltera_Switchgear_Co_Quote.pdf:page 2']").click()
            page.wait_for_function(
                "() => document.getElementById('inspector').innerText.includes('Page 2 of 2')"
            )
            page.wait_for_timeout(150)
            pdf_path = os.path.join(out_dir, "cockpit_pdf_inspector.png")
            page.screenshot(path=pdf_path, full_page=False)
            browser.close()

        print(f"Saved {brief_path} and {pdf_path}")
        return 0
    finally:
        if server is not None:
            server.shutdown()
            server.server_close()
        if prev_work is None:
            os.environ.pop("AMBER_WORK", None)
        else:
            os.environ["AMBER_WORK"] = prev_work
        shutil.rmtree(tmp_root, ignore_errors=True)
        shutil.rmtree(os.path.dirname(dataset.ground_truth_path(ws_dir)), ignore_errors=True)


if __name__ == "__main__":
    raise SystemExit(main())
