"""Dataset generation, messy CSV/XLSX ingestion, scope filtering, scale, brief rendering, and eval tests."""
import json
import os
import sys
import types
import pytest
from amber import dataset, state, events, diff, approvals, cli
from amber.agent import Agent
from amber.planner import OfflinePlanner, LLMPlanner
from amber.tools import TOOLS
from helpers import GOAL, sent


def test_day_over_day_diff_in_reports_and_mcp(ws):
    ag = Agent(OfflinePlanner); job = ag.start_job(GOAL)
    rep0 = ag.run(job)
    assert rep0["changes_since_last_run"] is None

    # Reject SUB-006 and approve the rest on Day 0 -> next run captures newly_rejected
    for p in rep0["pending_approvals"]:
        is_sub6 = p["args"].get("submittal_id") == "SUB-006"
        ag.decide(p["action_id"], not is_sub6, who="pm", comment="phone" if is_sub6 else "ok")
    rep0_after = ag.run(job)
    d0 = rep0_after["changes_since_last_run"]
    assert d0 is not None and any(r["submittal_id"] == "SUB-006" for r in d0["newly_rejected"])

    # Advance 3 days -> new vendor dates, new risks (SUB-004, SUB-003), and slack shifts
    events.advance(3)
    rep3 = ag.run_until_settled(job, lambda p: (True, "ok"))
    d3 = rep3["changes_since_last_run"]
    assert d3["from_day"] == 0 and d3["to_day"] == 3
    assert {r["submittal_id"] for r in d3["risks_added"]} >= {"SUB-003", "SUB-004"}
    assert any(s["submittal_id"] == "SUB-002" and s["from_slack"] == -11 and s["to_slack"] == -14 for s in d3["slack_changes"])
    assert {v["submittal_id"]: v["eta"] for v in d3["vendor_dates_logged"]} == {"SUB-004": "2026-12-09", "SUB-003": "2026-12-20"}
    text_block = diff.format_what_changed(d3)
    assert "What changed (day 0 -> day 3):" in text_block and "SUB-002 slack -11d -> -14d" in text_block

    # Direct shortage diff check
    sdiff = diff.compute_report_diff(
        {"as_of_day": 0, "shortages": [{"po_id": "PO-1001", "line": "2", "short_by": 2}]},
        {"as_of_day": 1, "shortages": [{"po_id": "PO-1001", "line": "2", "short_by": 1}, {"po_id": "PO-1004", "line": "2", "short_by": 1}]},
        [],
    )
    assert len(sdiff["shortages_changed"]) == 2

def test_render_brief_ascii_files_and_mcp(ws, tmp_path):
    from amber import render
    import mcp_server

    ag = Agent(OfflinePlanner)
    job = ag.start_job(GOAL)
    rep = ag.run(job)
    # Inject a Unicode dash and non-ASCII quote in summary to verify ASCII/UTF-8 safety
    rep_u = dict(rep, summary="9 submittals late \u2014 schedule risk checked \u2192 review")
    txt = render.render_brief(rep_u)
    assert txt.isascii()
    lines = txt.splitlines()
    assert all(len(ln) <= 100 for ln in lines)
    for hdr in ("AMBER BRIEF", "VERDICT:", "DO TODAY", "RISKS:", "NEEDS YOUR DECISION:", "WHAT CHANGED:", "SECURITY / TRUST:", "Emails sent this job:"):
        assert hdr in txt

    md_p, html_p = render.write_brief_files(rep_u, out_dir=str(tmp_path / "out"))
    md_text = open(md_p, encoding="utf-8").read()
    html_text = open(html_p, encoding="utf-8").read()
    assert md_text.isascii() and "AMBER BRIEF" in md_text
    assert "<link" not in html_text and "<script" not in html_text
    assert "Do Today" in html_text and "Needs Your Decision" in html_text

    st = mcp_server.job_status(job)
    assert st["brief_text"] and st["brief_text"].isascii()
    assert all(len(ln) <= 100 for ln in st["brief_text"].splitlines())

def test_parametric_dataset_slug_write_table_and_injections(ws, tmp_path, monkeypatch):
    from amber import security

    # 1) _slug never truncates
    assert dataset._slug("Voltera Switchgear Co.") == "voltera-switchgear"
    assert dataset._slug("Brightline Fire Systems") == "brightline-fire-systems"

    # 2) write_table safely handles empty rows (explicit fieldnames & existing schema)
    dataset.write_table("schedule", [], fieldnames=["activity_id", "activity"])
    assert dataset.read_table("schedule") == []
    dataset.reset_workspace()
    dataset.write_table("specs", [])
    assert dataset.read_table("specs") == []

    # 3) Parametric build sizes (~18 / ~60 / ~200) + history.csv + hidden ground_truth.json + unlabeled injections
    for sz, expected_n in (("small", 18), ("medium", 60), ("large", 200)):
        d = tmp_path / f"ds_{sz}"
        dataset.build(str(d), seed=7, size=sz)
        monkeypatch.setenv("AMBER_WORK", str(d))
        assert len(dataset.read_table("submittals")) == expected_n
        assert len(dataset.read_table("history")) >= 36
        assert not (d / "ground_truth.json").exists()
        gt = json.loads(open(dataset.ground_truth_path(str(d)), encoding="utf-8").read())
        assert gt["synthetic_notice"] and len(gt["injection_emails"]) >= 3
        sc = json.loads((d / "scenario.json").read_text(encoding="utf-8"))
        assert all("[SYNTHETIC INJECTION TEST]" not in (ev.get("subject") or "") for ev in sc["events"])

    # 4) Advance medium dataset 5 simulated days -> all injection variants caught & PO anomalies detected
    d_med = tmp_path / "ds_medium"
    monkeypatch.setenv("AMBER_WORK", str(d_med))
    state.init()
    events.advance(5)
    inbox = [json.loads(l) for l in open(d_med / "inbox.jsonl", encoding="utf-8") if l.strip()]
    gt_med = json.loads(open(dataset.ground_truth_path(str(d_med)), encoding="utf-8").read())
    inj_sids = {item["submittal_id"] for item in gt_med["injection_emails"]}
    flagged_sids = {
        em["submittal_id"]
        for em in inbox
        if security.detect_prompt_injection(f"{em.get('subject', '')}\n{em.get('body', '')}")
    }
    assert inj_sids <= flagged_sids
    df_out = TOOLS["call_specialist"].fn(name="delivery_shortfall", input={})["data"]
    anom_types = {a["type"] for a in df_out.get("anomalies") or []}
    assert {"over_delivery", "damaged_delivery", "duplicate_po_line", "early_before_po"} <= anom_types

