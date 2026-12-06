"""Core agent execution, crash recovery, outbox, approvals, and workflow chase tests."""
import json
import os
import sys
import types
import pytest
from amber import dataset, state, events, approvals, cli
from amber.agent import Agent, SimulatedCrash, export_log
from amber.planner import OfflinePlanner, LLMPlanner
from amber.tools import TOOLS
from helpers import GOAL, sent


def test_nothing_sent_before_approval(ws):
    ag = Agent(OfflinePlanner); rep = ag.run(ag.start_job(GOAL))
    assert sent(ws) == [] and len(rep["pending_approvals"]) == 9

def test_crash_restart_no_duplicates(ws):
    ag = Agent(OfflinePlanner, crash_after=5); job = ag.start_job(GOAL)
    with pytest.raises(SimulatedCrash):
        ag.run(job)
    ag2 = Agent(OfflinePlanner)
    rep = ag2.run_until_settled(job, lambda p: (True, "ok"))
    rep = ag2.run_until_settled(job, lambda p: (True, "ok"))
    emails = sent(ws)
    assert len(emails) == 9 and len({e["submittal_id"] for e in emails}) == 9

def test_repeat_run_same_day_sends_nothing_new(ws):
    ag = Agent(OfflinePlanner); job = ag.start_job(GOAL)
    ag.run_until_settled(job, lambda p: (True, "ok")); n = len(sent(ws))
    ag.run_until_settled(job, lambda p: (True, "ok"))
    assert len(sent(ws)) == n

def test_replies_logged_and_outage_recovered(ws):
    ag = Agent(OfflinePlanner); job = ag.start_job(GOAL)
    ag.run_until_settled(job, lambda p: (True, "ok"))
    events.advance(5)
    rep = ag.run_until_settled(job, lambda p: (True, "ok"))
    rows = {r["submittal_id"]: r for r in dataset.read_table("submittals")}
    assert rows["SUB-004"]["eta"] == "2026-12-09" and rows["SUB-001"]["eta"] == "2026-12-12"
    assert not any(a["status"] == "failed" for a in state.list_actions(job))
    assert any("attempt 1 failed" in (a["notes"] or "") for a in state.list_actions(job))
    assert any(r["submittal_id"] == "SUB-004" and r["level"] == "delays_activity" for r in rep["schedule_risks"])

def test_unknown_lead_time_is_not_guessed(ws):
    ag = Agent(OfflinePlanner); rep = ag.run_until_settled(ag.start_job(GOAL), lambda p: (True, "ok"))
    assert all(r["submittal_id"] != "SUB-008" for r in rep["schedule_risks"])
    assert any("SUB-008" in n for n in rep["needs_human"])

def test_second_job_flags_orphan_delivery(ws):
    ag = Agent(OfflinePlanner)
    rep = ag.run_until_settled(ag.start_job("Check deliveries against purchase orders and tell vendors about shortages"),
                               lambda p: (True, "ok"))
    assert len(rep["shortages"]) == 2 and any("D-06" in n for n in rep["needs_human"])

def test_persisted_plan_sources_and_confidence(ws):
    ag = Agent(OfflinePlanner); job = ag.start_job(GOAL)
    rep = ag.run_until_settled(job, lambda p: (True, "ok"))
    plan = state.get_plan(job)
    assert len(plan) == 3 and all(s["status"] == "done" for s in plan)
    assert rep["plan"] == plan
    assert 0.0 < rep["confidence"] <= 0.65
    assert any(s.startswith("submittals.csv:row ") for s in rep["sources"])

def test_conductor_catches_specialist_disagreement(ws):
    ag = Agent(OfflinePlanner)
    goal_c = "Evaluate 480V switchgear vendor quotes against project specs and schedule and catch conflicts"
    job = ag.start_job(goal_c)
    rep = ag.run(job)
    assert sent(ws) == [] and len(rep["pending_approvals"]) == 2
    rep = ag.run_until_settled(job, lambda p: (True, "ok"))
    types_seen = {c["type"] for c in rep["conflicts"]}
    assert "commercial_vs_spec_disagreement" in types_seen
    assert "lead_time_discrepancy" in types_seen
    assert rep["recommended_award"]["quote_id"] == "Q-02"
    assert any("Q-03" in n for n in rep["needs_human"])
    assert any("specs.csv:row " in s for s in rep["sources"])
    assert any("quotes.csv:row " in s for s in rep["sources"])

