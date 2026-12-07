"""End-to-end Playwright test driving the real Swiss Amber Cockpit on a free port (optional in minimal CI)."""
import http.server
import threading

import pytest

from amber import config, state, ui


@pytest.mark.slow
def test_cockpit_e2e_workflow_citations_gate_whatif_export_and_reload(ws):
    pw_sync = pytest.importorskip("playwright.sync_api")
    with pw_sync.sync_playwright() as p:
        try:
            browser = p.chromium.launch(headless=True)
        except Exception as exc:  # pragma: no cover - clean skip when Chromium binary is absent
            pytest.skip(f"Playwright Chromium unavailable: {exc}")

        handler = ui.make_cockpit_handler(approver="pm-e2e@projectalpha.local")
        server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), handler)
        port = server.server_address[1]
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        base_url = f"http://127.0.0.1:{port}/"

        try:
            page = browser.new_page(viewport={"width": 1440, "height": 900})
            page.goto(base_url, wait_until="networkidle")
            assert "Amber Computer" in page.title()

            # 1) Select offline planner, pick quick job preset, and click Run Job
            page.select_option("#planner-sel", "offline")
            page.locator("button.preset-btn", has_text="Chase late submittals").click()
            assert "Chase every submittal" in page.input_value("#goal-input")
            with page.expect_response(lambda r: "/api/job" in r.url and r.status == 200):
                page.click("#run-btn")
            page.wait_for_selector("#jobs-list .job-item")
            page.wait_for_function("() => document.getElementById('pend-cnt').textContent.trim() === '9'")
            page.wait_for_function("() => document.getElementById('main-stage').innerText.includes('VERIFIED')")
            assert "VERIFIED" in page.inner_text("#main-stage")
            assert "Audit chain: intact" in page.inner_text("#hud-chain")

            # 2) Open CSV row citation and confirm highlighted row in provenance inspector
            page.wait_for_selector("#main-stage button.cite-btn[data-cite^='submittals.csv:row']")
            page.locator("#main-stage button.cite-btn[data-cite^='submittals.csv:row']").first.click()
            page.wait_for_selector("#inspector tr.hl")
            inspector_csv = page.inner_text("#inspector")
            assert "submittals.csv" in inspector_csv and "SUB-" in inspector_csv

            # 3) Open PDF document and navigate to Page 2 in inspector
            page.locator("#docs-list .doc-item[data-cite^='Q-01_Voltera_Switchgear_Co_Quote.pdf']").first.click()
            page.wait_for_selector("#inspector button[data-cite='Q-01_Voltera_Switchgear_Co_Quote.pdf:page 2']")
            page.locator("#inspector button[data-cite='Q-01_Voltera_Switchgear_Co_Quote.pdf:page 2']").click()
            page.wait_for_function("() => document.getElementById('inspector').innerText.includes('Page 2 of 2')")
            inspector_pdf = page.inner_text("#inspector")
            assert "42 kAIC" in inspector_pdf and "NEMA 1" in inspector_pdf

            # 4) Approve first draft with comment -> exported .eml appears, pending 9 -> 8
            first_card = page.locator("#pending-list .card").first
            first_card.locator("input[id^='cmt-']").fill("PM approved E2E test")
            with page.expect_response(lambda r: "/api/job" in r.url and r.status == 200):
                first_card.locator("button.approve").click()
            page.wait_for_function(
                "() => document.getElementById('hud-sent').innerText.includes('Emails sent: 1 | duplicates: 0')"
            )
            page.wait_for_function("() => document.getElementById('pend-cnt').textContent.trim() === '8'")
            assert ".eml" in page.inner_text("#outbox-list")

            # 5) Reject next draft with comment -> sent stays 1, pending 8 -> 7
            next_card = page.locator("#pending-list .card").first
            next_card.locator("input[id^='cmt-']").fill("PM rejected E2E phone follow-up")
            with page.expect_response(lambda r: "/api/job" in r.url and r.status == 200):
                next_card.locator("button.reject").click()
            page.wait_for_function("() => document.getElementById('pend-cnt').textContent.trim() === '7'")
            assert "Emails sent: 1 | duplicates: 0" in page.inner_text("#hud-sent")

            # 6) Check Audit Trail tab reflects both human decisions
            page.locator("button.tab[data-tab='log']").click()
            page.wait_for_function(
                "() => { const t = document.getElementById('main-stage').innerText; "
                "return t.includes('PM approved E2E test') && t.includes('PM rejected E2E phone follow-up'); }"
            )
            audit_text = page.inner_text("#main-stage")
            assert "PM approved E2E test" in audit_text
            assert "PM rejected E2E phone follow-up" in audit_text

            # 7) Run What-If simulator (slip SUB-004 by +10 days) and verify impact table renders
            page.fill("#wi-sub", "SUB-004")
            page.fill("#wi-slip", "10")
            page.locator("button", has_text="Simulate What-If").click()
            page.wait_for_function(
                "() => document.getElementById('inspector').innerText.includes('What-If Schedule Simulation')"
            )
            wi_text = page.inner_text("#inspector")
            assert "SUB-004" in wi_text and "consumes_float" in wi_text and "NEW AMBER" in wi_text

            # 8) Export brief and assert exported HTML popup contains verified brief content
            with page.expect_popup() as popup_info:
                page.click("#export-brief-btn")
            popup = popup_info.value
            popup.wait_for_load_state("domcontentloaded")
            brief_body = popup.inner_text("body")
            assert "Amber Brief -- Job #1" in brief_body and "VERIFIED" in brief_body and "Audit chain: intact" in brief_body
            popup.close()

            # 9) Reload browser page and verify SQLite state, outbox, decisions, and intact audit chain persisted
            with page.expect_response(lambda r: "/api/job" in r.url and r.status == 200):
                page.reload(wait_until="networkidle")
            page.wait_for_selector("#jobs-list .job-item")
            page.wait_for_function("() => document.getElementById('main-stage').innerText.includes('VERIFIED')")
            assert "Emails sent: 1 | duplicates: 0" in page.inner_text("#hud-sent")
            assert page.inner_text("#pend-cnt").strip() == "7"
            assert "Audit chain: intact" in page.inner_text("#hud-chain")
            assert ".eml" in page.inner_text("#outbox-list")
            page.locator("button.tab[data-tab='log']").click()
            page.wait_for_function(
                "() => { const t = document.getElementById('main-stage').innerText; "
                "return t.includes('PM approved E2E test') && t.includes('PM rejected E2E phone follow-up'); }"
            )
            reloaded_log = page.inner_text("#main-stage")
            assert "PM approved E2E test" in reloaded_log
            assert "PM rejected E2E phone follow-up" in reloaded_log

            chain = state.verify_action_chain(work_dir=config.work())
            assert chain["ok"] is True
        finally:
            browser.close()
            server.shutdown()
            server.server_close()
