"""Regression and idempotency tests for human-gated vendor reply acknowledgement drafts."""
import json
from pathlib import Path
import pytest

from amber import approvals, dataset, events, render, state, workflows
from amber.agent import Agent, SimulatedCrash
from amber.planner import OfflinePlanner


GOAL = "Chase every submittal more than a week late and tell me which put the schedule at risk"


def _sent(ws: Path) -> list[dict]:
    p = ws / "sent.jsonl"
    return [json.loads(ln) for ln in p.read_text(encoding="utf-8").splitlines() if ln.strip()] if p.exists() else []


@pytest.fixture
def ack_ws(tmp_path, monkeypatch):
    monkeypatch.setenv("AMBER_WORK", str(tmp_path))
    dataset.reset_workspace()
    state.init()
    return tmp_path


def test_firm_reply_queues_gated_ack_draft_and_never_auto_sends(ack_ws):
    events.advance(1)  # Day 1 adds EM-1-0 (SUB-004 ETA 2026-12-08)
    ag = Agent(OfflinePlanner)
    job = ag.start_job(GOAL)
    rep = ag.run(job)

    assert _sent(ack_ws) == []
    acks = [p for p in rep["pending_approvals"] if (p.get("args") or {}).get("reply_id") == "EM-1-0"]
    assert len(acks) == 1
    ack = acks[0]
    assert ack["args"]["submittal_id"] == "SUB-004"
    assert "2026-12-09" in ack["args"]["subject"]
    assert "2026-12-09" in ack["args"]["body"]

    raw_action = state.get_action(ack["action_id"])
    ctx = approvals.approval_context(raw_action)
    assert ctx["reply_id"] == "EM-1-0"
    assert "inbox.jsonl:EM-1-0" in ctx["sources"]
    card = render.render_approval_card(ctx)
    assert "ack EM-1-0" in card
    assert "inbox.jsonl:EM-1-0" in card


def test_ack_crash_restart_approve_and_reject_are_idempotent(ack_ws):
    events.advance(5)  # Day 5: EM-1-0, EM-2-0, EM-4-0, EM-5-0 firm + EM-4-1 injection + SUB-008 ambiguous
    ag_crash = Agent(OfflinePlanner, crash_after=3)
    job = ag_crash.start_job(GOAL)
    with pytest.raises(SimulatedCrash):
        ag_crash.run(job)
    assert _sent(ack_ws) == []

    ag = Agent(OfflinePlanner)
    rep = ag.run(job)
    assert rep["verification"]["failed"] == []

    ack_pending = [p for p in rep["pending_approvals"] if (p.get("args") or {}).get("reply_id")]
    ack_reply_ids = [(p["args"]["submittal_id"], p["args"]["reply_id"]) for p in ack_pending]
    # Each firm reply per submittal gets 1 ack draft; injection SUB-007 & ambiguous SUB-008 (EM-4-0) get 0.
    assert sorted(ack_reply_ids) == [("SUB-001", "EM-5-0"), ("SUB-003", "EM-2-0"), ("SUB-004", "EM-1-0")]
    assert len(ack_pending) == len(set(ack_reply_ids))

    # Reject SUB-003 (EM-2-0) ack, approve SUB-004 (EM-1-0) and SUB-001 (EM-5-0) + chases
    rejected_ack_id = next(p["action_id"] for p in ack_pending if p["args"]["reply_id"] == "EM-2-0")
    approved_ack_ids = [p["action_id"] for p in ack_pending if p["args"]["reply_id"] != "EM-2-0"]

    rep_after = ag.run_until_settled(
        job,
        lambda p: (False, "PM will confirm phone ETA") if p["action_id"] == rejected_ack_id else (True, "ok"),
    )
    assert rep_after["verification"]["failed"] == []
    # Re-running the same job must never re-queue approved or rejected acks or create duplicate files
    sent_before = len(_sent(ack_ws))
    rep_repeat = ag.run(job)
    assert rep_repeat["pending_approvals"] == []
    assert len(_sent(ack_ws)) == sent_before

    # Outbox files keyed strictly by action_id exist for approved acks, not rejected ack
    for aid in approved_ack_ids:
        act = state.get_action(aid)
        assert act["status"] == "done"
        eml_files = list((ack_ws / "outbox").glob(f"act_{aid:04d}_*.eml"))
        assert len(eml_files) == 1
    rej_act = state.get_action(rejected_ack_id)
    assert rej_act["status"] == "rejected"
    assert list((ack_ws / "outbox").glob(f"act_{rejected_ack_id:04d}_*.eml")) == []

    # Duplicate metric across sent.jsonl must remain 0
    rows = _sent(ack_ws)
    assert len(rows) == len({(r["to"], r["subject"]) for r in rows})
    assert state.verify_action_chain(job)["ok"] is True


def test_plan_reply_acknowledgements_guards():
    subs = {
        "SUB-001": {"submittal_id": "SUB-001", "package": "Switchgear", "vendor": "Voltera", "vendor_email": "v@ex.test"},
        "SUB-002": {"submittal_id": "SUB-002", "package": "Chiller", "vendor": "Northwind", "vendor_email": ""},
    }
    replies = [
        {"email_id": "E1", "submittal_id": "SUB-001", "eta": "2026-12-08"},
        {"email_id": "E2", "submittal_id": "SUB-001", "eta": "2026-12-10"},
        {"email_id": "E3", "submittal_id": "SUB-002", "eta": "2026-12-11"},  # missing vendor_email
        {"email_id": "E4", "submittal_id": "SUB-001", "eta": ""},  # missing eta
    ]
    specs = workflows.plan_reply_acknowledgements(
        replies,
        subs,
        existing_actions=[{"tool": "send_email", "status": "done", "args": {"reply_id": "OLD"}}],
    )
    assert [s["reply_id"] for s in specs] == ["E2"]

    # When E2 was already rejected, it must not be re-planned
    specs_after_rej = workflows.plan_reply_acknowledgements(
        replies,
        subs,
        existing_actions=[{"tool": "send_email", "status": "rejected", "args": {"reply_id": "E2"}}],
    )
    assert specs_after_rej == []