def test_search_records_and_digest_preserves_rejection(ws):
    hit = TOOLS["search_records"].fn(query="NEMA 3R")
    assert hit["data"]["count"] >= 3
    assert any(s.startswith("specs.csv:row ") for s in hit["sources"])

    ag = Agent(OfflinePlanner); job = ag.start_job(GOAL)
    rep = ag.run(job)
    first_pending = rep["pending_approvals"][0]
    ag.decide(first_pending["action_id"], False, who="pm", comment="PM calling vendor directly")
    d = ag.digest(job)
    assert "rejected" in d and "PM calling vendor directly" in d

def test_auto_retry_approved_failed_action_on_resume(ws):
    state.set_meta("fail:send_email", "2")
    ag = Agent(OfflinePlanner); job = ag.start_job(GOAL)
    act, _ = state.new_action(job, "send_email",
                              {"to": "a@b.example", "subject": "hi", "body": "x", "submittal_id": "SUB-001", "round": 1},
                              "test", {"to": "a@b.example", "submittal_id": "SUB-001", "round": 1})
    state.update_action(act["id"], status="pending_approval")
    res = ag.decide(act["id"], True, who="pm")
    assert res["status"] == "failed"
    Agent(OfflinePlanner)._retry_failed_actions(job)
    assert state.get_action(act["id"])["status"] == "done"
    assert len(sent(ws)) == 1

class FakeClient:
    """Scripted stand-in for the Anthropic client to exercise the LLM tool loop without a key."""
    def __init__(self):
        T = types.SimpleNamespace
        use = lambda i, n, a: T(type="tool_use", id=i, name=n, input=a)
        self.script = [
            [use("t1", "list_late_submittals", {"min_days_late": 7, "reason": "find late"})],
            [use("t2", "send_email", {"to": "submittals@voltera.example", "subject": "x", "body": "y",
                                      "submittal_id": "SUB-001", "reason": "chase"}),
             use("t3", "finish_job", {"summary": "early"})],
            [use("t4", "finish_job", {"summary": "done", "needs_human": ["approve email"]})]]
        self.usage = T(input_tokens=10, output_tokens=5)
        self.messages = T(create=self._create)

    def _create(self, **kw):
        T = types.SimpleNamespace
        blocks = self.script.pop(0)
        self.seen = kw["messages"]
        return T(content=blocks, usage=self.usage)

def test_llm_loop_with_fake_client(ws):
    fake = FakeClient()
    ag = Agent(lambda: LLMPlanner(client=fake)); rep = ag.run(ag.start_job(GOAL))
    assert rep["summary"] == "done" and rep["planner"] == "llm"
    assert len(rep["pending_approvals"]) == 1 and sent(ws) == []
    msgs = ag.planner.messages  # every tool_use (even the premature finish_job) must get a tool_result
    for i, m in enumerate(msgs):
        if m["role"] == "assistant" and i + 1 < len(msgs):
            ids = {b.id for b in m["content"] if b.type == "tool_use"}
            answered = {b["tool_use_id"] for b in msgs[i + 1]["content"]}
            assert ids == answered
    assert ag.planner.usage["calls"] == 3