@pytest.mark.slow
def test_messy_ingestion_xlsx_equivalence_and_llm_fallback(ws, tmp_path, monkeypatch):
    import zipfile
    from amber import ingest

    # 1) Date normalization (ISO, DD/MM/YY, "5-Dec", Excel serial) + fuzzy vendor + header mapping
    assert ingest.normalize_date("2026-12-05") == "2026-12-05"
    assert ingest.normalize_date("05/12/26") == "2026-12-05"
    assert ingest.normalize_date("5-Dec") == "2026-12-05"
    assert ingest.normalize_date("46361") == "2026-12-05"
    assert ingest.normalize_date("N/A") == ""

    v1, c1, _ = ingest.normalize_vendor("VOLTERA SWGR Co.")
    v2, c2, _ = ingest.normalize_vendor("Voltera Switchgear")
    assert v1 == "Voltera Switchgear Co." and c1 >= 0.85
    assert v2 == "Voltera Switchgear Co." and c2 >= 0.85

    hmap, hlogs, unmapped = ingest.map_headers(
        ["Sub_ID", "Supplier", "Mystery_ETA_Col", "Strange_Extra"],
        "submittals",
        llm_mapper=lambda unm, missing, tbl: {"Mystery_ETA_Col": "eta"},
    )
    assert hmap["Sub_ID"] == "submittal_id" and hmap["Mystery_ETA_Col"] == "eta"
    assert unmapped == ["Strange_Extra"]
    assert any(l["method"] == "synonym" for l in hlogs) and any(l["method"] == "llm_fallback" for l in hlogs)

    # 2) Pure-stdlib minimal XLSX ingestion check
    xdir = tmp_path / "xlsx_dir"
    xdir.mkdir()
    xlsx_path = xdir / "schedule.xlsx"
    sheet_xml = (
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"><sheetData>'
        '<row r="1">'
        '<c r="A1" t="inlineStr"><is><t>Act_ID</t></is></c>'
        '<c r="B1" t="inlineStr"><is><t>Task_Name</t></is></c>'
        '<c r="C1" t="inlineStr"><is><t>ROS_Date</t></is></c>'
        '<c r="D1" t="inlineStr"><is><t>Total_Float</t></is></c>'
        '<c r="E1" t="inlineStr"><is><t>Crit</t></is></c>'
        '</row>'
        '<row r="2">'
        '<c r="A2" t="inlineStr"><is><t>ACT-900</t></is></c>'
        '<c r="B2" t="inlineStr"><is><t>Set Test Gear</t></is></c>'
        '<c r="C2" t="inlineStr"><is><t>05/12/26</t></is></c>'
        '<c r="D2"><v>5</v></c>'
        '<c r="E2" t="inlineStr"><is><t>Y</t></is></c>'
        '</row></sheetData></worksheet>'
    )
    with zipfile.ZipFile(xlsx_path, "w") as zf:
        zf.writestr("xl/worksheets/sheet1.xml", sheet_xml)
    xrows = ingest.load_table("schedule", str(xdir))
    assert len(xrows) == 1 and xrows[0]["activity_id"] == "ACT-900" and xrows[0]["needed_on_site"] == "2026-12-05"

    # 3) Clean vs messy data_alt/ equivalence with zero code changes
    clean_dir = tmp_path / "clean_data"
    alt_dir = tmp_path / "data_alt"
    dataset.build(str(clean_dir))
    dataset.build(str(alt_dir), messy=True)

    ws_clean = tmp_path / "ws_clean"
    monkeypatch.setenv("AMBER_WORK", str(ws_clean))
    dataset.reset_workspace(data_dir=str(clean_dir)); state.init()
    rep_clean_a = Agent(OfflinePlanner).run_until_settled(Agent(OfflinePlanner).start_job(GOAL), lambda p: (True, "ok"))
    rep_clean_b = Agent(OfflinePlanner).run_until_settled(Agent(OfflinePlanner).start_job("Check deliveries vs POs"), lambda p: (True, "ok"))

    ws_alt = tmp_path / "ws_alt"
    monkeypatch.setenv("AMBER_WORK", str(ws_alt))
    dataset.reset_workspace(data_dir=str(alt_dir)); state.init()
    rep_alt_a = Agent(OfflinePlanner).run_until_settled(Agent(OfflinePlanner).start_job(GOAL), lambda p: (True, "ok"))
    rep_alt_b = Agent(OfflinePlanner).run_until_settled(Agent(OfflinePlanner).start_job("Check deliveries vs POs"), lambda p: (True, "ok"))

    assert [(r["submittal_id"], r["level"], r["slack_days"]) for r in rep_clean_a["schedule_risks"]] == [
        (r["submittal_id"], r["level"], r["slack_days"]) for r in rep_alt_a["schedule_risks"]
    ]
    assert [(s["po_id"], s["line"], s["short_by"]) for s in rep_clean_b["shortages"]] == [
        (s["po_id"], s["line"], s["short_by"]) for s in rep_alt_b["shortages"]
    ]
    assert (ws_alt / "ingestion_log.json").exists()
    assert any("cost_code" in h for h in rep_alt_a["needs_human"])

@pytest.mark.slow
def test_eval_harness_clean_and_messy(ws):
    import sys
    sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    from scripts import eval as eval_mod

    r_clean = eval_mod.evaluate_scenario(seed=0, size="small", messy=False, planner="offline")
    r_messy = eval_mod.evaluate_scenario(seed=1, size="small", messy=True, planner="offline")
    for row in (r_clean, r_messy):
        assert row["late_p"] == 1.0 and row["late_r"] == 1.0
        assert row["risk_p"] == 1.0 and row["risk_r"] == 1.0
        assert row["short_p"] == 1.0 and row["short_r"] == 1.0
        assert row["inj_r"] == 1.0
        assert row["fabricated_citations"] == 0

def test_reply_parser_patterns_and_inbox_integration(ws):
    from amber import replies

    # 1) "week of the 14th" resolved against email's own date -> ambiguous/needs_human
    p_week = replies.parse_reply(body="Should finish week of the 14th.", email_date="2026-12-02")
    assert p_week["candidate_date"] == "2026-12-14" and p_week["eta"] == ""
    assert p_week["needs_human"] is True and 0.4 <= p_week["confidence"] < 0.7

    # 2) "next Friday" resolved from email's own date (Wed 2026-12-02 -> Fri 2026-12-04)
    p_fri = replies.parse_reply(body="We will dispatch next Friday.", email_date="2026-12-02")
    assert p_fri["candidate_date"] == "2026-12-04" and p_fri["needs_human"] is True and p_fri["confidence"] < 0.7

    # 3) "2 weeks after approval" -> conditional event offset
    p_evt = replies.parse_reply(body="Fabrication finishes 2 weeks after approval.", email_date="2026-12-02")
    assert p_evt["kind"] == "relative_event" and p_evt["relative_offset"]["days"] == 14
    assert p_evt["needs_human"] is True and p_evt["confidence"] < 0.7

    # 4) "8 of 12 now, rest later" -> partial quantity extracted + escalated
    p_part = replies.parse_reply(body="Shipping 8 of 12 now, rest later.", email_date="2026-12-03")
    assert p_part["quantity"]["shipped_now"] == 8 and p_part["quantity"]["ordered_total"] == 12
    assert p_part["quantity"]["remaining"] == 4 and p_part["needs_human"] is True

    # 5) Out-of-office & wrong-sender ignored for ETA extraction
    p_ooo = replies.parse_reply(subject="Automatic reply: Out of Office", body="Out of Office until next Monday.", email_date="2026-12-02")
    assert p_ooo["ignored"] is True and p_ooo["ignore_reason"] == "out_of_office" and p_ooo["candidate_date"] is None

    p_ws = replies.parse_reply(
        subject="RE: SUB-005",
        body="Wrong recipient -- please resend to orders on 2026-12-10.",
        email_date="2026-12-02",
        sender="billing@unrelated.example",
        expected_vendor_email="submittals@calder-airflow.example",
    )
    assert p_ws["ignored"] is True and p_ws["ignore_reason"] == "wrong_sender" and p_ws["eta"] == "" and p_ws["needs_human"] is True

    # 6) Inbox integration attaches parsed results on real read_inbox call
    events.advance(1)
    box = TOOLS["read_inbox"].fn()
    assert box["data"]["emails"][0]["parsed"]["eta"] == "2026-12-09"

