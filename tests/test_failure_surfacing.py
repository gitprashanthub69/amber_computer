"""Failure-surfacing tests: corrupt PDF pages, unreadable inbox, failing delivery, state/verifier errors."""
import logging
import os
import sqlite3

import pytest

from amber import approvals, documents, ingest, inbox_import, state, tools, verifier
from amber.agent import Agent
from amber.planner import OfflinePlanner
from helpers import GOAL


def test_corrupt_pdf_page_logged_and_surfaced_in_needs_human(ws, caplog, monkeypatch):
    doc_path = os.path.join(str(ws), "documents", "Broken_Page_Quote.pdf")
    documents.write_pdf(
        doc_path,
        [
            ["QUOTE Q-999", "Switchgear 480V", "Short-circuit: 65 kAIC", "Enclosure: NEMA 3R outdoor"],
            ["Vendor Commercial Page 2"],
        ],
    )

    real_reader = documents.PdfReader

    class Page2FailingReader:
        def __init__(self, path):
            self._inner = real_reader(path)
            self.metadata = self._inner.metadata
            self.pages = [self._inner.pages[0], _FailingPage(self._inner.pages[1])]

    class _FailingPage:
        def __init__(self, page):
            self._page = page

        def extract_text(self):
            raise ValueError("corrupt XRef/stream on page 2")

        def get_contents(self):
            return self._page.get_contents()

    monkeypatch.setattr(documents, "PdfReader", Page2FailingReader)

    with caplog.at_level(logging.WARNING, logger="amber"):
        ag = Agent(OfflinePlanner)
        jid = ag.start_job(GOAL)
        rep = ag.run(jid)

    assert any("Failed extracting text from Broken_Page_Quote.pdf page 2" in r.message for r in caplog.records)
    nh = " | ".join(rep["needs_human"])
    assert "Broken_Page_Quote.pdf:page 2" in nh
    assert "corrupt XRef/stream on page 2" in nh

    ok_p2, err_p2, total = documents.get_pdf_page_text("Broken_Page_Quote.pdf", 2, str(ws))
    assert ok_p2 is False and total == 2 and "corrupt PDF page 2" in err_p2


def test_unreadable_inbox_file_logged_failed_and_surfaced(ws, caplog, monkeypatch):
    inbox_path = os.path.join(str(ws), "inbox.jsonl")
    assert os.path.exists(inbox_path)

    real_open = open

    def blocked_inbox_open(file, *args, **kwargs):
        if os.path.abspath(str(file)) == os.path.abspath(inbox_path):
            raise PermissionError("simulated unreadable inbox.jsonl")
        return real_open(file, *args, **kwargs)

    monkeypatch.setattr("builtins.open", blocked_inbox_open)

    with caplog.at_level(logging.WARNING, logger="amber"):
        ag = Agent(OfflinePlanner)
        jid = ag.start_job("Review submittal schedule risks only")
        rep = ag.run(jid)

    assert any("PermissionError" in r.message or "simulated unreadable inbox.jsonl" in r.message for r in caplog.records)
    acts = state.list_actions(jid)
    failed_sweep = [a for a in acts if a["tool"] == "security_sweep" and a["status"] == "failed"]
    assert len(failed_sweep) == 1
    assert "PermissionError" in (failed_sweep[0]["result"] or {}).get("error", "")
    assert any("security_sweep" in h and "PermissionError" in h for h in rep["needs_human"])


def test_failing_smtp_delivery_logged_failed_and_surfaced(ws, caplog, monkeypatch):
    def smtp_down(*args, **kwargs):
        raise ConnectionError("SMTP 550 relay rejected by upstream gateway")

    monkeypatch.setattr(tools, "_write_outbox_eml_atomic", smtp_down)

    ag = Agent(OfflinePlanner)
    jid = ag.start_job(GOAL)
    rep = ag.run(jid)
    aid = rep["pending_approvals"][0]["action_id"]

    with caplog.at_level(logging.WARNING, logger="amber"):
        res = ag.decide(aid, True, who="pm", comment="approve delivery test")

    assert res["status"] == "failed"
    assert "ConnectionError" in (res["result"] or {}).get("error", "")
    assert any("ConnectionError" in r.message or "SMTP 550" in r.message for r in caplog.records)
    ob = state.get_outbox_entry(aid)
    assert ob is not None and ob["status"] == "queued"
    assert not os.path.exists(os.path.join(str(ws), "sent.jsonl"))

    rep_after = ag.run(jid)
    assert any(f"Action #{aid} (send_email) failed" in h for h in rep_after["needs_human"])