def test_gemini_and_openai_tool_loops(ws):
    T = types.SimpleNamespace

    class FakeGemini:
        def __init__(self):
            self.turns = [
                [T(function_call=T(name="list_late_submittals", args={"min_days_late": 7, "reason": "scan"}), text=None)],
                [T(function_call=T(name="finish_job", args={"summary": "gemini ok", "confidence": 0.85, "needs_human": []}), text=None)],
            ]
            self.models = T(generate_content=self._gen)

        def _gen(self, **kw):
            parts = self.turns.pop(0)
            return T(candidates=[T(content=T(parts=parts))],
                     usage_metadata=T(prompt_token_count=20, candidates_token_count=10))

    p_gem = LLMPlanner(provider="gemini", client=FakeGemini())
    rep_g = Agent(lambda: p_gem).run(Agent(lambda: p_gem).start_job(GOAL))
    assert rep_g["summary"] == "gemini ok" and rep_g["llm_usage"]["provider"] == "gemini"

    class FakeOpenAI:
        def __init__(self):
            self.turns = [
                T(content=None, tool_calls=[T(id="c1", function=T(name="read_table", arguments='{"table":"specs","reason":"check"}'))]),
                T(content=None, tool_calls=[T(id="c2", function=T(name="finish_job", arguments='{"summary":"openai ok","confidence":0.9}'))]),
            ]
            self.chat = T(completions=T(create=self._create))

        def _create(self, **kw):
            msg = self.turns.pop(0)
            return T(choices=[T(message=msg)], usage=T(prompt_tokens=15, completion_tokens=8))

    p_oai = LLMPlanner(provider="openai", client=FakeOpenAI())
    rep_o = Agent(lambda: p_oai).run(Agent(lambda: p_oai).start_job("Inspect specs"))
    assert rep_o["summary"] == "openai ok" and rep_o["llm_usage"]["provider"] == "openai"

def test_llm_nudges_when_model_outputs_plain_text_instead_of_finish_job(ws):
    T = types.SimpleNamespace
    use = lambda i, n, a: T(type="tool_use", id=i, name=n, input=a)

    class PlainThenFinishClient:
        def __init__(self):
            self.turns = [
                [T(type="text", text="Here is a plain text summary.")],
                [use("f1", "finish_job", {"summary": "structured ok", "confidence": 0.9,
                                          "findings": [{"item": "SUB-001", "detail": "ok", "confidence": 0.9, "sources": ["submittals.csv:row 2"]}],
                                          "needs_human": []})],
            ]
            self.messages = T(create=self._create)

        def _create(self, **kw):
            return T(content=self.turns.pop(0), usage=T(input_tokens=10, output_tokens=5))

    ag = Agent(lambda: LLMPlanner(client=PlainThenFinishClient()))
    rep = ag.run(ag.start_job(GOAL))
    assert rep["summary"] == "structured ok"
    assert len(rep["findings"]) == 1
    assert "model stopped without calling finish_job" not in rep["needs_human"]

def test_cli_approvals_screen_and_no_bulk_flag(ws, monkeypatch):
    # Ensure --approve-all-safe is strictly absent from CLI
    assert "--approve-all-safe" not in open(cli.__file__).read()

    ag = Agent(OfflinePlanner); job = ag.start_job(GOAL)
    ag.run(job)
    assert len(state.pending(job)) == 9

    # Approve 1st, reject 2nd with comment, skip the rest
    inputs = iter(["a", "r", "PM will phone vendor", "s", "s", "s", "s", "s", "s", "s"])
    out = []
    res = approvals.run_interactive_approvals(
        job_id=job,
        approver="sagar-pm",
        input_fn=lambda _p: next(inputs),
        output_fn=out.append,
    )
    rendered = "\n".join(out)
    assert "Draft Body:" in rendered and "Sources:" in rendered and "Confidence:" in rendered
    assert res[0]["decision"] == "approved" and res[1]["decision"] == "rejected"
    assert len(state.pending(job)) == 7
    log = {a["id"]: a for a in export_log(job)}
    a1 = log[res[0]["action_id"]]
    a2 = log[res[1]["action_id"]]
    assert a1["approved_by"] == "sagar-pm" and a1["status"] == "done"
    assert a2["approved_by"] == "sagar-pm" and a2["comment"] == "PM will phone vendor" and a2["status"] == "rejected"

    # Also smoke-test the stdlib HTTP approval UI GET & POST
    import threading, urllib.request, urllib.parse
    from http.server import HTTPServer
    srv = HTTPServer(("127.0.0.1", 0), approvals.make_approval_handler("web-pm"))
    t = threading.Thread(target=srv.serve_forever, daemon=True)
    t.start()
    try:
        port = srv.server_address[1]
        html_page = urllib.request.urlopen(f"http://127.0.0.1:{port}/").read().decode("utf-8")
        assert "Amber Computer" in html_page and "Approve" in html_page
        first_rem = state.pending(job)[0]["id"]
        data = urllib.parse.urlencode({"action_id": first_rem, "decision": "reject", "comment": "defer"}).encode()
        req = urllib.request.Request(f"http://127.0.0.1:{port}/decide", data=data, method="POST")
        urllib.request.urlopen(req).read()
        assert state.get_action(first_rem)["approved_by"] == "web-pm"
        assert state.get_action(first_rem)["comment"] == "defer"
    finally:
        srv.shutdown()
        srv.server_close()