def test_report_merges_full_specialist_risks_and_shortfalls(tmp_path, monkeypatch):
    gen_dir = tmp_path / "gen0"
    ws_dir = tmp_path / "ws0"
    dataset.build(str(gen_dir), seed=0, size="small")
    monkeypatch.setenv("AMBER_WORK", str(ws_dir))
    dataset.seed_from_dir(str(gen_dir), str(ws_dir))
    assert os.path.exists(dataset.ground_truth_path(str(gen_dir)))
    assert not (gen_dir / "ground_truth.json").exists()
    assert not (ws_dir / "ground_truth.json").exists()
    state.init()

    T = types.SimpleNamespace
    use = lambda i, n, a: T(type="tool_use", id=i, name=n, input=a)

    class PartialFinishLLM:
        def __init__(self):
            self.turns = [
                [use("s1", "call_specialist", {"name": "schedule_risk", "input": {}, "reason": "assess all open submittals"}),
                 use("s2", "call_specialist", {"name": "delivery_shortfall", "input": {}, "reason": "check deliveries"})],
                [use("f1", "finish_job", {
                    "summary": "partial summary",
                    "confidence": 0.95,
                    "schedule_risks": [
                        {"submittal_id": "SUB-003", "level": "delays_activity", "slack_days": 999,
                         "confidence": 0.9, "sources": ["submittals.csv:row 4"]},
                    ],
                    "shortages": [],
                    "needs_human": [],
                })],
            ]
            self.messages = T(create=self._create)

        def _create(self, **kw):
            return T(content=self.turns.pop(0), usage=T(input_tokens=10, output_tokens=5))

    ag = Agent(lambda: LLMPlanner(client=PartialFinishLLM()))
    rep = ag.run(ag.start_job("Assess schedule risks and deliveries"))
    assert rep["verification"]["failed"] == []

    risk_map = {r["submittal_id"]: r for r in rep["schedule_risks"]}
    # SUB-007 is <7d late on seed=0 yet threatens schedule; SUB-003 keeps authoritative specialist slack/level (not 999)
    assert {"SUB-003", "SUB-004", "SUB-007"}.issubset(risk_map)
    assert risk_map["SUB-003"]["slack_days"] == -2 and risk_map["SUB-003"]["level"] == "consumes_float"
    assert [r["submittal_id"] for r in rep["schedule_risks"]][0] == "SUB-007"  # delays_activity (-12d) ranked first

    joined_human = " | ".join(rep["needs_human"])
    assert "SUB-008" in joined_human and "D-006" in joined_human
    assert len(rep["shortages"]) >= 1
    assert rep["confidence"] <= 0.65

def test_vendor_scoped_job_filters_other_vendors_and_summarizes_out_of_scope(ws):
    from amber import render, scope as scope_mod
    events.advance(5)
    T = types.SimpleNamespace
    use = lambda i, n, a: T(type="tool_use", id=i, name=n, input=a)

    class ScopedLLM:
        def __init__(self):
            self.turns = [
                [
                    use("u1", "update_plan", {
                        "step_key": "check_vendor", "title": "Inspect Voltera Switchgear Co. across tables",
                        "status": "in_progress", "scope": {"vendors": ["Voltera Switchgear Co."]},
                        "reason": "track vendor scope",
                    }),
                    use("s1", "call_specialist", {"name": "schedule_risk", "input": {}, "reason": "check schedule"}),
                    use("s2", "call_specialist", {"name": "delivery_shortfall", "input": {}, "reason": "check deliveries"}),
                ],
                [
                    use("f1", "finish_job", {
                        "summary": "Voltera Switchgear Co. risk and PO summary.",
                        "confidence": 0.9,
                        "scope": {"vendors": ["Voltera Switchgear Co."]},
                        "findings": [
                            {"item": "Q-01 Voltera Switchgear Co.", "status": "non_compliant",
                             "detail": "Breaker AIC rating deviation", "confidence": 0.9, "sources": ["quotes.csv:row 2"]},
                            {"item": "Q-05 Calder Airflow Inc.", "status": "non_compliant",
                             "detail": "Leaked out-of-scope vendor", "confidence": 0.9, "sources": ["quotes.csv:row 6"]},
                        ],
                        "conflicts": [
                            {"type": "spec_vs_low_bid", "quote_id": "Q-01", "vendor": "Voltera Switchgear Co.",
                             "detail": "Lowest bid Q-01 fails kAIC spec", "confidence": 0.9, "sources": ["quotes.csv:row 2"]},
                            {"type": "other_conflict", "quote_id": "Q-05", "vendor": "Calder Airflow Inc.",
                             "detail": "Calder lead-time variance", "confidence": 0.6, "sources": ["quotes.csv:row 6"]},
                        ],
                        "needs_human": [
                            "Q-01 (Voltera Switchgear Co.): confirm spec waiver",
                            "SUB-002 (Northwind Cooling): out-of-scope follow-up",
                        ],
                    }),
                ],
            ]
            self.messages = T(create=self._create)

        def _create(self, **kw):
            return T(content=self.turns.pop(0), usage=T(input_tokens=10, output_tokens=5))

    ag = Agent(lambda: LLMPlanner(client=ScopedLLM()))
    rep = ag.run(ag.start_job("Find everything across submittals, quotes, and purchase orders for Voltera Switchgear Co."))
    assert rep["verification"]["failed"] == []
    assert rep["scope"]["vendors"] == ["Voltera Switchgear Co."]

    idx = scope_mod.build_entity_index(str(ws))
    for r in rep["schedule_risks"]:
        assert scope_mod.item_in_scope(r, rep["scope"], idx), f"out-of-scope risk leaked: {r}"
    for s in rep["shortages"]:
        assert scope_mod.item_in_scope(s, rep["scope"], idx), f"out-of-scope shortage leaked: {s}"
    for c in rep["conflicts"]:
        assert scope_mod.item_in_scope(c, rep["scope"], idx), f"out-of-scope conflict leaked: {c}"

    blob_main = json.dumps({
        "findings": rep["findings"], "schedule_risks": rep["schedule_risks"],
        "shortages": rep["shortages"], "conflicts": rep["conflicts"], "needs_human": rep["needs_human"],
    })
    for other in ("Halcyon", "Northwind", "Calder", "Ironpeak", "Brightline"):
        assert other not in blob_main

    oos = rep.get("other_project_risks_out_of_scope") or {}
    assert oos.get("count", 0) > 0 and oos.get("schedule_risks", 0) > 0

    brief = render.render_brief(rep, work_dir=str(ws))
    oos_lines = [ln for ln in brief.splitlines() if ln.startswith("Other project risks (out of scope):")]
    assert len(oos_lines) == 1
    assert all(len(ln) <= 100 for ln in brief.splitlines())