def test_state_write_error_logged_never_swallowed_and_verifier_surfaces_db_error(ws, caplog, monkeypatch):
    ag = Agent(OfflinePlanner)
    jid = ag.start_job(GOAL)
    rep = ag.run(jid)
    aid = rep["pending_approvals"][0]["action_id"]

    # 1) State write error during outbox completion -> rolled back, logged, action marked failed, surfaced in report
    def broken_commit(*args, **kwargs):
        raise sqlite3.OperationalError("attempt to write a readonly database")

    monkeypatch.setattr(state, "mark_outbox_delivered_and_action_done", broken_commit)

    with caplog.at_level(logging.WARNING, logger="amber"):
        res = ag.decide(aid, True, who="pm", comment="approve state err test")

    assert res["status"] == "failed"
    assert "OperationalError" in (res["result"] or {}).get("error", "")
    assert any("OperationalError" in r.message for r in caplog.records)

    # 2) Global state write error inside state.conn() logs and escalates rather than swallowing
    def broken_update(*args, **kwargs):
        with state.conn() as c:
            c.execute("INSERT INTO nonexistent_table VALUES (1)")

    with caplog.at_level(logging.ERROR, logger="amber.state"):
        with pytest.raises(sqlite3.OperationalError):
            broken_update()
    assert any("SQLite transaction failed; rolling back" in r.message for r in caplog.records)

    # 3) Verifier failure loading SQLite actions is logged and flagged instead of silently passing
    def broken_list_actions(_job_id):
        raise sqlite3.DatabaseError("database disk image is malformed")

    monkeypatch.setattr(state, "list_actions", broken_list_actions)
    rep_copy = dict(rep, needs_human=[])
    with caplog.at_level(logging.ERROR, logger="amber.verifier"):
        vres = verifier.verify_report(rep_copy, work_dir=str(ws))

    v = vres["verification"]
    assert any("database disk image is malformed" in f.get("reason", "") for f in v["failed"])
    assert any("database disk image is malformed" in h for h in rep_copy["needs_human"])
    assert any("Verifier failed reading SQLite actions" in r.message for r in caplog.records)


def test_corrupt_logs_and_approval_invalid_due_date_surfaced(ws, caplog, monkeypatch):
    # Corrupt sent.jsonl line & corrupt ingestion_log.json
    with open(os.path.join(str(ws), "sent.jsonl"), "w", encoding="utf-8") as f:
        f.write("{corrupt-json\n")
    with open(os.path.join(str(ws), "ingestion_log.json"), "w", encoding="utf-8") as f:
        f.write("{not-valid-json")

    with caplog.at_level(logging.WARNING, logger="amber"):
        warns = ingest.get_human_warnings(str(ws))
        assert len(warns) == 1 and "unreadable" in warns[0].lower()

        assert tools._sent_contains(action_id=99999) is False
        eml_p = os.path.join(str(ws), "bad_date.eml")
        with open(eml_p, "wb") as f:
            f.write(
                b"From: vendor@voltera.example\r\n"
                b"Subject: SUB-001 update\r\n"
                b"Date: 99-99-9999 invalid\r\n\r\n"
                b"ETA 2026-12-10\r\n"
            )
        imp = inbox_import.import_inbox(eml_p, work_dir=str(ws), day=1)
        assert any("email Date header" in w for w in imp["warnings"])

    # Invalid due_date reaching approval_context is logged and surfaced on lateness_status
    real_read_table = approvals.read_table

    def dirty_submittals(name):
        rows = real_read_table(name)
        if name == "submittals" and rows:
            rows = [dict(r) for r in rows]
            rows[0]["due_date"] = "not-a-date"
        return rows

    monkeypatch.setattr(approvals, "read_table", dirty_submittals)

    ag = Agent(OfflinePlanner)
    jid = ag.start_job(GOAL)
    act, _ = state.new_action(jid, "send_email", {"to": "submittals@voltera.example", "subject": "x", "body": "y", "submittal_id": "SUB-001", "round": 1}, "test", {"submittal_id": "SUB-001", "round": 1})
    state.update_action(act["id"], status="pending_approval")
    with caplog.at_level(logging.WARNING, logger="amber.approvals"):
        ctx = approvals.approval_context(state.get_action(act["id"]))
    assert "unknown (invalid due_date" in str(ctx["lateness_status"])
    assert any("Invalid due_date" in r.message for r in caplog.records)