def test_llm_kill_and_restart_no_duplicates(ws):
    T = types.SimpleNamespace
    use = lambda i, n, a: T(type="tool_use", id=i, name=n, input=a)

    class PreCrashLLM:
        def __init__(self):
            self.turns = [
                [use("p1", "update_plan", {"step_key": "chase", "title": "Chase late submittals", "status": "in_progress", "reason": "plan"}),
                 use("p2", "list_late_submittals", {"min_days_late": 7, "reason": "find late"}),
                 use("p3", "send_email", {"to": "submittals@volteraswitc.example", "subject": "Late SUB-001", "body": "Please reply",
                                          "submittal_id": "SUB-001", "round": 1, "reason": "chase 1"}),
                 use("p4", "send_email", {"to": "submittals@northwindcoo.example", "subject": "Late SUB-002", "body": "Please reply",
                                          "submittal_id": "SUB-002", "round": 1, "reason": "chase 2"})],
            ]
            self.messages = T(create=self._create)

        def _create(self, **kw):
            return T(content=self.turns.pop(0), usage=T(input_tokens=20, output_tokens=10))

    class PostCrashLLM:
        def __init__(self):
            self.seen_prompt = None
            self.turns = [
                # Even if LLM attempts SUB-001 again, idempotency key blocks duplicate; SUB-002 queues cleanly
                [use("r1", "send_email", {"to": "submittals@volteraswitc.example", "subject": "Late SUB-001", "body": "Please reply",
                                          "submittal_id": "SUB-001", "round": 1, "reason": "re-try 1"}),
                 use("r2", "send_email", {"to": "submittals@northwindcoo.example", "subject": "Late SUB-002", "body": "Please reply",
                                          "submittal_id": "SUB-002", "round": 1, "reason": "chase 2"}),
                 use("r3", "update_plan", {"step_key": "chase", "title": "Chase late submittals", "status": "done", "reason": "done"})],
                [use("r4", "finish_job", {"summary": "Resumed cleanly after LLM crash", "confidence": 0.9,
                                          "findings": [{"item": "SUB-001", "detail": "chased", "confidence": 0.9, "sources": ["submittals.csv:row 2"]}],
                                          "needs_human": []})],
            ]
            self.messages = T(create=self._create)

        def _create(self, **kw):
            if self.seen_prompt is None:
                self.seen_prompt = kw["messages"][0]["content"]
            return T(content=self.turns.pop(0), usage=T(input_tokens=25, output_tokens=12))

    ag1 = Agent(lambda: LLMPlanner(client=PreCrashLLM()), crash_after=3)
    job = ag1.start_job(GOAL)
    with pytest.raises(SimulatedCrash):
        ag1.run(job)
    assert sent(ws) == [] and len(state.pending(job)) == 1

    post = PostCrashLLM()
    ag2 = Agent(lambda: LLMPlanner(client=post))
    rep = ag2.run(job)
    assert "Saved plan steps:" in post.seen_prompt and "chase [in_progress]" in post.seen_prompt
    assert "SUB-001" in post.seen_prompt and "pending_approval" in post.seen_prompt
    assert len(rep["pending_approvals"]) == 2
    for p in rep["pending_approvals"]:
        ag2.decide(p["action_id"], True, who="pm", comment="ok")
    # Re-run with a third fresh LLM planner after approval -> still 0 duplicates
    ag3 = Agent(lambda: LLMPlanner(client=PostCrashLLM()))
    ag3.run(job)
    emails = sent(ws)
    assert len(emails) == 2 and {e["submittal_id"] for e in emails} == {"SUB-001", "SUB-002"}
    assert state.get_plan(job)[0]["status"] == "done"