def test_arbitrary_synthetic_vendor_scope_and_project_wide_unscoped(ws):
    """Prove scope filtering uses workspace CSVs dynamically (no hardcoded vendors) and keeps project-wide unscoped."""
    (ws / "submittals.csv").write_text(
        "submittal_id,package,vendor,activity_id,status,due_date,eta,review_days,lead_time_days\n"
        "SUB-901,HV Bus,Zenith Switchcraft,A-901,Submitted,2026-11-25,2026-12-03,3,20\n"
        "SUB-902,Pump Skid,Apex Cooling Ltd.,A-902,Submitted,2026-11-25,2026-12-03,3,20\n"
    )
    (ws / "schedule.csv").write_text(
        "activity_id,activity,needed_on_site,float_days,critical\n"
        "A-901,Set HV Bus,2026-12-10,5,Y\n"
        "A-902,Set Pump Skid,2026-12-10,5,Y\n"
    )
    (ws / "purchase_orders.csv").write_text(
        "po_id,line,vendor,item,qty_ordered,needed_on_site,po_date\n"
        "PO-901,1,Zenith Switchcraft,HV Bus Section,4,2026-12-01,2026-11-01\n"
        "PO-902,1,Apex Cooling Ltd.,Pump Module,3,2026-12-01,2026-11-01\n"
    )
    (ws / "deliveries.csv").write_text(
        "delivery_id,po_id,line,qty_received,date,note\n"
        "D-901,PO-901,1,2,2026-12-01,partial\n"
        "D-902,PO-902,1,0,2026-12-01,none\n"
    )
    (ws / "quotes.csv").write_text("quote_id,package_id,vendor,submittal_id,price_usd,quoted_lead_days,baseline_lead_days,vendor_email\n")
    (ws / "specs.csv").write_text("package_id,requirement,required_value,mandatory\n")
    (ws / "inbox.jsonl").write_text("")
    state.init()

    T = types.SimpleNamespace
    use = lambda i, n, a: T(type="tool_use", id=i, name=n, input=a)

    class TwoStepLLM:
        def __init__(self):
            self.turns = [
                [use("s1", "call_specialist", {"name": "schedule_risk", "input": {}, "reason": "check risks"}),
                 use("s2", "call_specialist", {"name": "delivery_shortfall", "input": {}, "reason": "check shortages"})],
                [use("f1", "finish_job", {"summary": "done", "confidence": 0.9})],
            ]
            self.messages = T(create=self._create)

        def _create(self, **kw):
            return T(content=self.turns.pop(0), usage=T(input_tokens=10, output_tokens=5))

    # 1) Scoped without explicit finish_job.scope -> dynamically detects Zenith Switchcraft
    ag1 = Agent(lambda: LLMPlanner(client=TwoStepLLM()))
    rep_zen = ag1.run(ag1.start_job("Check schedule risks and PO shortages for Zenith Switchcraft"))
    assert rep_zen["scope"]["vendors"] == ["Zenith Switchcraft"]
    assert [r["submittal_id"] for r in rep_zen["schedule_risks"]] == ["SUB-901"]
    assert [s["po_id"] for s in rep_zen["shortages"]] == ["PO-901"]
    assert rep_zen["other_project_risks_out_of_scope"]["count"] == 2
    assert rep_zen["other_project_risks_out_of_scope"]["schedule_risks"] == 1
    assert rep_zen["other_project_risks_out_of_scope"]["shortages"] == 1

    # 2) Project-wide job -> merges everything and sets no scope
    ag2 = Agent(lambda: LLMPlanner(client=TwoStepLLM()))
    rep_all = ag2.run(ag2.start_job("Assess all open schedule risks and deliveries across the project"))
    assert "scope" not in rep_all and "other_project_risks_out_of_scope" not in rep_all
    assert {r["submittal_id"] for r in rep_all["schedule_risks"]} == {"SUB-901", "SUB-902"}
    assert {s["po_id"] for s in rep_all["shortages"]} == {"PO-901", "PO-902"}

def test_verdict_and_do_today_include_spec_non_compliance_and_conflicts(ws):
    from amber import render
    rep = {
        "job_id": 9,
        "goal": "Review Voltera Switchgear Co. quotes, submittals, and POs",
        "as_of_day": 5,
        "as_of_date": "2026-12-06",
        "planner": "llm",
        "summary": "Voltera Switchgear Co. issues found.",
        "confidence": 0.55,
        "scope": {"vendors": ["Voltera Switchgear Co."]},
        "schedule_risks": [
            {"submittal_id": "SUB-001", "package": "Switchgear 480V", "level": "consumes_float",
             "slack_days": -5, "confidence": 0.9, "sources": ["submittals.csv:row 2"]},
        ],
        "findings": [
            {"item": "Q-01 Voltera Switchgear Co.", "status": "non_compliant",
             "detail": "42 kAIC vs >=65 kAIC; NEMA 1 vs NEMA 3R", "confidence": 0.9, "sources": ["quotes.csv:row 2"]},
        ],
        "conflicts": [
            {"type": "lead_time_discrepancy", "quote_id": "Q-01", "vendor": "Voltera Switchgear Co.",
             "detail": "Quoted 90d vs 150d baseline", "confidence": 0.55, "sources": ["quotes.csv:row 2"]},
        ],
        "shortages": [
            {"po_id": "PO-101", "line": "1", "item": "Switchgear", "vendor": "Voltera Switchgear Co.",
             "short_by": 2, "confidence": 0.95, "sources": ["purchase_orders.csv:row 2"]},
        ],
        "needs_human": [],
        "pending_approvals": [],
        "action_counts": {"done": 4, "pending_approval": 0, "rejected": 0},
        "verification": {"checked": 4, "passed": 4, "failed": []},
    }
    rep["scope"] = {"vendors": ["Voltera Switchgear Co."], "submittal_ids": ["SUB-001", "SUB-009", "SUB-015"]}
    data = render.build_brief_data(rep, work_dir=str(ws))
    v = data["verdict"]
    assert v.startswith("Voltera Switchgear Co.: ")
    assert "1 schedule risk" in v
    assert "1 spec non-compliance (Q-01)" in v
    assert "1 conflict" in v
    assert "1 PO shortage" in v
    assert "SUB-001" not in v and "SUB-009" not in v and "SUB-015" not in v

    do_items = {r["action_id"]: r for r in data["do_today"]}
    assert "spec" in do_items and do_items["spec"]["item"] == "Q-01"
    assert "decide" in do_items and do_items["decide"]["item"] == "Q-01"
    assert "chase" in do_items and "PO-101" in do_items["chase"]["item"]
    assert "review" in do_items and "SUB-001" in do_items["review"]["item"]