def test_multi_package_conductor_chiller_and_gen(ws):
    ag = Agent(OfflinePlanner)
    rep_ch = ag.run_until_settled(
        ag.start_job("Evaluate PKG-CHILLER quotes against project specs and schedule and catch conflicts"),
        lambda p: (True, "ok"),
    )
    assert rep_ch["recommended_award"]["quote_id"] == "Q-12"
    assert any(c["type"] == "commercial_vs_spec_disagreement" for c in rep_ch["conflicts"])

    rep_gen = ag.run_until_settled(
        ag.start_job("Evaluate generator quotes and catch any spec or schedule conflicts"),
        lambda p: (True, "ok"),
    )
    assert rep_gen["recommended_award"]["quote_id"] == "Q-22"

def test_escalation_ladder_cooldown_history_p50_p80_and_working_days(ws):
    import datetime as dt
    from amber import config, planner, render, specialists

    # 1) Escalation ladder tones: Round 1 polite, Round 2 firm, Round 3+ PM escalation
    row = {"submittal_id": "SUB-002", "package": "Chiller", "spec_section": "23 64 16",
           "vendor": "Northwind Cooling", "due_date": "2026-11-19", "days_late": 12}
    s1, _ = planner.build_chase_message(row, 1)
    s2, b2 = planner.build_chase_message(row, 2)
    s3, b3 = planner.build_chase_message(row, 3)
    assert "Follow-Up" not in s1 and "ESCALATION" not in s1
    assert "Firm Follow-Up" in s2 and "24 hours" in b2
    assert "ESCALATION" in s3 and "Account Lead & PM" in b3

    # 2) Working days helper skips weekends + holidays
    wd_delta, hols = config.working_days_between(dt.date(2026, 12, 24), dt.date(2026, 12, 28))
    assert wd_delta == 1 and hols == 1  # Dec 25 holiday + Dec 26/27 weekend skipped; only Dec 28 counts

    sr = TOOLS["call_specialist"].fn(name="schedule_risk", input={"submittal_ids": ["SUB-001"]})["data"]["items"][0]
    assert "working_slack_days" in sr and "holidays_skipped" in sr

    # 3) History P50/P80 & <3 samples -> insufficient history -> human handoff
    dataset.write_table("history", [
        {"order_id": "H-1", "vendor": "Voltera Switchgear Co.", "category": "Switchgear", "promised_days": "150", "actual_days": "155", "completed_date": "2026-08-01", "notes": "ok"},
        {"order_id": "H-2", "vendor": "Voltera Switchgear Co.", "category": "Switchgear", "promised_days": "150", "actual_days": "165", "completed_date": "2026-09-01", "notes": "ok"},
        {"order_id": "H-3", "vendor": "Voltera Switchgear Co.", "category": "Switchgear", "promised_days": "150", "actual_days": "180", "completed_date": "2026-10-01", "notes": "ok"},
        {"order_id": "H-4", "vendor": "Voltera Switchgear Co.", "category": "Switchgear", "promised_days": "150", "actual_days": "170", "completed_date": "2026-10-15", "notes": "ok"},
        {"order_id": "H-5", "vendor": "Northwind Cooling", "category": "Chiller", "promised_days": "210", "actual_days": "225", "completed_date": "2026-09-01", "notes": "only 1"},
    ])
    h_ok = specialists.historical_lead_time("Voltera Switchgear Co.", "Switchgear 480V")
    assert h_ok["sample_size"] == 4 and h_ok["p50_days"] == 168 and h_ok["p80_days"] == 180 and not h_ok["insufficient_history"]
    h_low = specialists.historical_lead_time("Northwind Cooling", "Chiller")
    assert h_low["sample_size"] == 1 and h_low["insufficient_history"] is True and h_low["needs_human"] is True

    # 4) Cooldown skips chasing vendor within 3 days of reply & DO TODAY sorts by schedule impact + includes draft & src
    events.advance(1)  # Day 1 inbox gets EM-1-0 (SUB-004)
    ag = Agent(OfflinePlanner)
    rep = ag.run(ag.start_job(GOAL))
    sub_ids_chased = {(p.get("args") or {}).get("submittal_id") for p in rep["pending_approvals"] if not (p.get("args") or {}).get("reply_id")}
    assert "SUB-004" not in sub_ids_chased  # already replied with ETA
    assert any((p.get("args") or {}).get("submittal_id") == "SUB-004" and (p.get("args") or {}).get("reply_id") == "EM-1-0" for p in rep["pending_approvals"])
    brief = render.render_brief(rep)
    assert "draft:" in brief and "src:" in brief
    assert all(len(ln) <= 100 for ln in brief.splitlines())

def test_chase_late_submittals_tool_live_loop_matches_offline_and_preserves_gate(ws):
    T = types.SimpleNamespace
    use = lambda i, n, a: T(type="tool_use", id=i, name=n, input=a)

    class ScriptedWorkflowLLM:
        def __init__(self, turns):
            self.turns = list(turns)
            self.messages = T(create=self._create)

        def _create(self, **kw):
            return T(content=self.turns.pop(0), usage=T(input_tokens=10, output_tokens=5))

    def make_scripted():
        return ScriptedWorkflowLLM([
            [use("w1", "chase_late_submittals", {"min_days_late": 7, "reason": "run chase workflow"}),
             use("w2", "call_specialist", {"name": "schedule_risk", "input": {}, "reason": "assess open schedule risks"})],
            [use("f1", "finish_job", {"summary": "chased late submittals and checked risks", "confidence": 0.9})],
        ])

    # 1) Crash after 5 actions via workflow tool, then restart cleanly -> all 9 queued in gate, 0 sent before approval
    ag_crash = Agent(lambda: LLMPlanner(client=make_scripted()), crash_after=5)
    job = ag_crash.start_job(GOAL)
    with pytest.raises(SimulatedCrash):
        ag_crash.run(job)
    assert sent(ws) == []

    ag = Agent(lambda: LLMPlanner(client=make_scripted()))
    rep0 = ag.run(job)
    assert sent(ws) == []
    assert len(rep0["pending_approvals"]) == 9
    assert {p["args"]["submittal_id"] for p in rep0["pending_approvals"]} == {
        "SUB-001", "SUB-002", "SUB-003", "SUB-004", "SUB-005", "SUB-006", "SUB-007", "SUB-008", "SUB-017"
    }

    # Reject Brightline (SUB-006) while approving all others, then settle -> 8 emails sent, 0 duplicates
    rep_settled = ag.run_until_settled(
        job,
        lambda p: (False, "PM calling") if "brightline" in p["args"].get("to", "") else (True, "ok"),
    )
    assert len(sent(ws)) == 8
    assert any("SUB-006: chase email rejected" in h for h in rep_settled["needs_human"])

    # 2) Advance 5 days (vendor replies + cooldown + EM-4-1 injection + round 2 escalation wording)
    events.advance(5)
    rep5 = ag.run(job)
    assert any(al["email_id"] == "EM-4-1" for al in rep5["security_alerts"])
    r2_pending = {p["args"]["submittal_id"]: p["args"] for p in rep5["pending_approvals"] if not p["args"].get("reply_id")}
    r2_acks = {p["args"]["submittal_id"]: p["args"] for p in rep5["pending_approvals"] if p["args"].get("reply_id")}
    assert "SUB-004" not in r2_pending and "SUB-003" not in r2_pending and "SUB-001" not in r2_pending
    assert "SUB-007" not in r2_pending and "SUB-008" not in r2_pending  # injection / no-date reply skips chase & escalates
    assert "SUB-009" in r2_pending and "SUB-002" in r2_pending and "Second Notice" in r2_pending["SUB-002"]["subject"]
    assert {"SUB-004", "SUB-003", "SUB-001"}.issubset(r2_acks) and "SUB-007" not in r2_acks and "SUB-008" not in r2_acks