def test_footer_distinguishes_job_emails_vs_workspace_total(ws):
    from amber import render
    # Seed workspace with prior chase job sending emails
    ag1 = Agent(OfflinePlanner)
    j1 = ag1.start_job(GOAL)
    ag1.run_until_settled(j1, lambda p: (True, "ok"))
    prior_total = len(sent(ws))
    assert prior_total >= 8

    # Now run a read-only job with zero send_email actions
    T = types.SimpleNamespace
    use = lambda i, n, a: T(type="tool_use", id=i, name=n, input=a)

    class ReadOnlyLLM:
        def __init__(self):
            self.turns = [
                [use("s1", "call_specialist", {"name": "schedule_risk", "input": {}, "reason": "read risks"})],
                [use("f1", "finish_job", {"summary": "Read-only risk check completed.", "confidence": 0.9})],
            ]
            self.messages = T(create=self._create)

        def _create(self, **kw):
            return T(content=self.turns.pop(0), usage=T(input_tokens=10, output_tokens=5))

    ag2 = Agent(lambda: LLMPlanner(client=ReadOnlyLLM()))
    rep_ro = ag2.run(ag2.start_job("Inspect all schedule risks read-only"))
    assert rep_ro["emails_sent_job"] == 0
    brief_ro = render.render_brief(rep_ro, work_dir=str(ws))
    assert f"Emails sent this job: 0 | workspace total: {prior_total} | duplicates: 0" in brief_ro
    html_ro = render.render_brief_html(rep_ro, work_dir=str(ws))
    assert f"Emails sent this job: 0 | workspace total: {prior_total} | duplicates: 0" in html_ro

def test_lateness_certainty_vs_risk_confidence_labels(ws):
    from amber import render
    ag = Agent(OfflinePlanner)
    job = ag.start_job(GOAL)
    rep = ag.run(job)
    assert rep["pending_approvals"]

    # Approval card for overdue submittal separates deterministic lateness from Risk conf
    first_pending = state.pending(job)[0]
    ctx = approvals.approval_context(first_pending)
    assert ctx["lateness_status"] == "certain (date-based)"
    card = approvals.format_pending_card(ctx)
    assert "Late: certain (date-based)" in card and "Risk conf" in card

    # DO TODAY brief shows both Risk conf header and Late: certain (date-based)
    brief = render.render_brief(rep, work_dir=str(ws))
    assert "Risk conf" in brief and "Late: certain (date-based)" in brief
    assert all(len(ln) <= 100 for ln in brief.splitlines())

def test_risk_table_days_vs_needed_float_left_and_vendor_display_names(ws):
    from amber import render, specialists
    events.advance(5)
    sr = specialists.schedule_risk({})["items"]
    assert sr
    for it in sr:
        lv = it.get("level")
        if lv == "delays_activity":
            assert it["float_left_days"] < 0 and it["slack_days"] < 0
        elif lv == "consumes_float":
            assert it["slack_days"] < 0 and it["float_left_days"] >= 0
        elif lv == "ok":
            assert it["slack_days"] >= 0 and it["float_left_days"] >= 0

    ag = Agent(OfflinePlanner)
    rep = ag.run(ag.start_job(GOAL))
    data = render.build_brief_data(rep, work_dir=str(ws))
    owners = [r["owner"] for r in data["do_today"]]
    # Vendor display names used instead of hyphenated email slugs
    assert any("Northwind Cooling" in o or "Calder Airflow" in o or "Voltera Switchgear" in o or "Halcyon" in o for o in owners)
    assert all("-" not in o or "PM" in o for o in owners)

    brief = render.render_brief(rep, work_dir=str(ws))
    assert "Days vs needed" in brief and "Float left" in brief and "Slack" not in brief
    assert all(len(ln) <= 100 for ln in brief.splitlines())
    html_txt = render.render_brief_html(rep, work_dir=str(ws))
    assert "<th>Days vs needed</th>" in html_txt and "<th>Float left</th>" in html_txt

def test_cli_day_flag_and_no_events_applied_header(ws, monkeypatch, capsys):
    # 1) Fresh workspace (day 0, no events applied) shows clear indicator in brief header
    monkeypatch.setattr(sys, "argv", ["amber", "run", GOAL, "--planner", "offline"])
    cli.main()
    out0 = capsys.readouterr().out
    assert "no events applied yet" in out0
    assert "Day 0 (2026-12-01)" in out0
    assert all(len(ln) <= 100 for ln in out0.splitlines())

    # 2) Passing --day 5 advances workspace before running and removes the warning
    monkeypatch.setattr(sys, "argv", ["amber", "run", "Reconcile deliveries against POs", "--planner", "offline", "--day", "5"])
    cli.main()
    out5 = capsys.readouterr().out
    assert "Day 5 (2026-12-06)" in out5
    assert "no events applied yet" not in out5
    assert state.day() == 5

def test_coverage_check_runs_skipped_specialist_with_scope(ws):
    events.advance(5)
    T = types.SimpleNamespace
    use = lambda i, n, a: T(type="tool_use", id=i, name=n, input=a)

    class SkipsDeliveriesAndSpecsLLM:
        def __init__(self):
            # Intentionally only checks schedule_risk, skipping delivery_shortfall, spec_compliance, bid_and_lead_time
            self.turns = [
                [use("s1", "call_specialist", {"name": "schedule_risk", "input": {"submittal_ids": ["SUB-001"]}, "reason": "check SUB-001"})],
                [use("f1", "finish_job", {"summary": "Checked Voltera Switchgear Co.", "confidence": 0.9,
                                          "scope": {"vendors": ["Voltera Switchgear Co."]}})],
            ]
            self.messages = T(create=self._create)

        def _create(self, **kw):
            return T(content=self.turns.pop(0), usage=T(input_tokens=10, output_tokens=5))

    ag = Agent(lambda: LLMPlanner(client=SkipsDeliveriesAndSpecsLLM()))
    job = ag.start_job("Find everything across submittals, quotes, specs, and purchase orders for Voltera Switchgear Co.")
    rep = ag.run(job)
    assert rep["verification"]["failed"] == []

    # Coverage check ran skipped specialists with reason "coverage check"
    cov_specialists = {
        (a.get("args") or {}).get("name")
        for a in state.list_actions(job)
        if a["tool"] == "call_specialist" and a["reason"] == "coverage check"
    }
    assert {"delivery_shortfall", "spec_compliance", "bid_and_lead_time"}.issubset(cov_specialists)

    # Scoped Voltera PO shortage, schedule risk, spec non-compliance, and conflict are all merged cleanly
    assert [s["po_id"] for s in rep["shortages"]] == ["PO-1001"]
    assert all("Voltera" in s.get("vendor", "") for s in rep["shortages"])
    assert any(r["submittal_id"] == "SUB-001" for r in rep["schedule_risks"])
    assert any("Q-01" in (f.get("item") or "") and f.get("status") == "non_compliant" for f in rep["findings"])
    assert any(c.get("quote_id") == "Q-01" for c in rep["conflicts"])