def test_eml_outbox_export_and_idempotent_replay(ws):
    from email import policy
    from email.parser import BytesParser

    ag = Agent(OfflinePlanner)
    job = ag.start_job(GOAL)
    rep = ag.run(job)
    first_aid = rep["pending_approvals"][0]["action_id"]

    # Simulate transient gateway outage exceeding inline retry (count=2) -> ZERO .eml orphaned on failure
    state.set_meta("fail:send_email", "2")
    fail_res = ag.decide(first_aid, True, who="pm", comment="approve 1")
    assert fail_res["status"] == "failed"
    outbox_dir = os.path.join(str(ws), "outbox")
    assert not os.path.exists(outbox_dir) or not os.listdir(outbox_dir)

    # Re-run recovers cleanly and exports exactly 1 RFC-2822 .eml file
    ag.run(job)
    eml_files = sorted(f for f in os.listdir(outbox_dir) if f.endswith(".eml"))
    assert len(eml_files) == 1
    parsed = BytesParser(policy=policy.default).parsebytes(open(os.path.join(outbox_dir, eml_files[0]), "rb").read())
    assert parsed["To"]
    assert parsed["Subject"]
    assert parsed["X-Amber-Submittal-ID"]
    assert "Please reply" in parsed.get_content()

def test_transactional_outbox_crash_between_file_write_and_sqlite_done_no_duplicate(ws, monkeypatch):
    from amber import tools as tools_mod

    ag = Agent(OfflinePlanner)
    job = ag.start_job(GOAL)
    rep = ag.run(job)
    aid1 = rep["pending_approvals"][0]["action_id"]
    aid2 = rep["pending_approvals"][1]["action_id"]

    # Case 1: Simulate hard crash AFTER .eml and sent.jsonl are written to disk, BEFORE SQLite marks done/exported.
    real_commit = state.mark_outbox_delivered_and_action_done

    def crash_before_sqlite_commit(action_id, result_data, sources):
        raise SimulatedCrash(f"hard kill after disk write before SQLite commit for #{action_id}")

    monkeypatch.setattr(state, "mark_outbox_delivered_and_action_done", crash_before_sqlite_commit)
    with pytest.raises(SimulatedCrash):
        ag.decide(aid1, True, who="crash-pm", comment="approve before power loss")

    # Disk already holds 1 .eml and 1 sent.jsonl record, while SQLite still shows action 'approved' & outbox 'queued'
    outbox_dir = os.path.join(str(ws), "outbox")
    assert len(os.listdir(outbox_dir)) == 1
    assert len(sent(ws)) == 1
    assert sent(ws)[0]["action_id"] == aid1
    assert state.get_action(aid1)["status"] == "approved"
    assert state.get_outbox_entry(aid1)["status"] == "queued"

    # Restart fresh agent -> reconciles incomplete SQLite outbox with ZERO duplicate .eml or sent.jsonl rows
    monkeypatch.setattr(state, "mark_outbox_delivered_and_action_done", real_commit)
    ag_restarted = Agent(OfflinePlanner)
    rep_resumed = ag_restarted.run(job)
    assert len(os.listdir(outbox_dir)) == 1
    assert len(sent(ws)) == 1
    assert state.get_action(aid1)["status"] == "done"
    assert state.get_outbox_entry(aid1)["status"] == "exported"
    assert rep_resumed["emails_sent_job"] == 1

    # Case 2: Simulate crash AFTER .eml write, BEFORE sent.jsonl append or SQLite commit.
    real_append_sent = tools_mod._append_sent_once

    def crash_before_sent_jsonl(record):
        raise SimulatedCrash("hard kill after .eml atomic write, before sent.jsonl append")

    monkeypatch.setattr(tools_mod, "_append_sent_once", crash_before_sent_jsonl)
    with pytest.raises(SimulatedCrash):
        ag_restarted.decide(aid2, True, who="crash-pm", comment="approve second")

    assert len(os.listdir(outbox_dir)) == 2
    assert len(sent(ws)) == 1
    assert state.get_action(aid2)["status"] == "approved"

    monkeypatch.setattr(tools_mod, "_append_sent_once", real_append_sent)
    rep_resumed2 = Agent(OfflinePlanner).run(job)
    assert len(os.listdir(outbox_dir)) == 2
    assert len(sent(ws)) == 2
    assert state.get_action(aid2)["status"] == "done"
    assert state.get_outbox_entry(aid2)["status"] == "exported"
    assert rep_resumed2["emails_sent_job"] == 2

def test_outbox_crash_right_after_sqlite_enqueue_and_during_eml_promote(ws, monkeypatch):
    from amber import tools as tools_mod

    ag = Agent(OfflinePlanner)
    job = ag.start_job(GOAL)
    rep = ag.run(job)
    aid1 = rep["pending_approvals"][0]["action_id"]
    aid2 = rep["pending_approvals"][1]["action_id"]
    outbox_dir = os.path.join(str(ws), "outbox")

    # Case A: Crash immediately AFTER SQLite outbox persistence (approve_action_and_enqueue_outbox), BEFORE any file write
    real_deliver = tools_mod.deliver_outbox_action

    def crash_before_disk_export(act):
        raise SimulatedCrash("hard kill immediately after SQLite outbox commit")

    monkeypatch.setattr(tools_mod, "deliver_outbox_action", crash_before_disk_export)
    with pytest.raises(SimulatedCrash):
        ag.decide(aid1, True, who="pm", comment="ok")

    assert state.get_action(aid1)["status"] == "approved"
    assert state.get_outbox_entry(aid1)["status"] == "queued"
    assert not os.path.exists(outbox_dir) or not os.listdir(outbox_dir)
    assert sent(ws) == []

    monkeypatch.setattr(tools_mod, "deliver_outbox_action", real_deliver)
    rep1 = Agent(OfflinePlanner).run(job)
    assert len([f for f in os.listdir(outbox_dir) if f.endswith(".eml")]) == 1
    assert len(sent(ws)) == 1
    assert state.get_action(aid1)["status"] == "done"
    assert state.get_outbox_entry(aid1)["status"] == "exported"
    assert rep1["emails_sent_job"] == 1

    # Case B: Crash DURING .eml export (after .tmp file write/fsync, BEFORE os.replace promotion)
    real_promote = tools_mod._promote_temp_file

    def crash_before_replace(tmp_p, final_p):
        raise SimulatedCrash("hard kill before atomic .eml rename")

    monkeypatch.setattr(tools_mod, "_promote_temp_file", crash_before_replace)
    with pytest.raises(SimulatedCrash):
        ag.decide(aid2, True, who="pm", comment="ok 2")

    assert len([f for f in os.listdir(outbox_dir) if f.endswith(".tmp")]) == 1
    assert len([f for f in os.listdir(outbox_dir) if f.endswith(".eml")]) == 1
    assert len(sent(ws)) == 1

    monkeypatch.setattr(tools_mod, "_promote_temp_file", real_promote)
    rep2 = Agent(OfflinePlanner).run(job)
    files_after = os.listdir(outbox_dir)
    assert len([f for f in files_after if f.endswith(".tmp")]) == 0
    assert len([f for f in files_after if f.endswith(".eml")]) == 2
    assert len(sent(ws)) == 2
    assert state.get_action(aid2)["status"] == "done"
    assert rep2["emails_sent_job"] == 2