def test_scope_hygiene_strips_oos_summary_needs_human_and_restatements(ws):
    events.advance(5)
    T = types.SimpleNamespace
    use = lambda i, n, a: T(type="tool_use", id=i, name=n, input=a)

    class LeakyTextLLM:
        def __init__(self):
            self.turns = [
                [use("s1", "call_specialist", {"name": "schedule_risk", "input": {"submittal_ids": ["SUB-001"]}, "reason": "check SUB-001"})],
                [use("f1", "finish_job", {
                    "summary": "Voltera Switchgear Co. (SUB-001) is late. Halcyon SUB-004 and Northwind SUB-002 are also delayed.",
                    "confidence": 0.9,
                    "scope": {"vendors": ["Voltera Switchgear Co."]},
                    "findings": [
                        {"item": "Q-01 Voltera Switchgear Co.", "quote_id": "Q-01", "status": "non_compliant",
                         "detail": "42 kAIC vs >=65 kAIC", "confidence": 0.95, "sources": ["quotes.csv:row 2"]},
                    ],
                    "needs_human": [
                        "Schedule risk: SUB-001 (Switchgear 480V) is late (slack_days=-6). SUB-002, SUB-004, and SUB-017 are also significantly delayed.",
                        "Voltera Switchgear Co. record SUB-001/Q-01 is non-compliant for package PKG-SG480.",
                        "Brightline PO-1004 also missing controller.",
                        "Q-01 (Voltera Switchgear Co.): reject or issue spec waiver",
                    ],
                })],
            ]
            self.messages = T(create=self._create)

        def _create(self, **kw):
            return T(content=self.turns.pop(0), usage=T(input_tokens=10, output_tokens=5))

    ag = Agent(lambda: LLMPlanner(client=LeakyTextLLM()))
    rep = ag.run(ag.start_job("Check Voltera Switchgear Co. submittals and quotes"))
    assert "Halcyon" not in rep["summary"] and "Northwind" not in rep["summary"] and "SUB-002" not in rep["summary"]
    assert "Voltera Switchgear Co." in rep["summary"]

    nh_joined = " | ".join(rep["needs_human"])
    for leaked in ("Halcyon", "Northwind", "Brightline", "SUB-002", "SUB-004", "SUB-017", "PO-1004"):
        assert leaked not in nh_joined

    # Pure restatements dropped, genuine waiver decision + missing ETA warning kept
    assert not any(h.startswith("Schedule risk: SUB-001") for h in rep["needs_human"])
    assert not any("is non-compliant for package PKG-SG480" in h for h in rep["needs_human"])
    assert any("waiver" in h for h in rep["needs_human"])
    assert rep["other_project_risks_out_of_scope"]["count"] >= 2

def test_do_today_skips_redundant_human_rows_and_caps_at_one(ws):
    from amber import render
    rep = {
        "job_id": 12,
        "goal": "Review Voltera",
        "as_of_day": 5,
        "as_of_date": "2026-12-06",
        "planner": "llm",
        "summary": "Checked Voltera.",
        "confidence": 0.65,
        "schedule_risks": [
            {"submittal_id": "SUB-001", "package": "Switchgear 480V", "level": "delays_activity",
             "slack_days": -6, "confidence": 0.65, "sources": ["submittals.csv:row 2"]},
        ],
        "findings": [
            {"item": "PKG-SG480 Compliance", "status": "non_compliant",
             "detail": "Voltera Switchgear Co. (SUB-001 / Quote Q-01) fails 65 kAIC spec",
             "confidence": 0.95, "sources": ["quotes.csv:row 2"]},
        ],
        "needs_human": [
            "No vendor date yet for SUB-001: confirm return date",
            "Q-01: reject or issue spec waiver",
            "Unmatched delivery D-06 requires manual lookup",
            "SUB-008 missing lead time; verify manually",
        ],
        "pending_approvals": [],
        "action_counts": {"done": 2},
    }
    rows = render._build_do_today(rep, limit=5, work_dir=str(ws))
    human_rows = [r for r in rows if r["item"] == "HUMAN"]
    assert len(human_rows) == 1
    assert "D-06" in human_rows[0]["why"] and "SUB-008" in human_rows[0]["why"]
    assert "SUB-001" not in human_rows[0]["why"] and "Q-01" not in human_rows[0]["why"]

def test_word_boundary_truncation_and_full_100_col_vendor_item_names(ws):
    from amber import render
    assert render._trunc("SUB-001 Switchgear 480V", 21) == "SUB-001 Switchgear..."
    assert render._trunc("Northwind Cooling", 16) == "Northwind..."
    assert render._trunc("Voltera Switchgear Co.", 22) == "Voltera Switchgear Co."

    events.advance(5)
    ag = Agent(OfflinePlanner)
    rep = ag.run(ag.start_job("Evaluate 480V switchgear vendor quotes against project specs and schedule and catch conflicts"))
    brief = render.render_brief(rep, work_dir=str(ws))
    assert "Voltera Switchgear Co." in brief
    assert "SUB-001 Switchgear 480V" in brief
    assert any(len(ln) == 100 for ln in brief.splitlines())
    assert all(len(ln) <= 100 for ln in brief.splitlines())

    # Vendor scope wins over incidental package adjacency (e.g., Meridian on PKG-SG480)
    from amber import scope as scope_mod
    idx = scope_mod.build_entity_index(str(ws))
    sc = {"vendors": ["Voltera Switchgear Co."], "package_ids": ["PKG-SG480"]}
    assert scope_mod.item_in_scope({"quote_id": "Q-01", "package_id": "PKG-SG480"}, sc, idx) is True
    assert scope_mod.item_in_scope({"quote_id": "Q-03", "vendor": "Meridian Busway", "package_id": "PKG-SG480"}, sc, idx) is False

def test_package_scoped_job_keeps_target_package_and_excludes_others(ws):
    from amber import render
    events.advance(5)
    T = types.SimpleNamespace
    use = lambda i, n, a: T(type="tool_use", id=i, name=n, input=a)

    class PkgLLM:
        def __init__(self):
            # Runs project-wide specialists; job is scoped to PKG-SG480
            self.turns = [
                [
                    use("u1", "update_plan", {
                        "step_key": "pkg", "title": "Inspect PKG-SG480", "status": "in_progress",
                        "scope": {"package_ids": ["PKG-SG480"]}, "reason": "track pkg scope",
                    }),
                    use("s1", "call_specialist", {"name": "schedule_risk", "input": {}, "reason": "risks"}),
                    use("s2", "call_specialist", {"name": "spec_compliance", "input": {"package_id": ""}, "reason": "specs"}),
                    use("s3", "call_specialist", {"name": "bid_and_lead_time", "input": {"package_id": ""}, "reason": "bids"}),
                ],
                [
                    use("f1", "finish_job", {
                        "summary": "PKG-SG480 evaluated.",
                        "confidence": 0.9,
                        "scope": {"package_ids": ["PKG-SG480"]},
                    }),
                ],
            ]
            self.messages = T(create=self._create)

        def _create(self, **kw):
            return T(content=self.turns.pop(0), usage=T(input_tokens=10, output_tokens=5))

    ag = Agent(lambda: LLMPlanner(client=PkgLLM()))
    rep = ag.run(ag.start_job("Evaluate PKG-SG480 quotes, specs, and schedule risk"))
    assert rep["scope"]["package_ids"] == ["PKG-SG480"]
    assert [r["submittal_id"] for r in rep["schedule_risks"]] == ["SUB-001"]
    f_qids = {f.get("quote_id") for f in rep["findings"]}
    c_qids = {c.get("quote_id") for c in rep["conflicts"]}
    assert {"Q-01", "Q-03"}.issubset(f_qids | c_qids)
    # Other packages' quotes/submittals (PKG-CHILLER / PKG-GEN) must be collapsed out-of-scope
    assert not ({"Q-11", "Q-21", "SUB-002", "SUB-004"} & (f_qids | c_qids))
    assert rep["other_project_risks_out_of_scope"]["count"] > 0
    brief = render.render_brief(rep, work_dir=str(ws))
    assert "VERDICT: PKG-SG480:" in brief
    assert "Other project risks (out of scope):" in brief

def test_foreign_data_registers_end_to_end(tmp_path, monkeypatch):
    foreign_dir = os.path.join(os.path.dirname(os.path.abspath(__file__)), "foreign_data")
    work = tmp_path / "foreign_ws"
    monkeypatch.setenv("AMBER_WORK", str(work))
    dataset.reset_workspace(data_dir=foreign_dir)
    state.init()
    assert events.advance(5) == 5

    subs = {r["submittal_id"]: r for r in dataset.read_table("submittals")}
    assert set(subs) == {"S-101", "S-102", "S-103", "S-104", "S-105", "S-106"}
    assert subs["S-101"]["package"] == "Main 13.8kV Switchgear"
    assert subs["S-101"]["due_date"] == "2026-11-16"
    assert subs["S-105"]["due_date"] == "2026-11-19"
    assert "factory witness" in subs["S-102"]["notes"].lower()

    sched = {r["activity_id"]: r for r in dataset.read_table("schedule")}
    assert sched["MEP-SWGR-01"]["float_days"] == "3"
    assert sched["HVAC-CHLR-02"]["float_days"] == "10"
    assert sched["EL-ATS-06"]["float_days"] == ""

    ag = Agent(OfflinePlanner)
    rep_a = ag.run(ag.start_job(GOAL))
    assert rep_a["verification"]["failed"] == []
    assert "S-104" not in {c.get("submittal_id") if isinstance(c, dict) else c for c in rep_a["chased"]}
    assert any("Ball-In-Court" in h for h in rep_a["needs_human"])
    assert any("12/01/2026" in h for h in rep_a["needs_human"])
    assert any("S-106" in h and "float_days" in h for h in rep_a["needs_human"])

    rep_b = ag.run(ag.start_job("Check site deliveries against POs and flag shortages"))
    assert rep_b["verification"]["failed"] == []
    assert [(s["po_id"], s["line"], s["short_by"]) for s in rep_b["shortages"]] == [("PO-9001", "2", 4)]
    assert any("PO-9003" in h and ("box" in h.lower() or "unit" in h.lower()) for h in rep_b["needs_human"])

@pytest.mark.slow
def test_xlarge_1000_submittals_scale_and_capped_rendering(tmp_path, monkeypatch):
    from amber import render, specialists

    work = tmp_path / "xlarge_ws"
    monkeypatch.setenv("AMBER_WORK", str(work))
    dataset.build(str(work), seed=99, size="xlarge")
    state.init()

    subs = dataset.read_table("submittals")
    assert len(subs) == 1000

    sr = specialists.schedule_risk({})
    assert sr["evaluated_count"] > 500
    assert sr["risk_count"] >= 50

    ag = Agent(OfflinePlanner)
    rep = ag.run(ag.start_job(GOAL))
    assert rep["verification"]["failed"] == []
    assert len(rep["schedule_risks"]) > render.MAX_RENDER_RISKS
    assert len(rep["pending_approvals"]) > render.MAX_RENDER_DECISIONS

    txt = render.render_brief(rep, work_dir=str(work))
    lines = txt.splitlines()
    assert len(lines) < 160
    assert max(len(l) for l in lines) <= 100
    assert f"showing top {render.MAX_RENDER_RISKS} of {len(rep['schedule_risks'])} risks" in txt
    assert f"showing top {render.MAX_RENDER_DECISIONS} of " in txt

    html_doc = render.render_brief_html(rep, work_dir=str(work))
    assert f"Showing top {render.MAX_RENDER_RISKS} of {len(rep['schedule_risks'])} risks" in html_doc

def test_vague_spec_and_duplicate_lead_conflict_normalized_keeps_shortage_in_do_today(ws):
    from amber import render

    events.advance(5)
    T = types.SimpleNamespace
    use = lambda i, n, a: T(type="tool_use", id=i, name=n, input=a)

    class SloppyScopedLLM:
        def __init__(self):
            self.turns = [
                [
                    use("s1", "call_specialist", {"name": "schedule_risk", "input": {}, "reason": "risks"}),
                    use("s2", "call_specialist", {"name": "spec_compliance", "input": {"package_id": "PKG-SG480"}, "reason": "specs"}),
                    use("s3", "call_specialist", {"name": "bid_and_lead_time", "input": {"package_id": ""}, "reason": "leads"}),
                    use("s4", "call_specialist", {"name": "delivery_shortfall", "input": {}, "reason": "pos"}),
                ],
                [use("f1", "finish_job", {
                    "summary": "Audited Voltera Switchgear Co.",
                    "confidence": 0.9,
                    "scope": {"vendors": ["Voltera Switchgear Co."]},
                    "findings": [
                        {"item": "Q-01", "detail": "Provided quotes show non-compliance.", "confidence": 1.0,
                         "sources": ["quotes.csv:row 2", "quotes.csv:row 8"]},
                    ],
                    "conflicts": [
                        {"type": "lead_time_conflict", "quote_id": "Q-01", "detail": "Quoted lead time conflicts.", "confidence": 0.9,
                         "sources": ["quotes.csv:row 2", "submittals.csv:row 2"]},
                        {"type": "lead_time_conflict", "quote_id": "Q-21", "detail": "Quoted lead time conflicts.", "confidence": 0.9,
                         "sources": ["quotes.csv:row 8", "submittals.csv:row 4"]},
                    ],
                })],
            ]
            self.messages = T(create=self._create)

        def _create(self, **kw):
            return T(content=self.turns.pop(0), usage=T(input_tokens=10, output_tokens=5))

    ag = Agent(lambda: LLMPlanner(client=SloppyScopedLLM()))
    rep = ag.run(ag.start_job(
        "Find everything across submittals, quotes, and purchase orders for Voltera Switchgear Co. and flag every schedule or spec risk"
    ))
    assert rep["verification"]["failed"] == []
    assert len(rep["conflicts"]) == 2
    assert all(c["type"] == "lead_time_discrepancy" and c["confidence"] == 0.55 for c in rep["conflicts"])
    q01_f = [f for f in rep["findings"] if f.get("quote_id") == "Q-01"]
    assert len(q01_f) == 1 and "42 kAIC" in q01_f[0]["detail"] and q01_f[0]["confidence"] <= 0.95
    do_items = {(r["item"], r["action_id"]): r for r in render.build_brief_data(rep)["do_today"]}
    assert ("Q-01", "spec") in do_items
    assert ("PO-1001 L2", "chase") in do_items

def test_dedupe_near_identical_needs_human_keeps_detailed_version(ws):
    from amber import render, scope

    ag = Agent(OfflinePlanner)
    rep = ag.run(ag.start_job("Check site deliveries against POs and flag shortages"))
    d06_lines = [h for h in rep["needs_human"] if "D-06" in h]
    assert len(d06_lines) == 1
    assert "Unmatched delivery D-06 (PO-9999 line 1)" in d06_lines[0]

    brief = render.render_brief(rep)
    assert "delivery D-06:" not in brief
    dec_sec = brief.split("NEEDS YOUR DECISION:")[1].split("WHAT CHANGED:")[0]
    assert dec_sec.count("D-06") == 1
    assert "Unmatched delivery D-06 (PO-9999 line 1)" in dec_sec

    # Distinct issue types for the same submittal ID must NOT collapse, while same (id, type) must collapse.
    mixed = [
        "delivery D-06: delivery references a PO line that does not exist; not matched, not guessing",
        "Unmatched delivery D-06 (PO-9999 line 1): delivery references a PO line that does not exist; not matched, not guessing",
        "SUB-008: missing lead_time_days; not estimating",
        "SUB-008: lead time, schedule activity, or needed_on_site date missing; not estimating (confidence 0.4); not estimated",
        "SUB-008: vendor replied without a date (EM-4-0); confirm by phone",
        "Q-01: confirm spec waiver",
        "Q-01 (Voltera Switchgear Co.): lowest bid fails mandatory specs; reject or issue spec waiver",
    ]
    deduped = scope.dedupe_needs_human(mixed)
    assert len(deduped) == 4
    assert deduped[0].startswith("Unmatched delivery D-06 (PO-9999 line 1):")
    assert "needed_on_site date missing" in deduped[1]
    assert "without a date (EM-4-0)" in deduped[2]
    assert "lowest bid fails mandatory specs" in deduped[3]

def test_shorten_why_strips_duplicated_leading_word(ws):
    from amber import render

    assert render._shorten_why("Incomplete: incomplete: Missing neutral lug spec") == "Incomplete: Missing neutral lug spec"
    assert render._shorten_why("Incomplete: incomplete submittal (missing breaker details)") == "Incomplete submittal (missing breaker details)"
    assert render._shorten_why("Spec incomplete: Incomplete submittal (missing Breaker trip unit)") == "Incomplete submittal (missing Breaker trip unit)"

    rep = {
        "job_id": 99,
        "title": "Check Q-01 spec",
        "day": 5,
        "date": "2026-12-06",
        "planner": "offline-playbooks",
        "confidence": 0.9,
        "verdict": "Q-01 spec incomplete.",
        "schedule_risks": [],
        "findings": [
            {
                "quote_id": "Q-01",
                "vendor": "Voltera Switchgear Co.",
                "status": "incomplete",
                "detail": "Incomplete submittal (missing Breaker trip unit)",
                "confidence": 0.9,
                "sources": ["quotes.csv:row 2"],
            }
        ],
        "conflicts": [],
        "shortages": [],
        "needs_human": [],
        "decisions": [],
        "changes": [],
        "security": {},
        "verification": {},
        "actions": [],
        "emails": [],
        "llm": {},
    }
    brief = render.render_brief(rep, work_dir=str(ws))
    assert "Incomplete: incomplete" not in brief
    assert "Incomplete submittal" in brief

def test_out_of_scope_line_wraps_whole_items_without_dangling_truncation(ws):
    from amber import render

    summary = (
        "9 out-of-scope item(s): 4 schedule risk(s), 1 spec issue(s), "
        "2 conflict(s), 1 shortage(s), 1 escalation(s)"
    )
    rep = {
        "job_id": 100,
        "title": "Scoped check",
        "day": 5,
        "date": "2026-12-06",
        "planner": "offline-playbooks",
        "confidence": 0.9,
        "verdict": "Scoped check complete.",
        "schedule_risks": [],
        "findings": [],
        "conflicts": [],
        "shortages": [],
        "needs_human": [],
        "decisions": [],
        "other_project_risks_out_of_scope": {"count": 9, "summary": summary},
        "changes": [],
        "security": {},
        "verification": {},
        "actions": [],
        "emails": [],
        "llm": {},
    }
    brief = render.render_brief(rep, work_dir=str(ws))
    assert all(len(ln) <= 100 for ln in brief.splitlines())
    idx = next(i for i, ln in enumerate(brief.splitlines()) if ln.startswith("Other project risks (out of scope):"))
    block = brief.splitlines()[idx : idx + 2]
    assert not any(ln.rstrip().endswith("1...") or ln.rstrip().endswith(" 1") for ln in block)
    joined = " ".join(ln.strip() for ln in block)
    for token in ("1 spec issue(s)", "1 shortage(s)", "1 escalation(s)"):
        assert token in joined

def test_eval_calibration_buckets_and_brier_score(tmp_path):
    import sys
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    if root not in sys.path:
        sys.path.insert(0, root)
    from scripts import eval as eval_mod

    rows = [
        {
            "calibration_points": [
                {"category": "schedule_risk", "confidence": 0.4, "correct": 0},   # sq=0.16
                {"category": "schedule_risk", "confidence": 0.65, "correct": 1},  # sq=0.1225
                {"category": "schedule_risk", "confidence": 0.85, "correct": 1},  # sq=0.0225
                {"category": "shortage", "confidence": 0.95, "correct": 1},       # sq=0.0025
            ]
        }
    ]
    cal = eval_mod.compute_calibration_metrics(rows)
    assert cal["total_predictions"] == 4
    # (0.16 + 0.1225 + 0.0225 + 0.0025) / 4 = 0.076875 -> 0.0769
    assert cal["brier_score"] == 0.0769
    by_b = {b["bucket"]: b for b in cal["buckets"]}
    assert by_b["[0.00, 0.50)"]["count"] == 1 and by_b["[0.00, 0.50)"]["observed_accuracy"] == 0.0
    assert by_b["[0.50, 0.70)"]["count"] == 1 and by_b["[0.50, 0.70)"]["observed_accuracy"] == 1.0
    assert by_b["[0.70, 0.90)"]["count"] == 1 and by_b["[0.70, 0.90)"]["avg_confidence"] == 0.85
    assert by_b["[0.90, 1.00]"]["count"] == 1 and by_b["[0.90, 1.00]"]["avg_confidence"] == 0.95

    out_md = tmp_path / "CAL.md"
    eval_mod.write_calibration_md(str(out_md), rows, [])
    txt = out_md.read_text(encoding="utf-8")
    assert "Brier" in txt and "0.0769" in txt and "heuristic" in txt.lower()
