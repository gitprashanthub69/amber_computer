"""Tests for Phase 2.1 real .eml / .mbox mailbox importer and tests/foreign_inbox fixtures."""
import os
import subprocess
import sys
import pytest
from amber import dataset, documents, inbox_import, state
from amber.agent import Agent
from amber.planner import OfflinePlanner
from amber.tools import TOOLS

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))


@pytest.fixture
def ws(tmp_path, monkeypatch):
    monkeypatch.setenv("AMBER_WORK", str(tmp_path))
    dataset.reset_workspace()
    state.init()
    return tmp_path


def test_import_foreign_inbox_eml_mbox_stripping_ooo_pdf_and_mapping(ws):
    res = inbox_import.import_inbox(HERE, work_dir=str(ws), day=0)
    assert res["imported"] == 4
    assert res["skipped_duplicates"] == 0
    assert "Voltera_Rev1_Submittal.pdf" in res["extracted_pdfs"]
    assert (ws / "documents" / "Voltera_Rev1_Submittal.pdf").exists()

    # Check extracted PDF is readable cleanly via read_document
    pdf_doc = TOOLS["read_document"].fn(filename="Voltera_Rev1_Submittal.pdf", page=1)
    assert "65 kAIC" in pdf_doc["data"]["pages"][0]["text"]

    by_src = {r["imported_from"]: r for r in res["records"]}

    # 1) Multipart .eml: quoted thread + signature stripped, SUB-001 mapped cleanly
    em1 = by_src["01_multipart_quote_and_pdf.eml"]
    assert em1["submittal_id"] == "SUB-001"
    assert em1["mapping"]["confidence"] >= 0.9
    assert "2026-12-08" in em1["body"]
    assert "Quoted old history" not in em1["body"]
    assert "On Mon, Nov 30" not in em1["body"]
    assert "Best regards, Marcus" not in em1["body"]

    # 2) Header-flagged Auto-Submitted OOO ignored cleanly even without literal 'out of office' phrase
    em2 = by_src["02_ooo_autoreply.eml"]
    assert em2["auto_reply"] is True

    # 3) Mbox message 1: sender email maps cleanly to single open submittal SUB-017 without explicit ID
    em3 = by_src["03_messy_archive.mbox#1"]
    assert em3["submittal_id"] == "SUB-017"
    assert em3["mapping"]["confidence"] >= 0.85

    # 4) Mbox message 2: unknown sender with no IDs flags ambiguous mapping & escalates to human
    em4 = by_src["03_messy_archive.mbox#2"]
    assert em4["mapping"]["ambiguous"] is True
    assert em4["mapping"]["confidence"] < 0.7
    assert any("03_messy_archive.mbox#2" in w for w in res["warnings"])

    # Re-importing the exact same folder is idempotent (0 new duplicates)
    res2 = inbox_import.import_inbox(HERE, work_dir=str(ws), day=0)
    assert res2["imported"] == 0 and res2["skipped_duplicates"] == 4

    # Downstream read_inbox respects OOO header flag and extracted evidence spans
    ibx = TOOLS["read_inbox"].fn()["data"]["emails"]
    by_eid = {e["id"]: e for e in ibx}
    assert by_eid[em2["id"]]["parsed"]["ignored"] is True
    assert by_eid[em2["id"]]["parsed"]["ignore_reason"] == "out_of_office"
    assert by_eid[em1["id"]]["parsed"]["eta"] == "2026-12-08"

    # Agent picks up inbox import human warnings cleanly in report needs_human
    ag = Agent(OfflinePlanner)
    rep = ag.run(ag.start_job("Chase every submittal more than a week late and report risks"))
    assert any("03_messy_archive.mbox#2" in h for h in rep["needs_human"])


def test_cli_import_inbox_and_run_inbox_dir_flag(tmp_path):
    ws1 = tmp_path / "ws1"
    py_path = ROOT + (os.pathsep + os.environ["PYTHONPATH"] if os.environ.get("PYTHONPATH") else "")
    env1 = dict(os.environ, AMBER_WORK=str(ws1), PYTHONPATH=py_path)

    r_rst = subprocess.run([sys.executable, "-m", "amber", "reset"], cwd=ROOT, env=env1, capture_output=True, text=True, check=False)
    assert r_rst.returncode == 0, r_rst.stderr

    r_imp = subprocess.run(
        [sys.executable, "-m", "amber", "import-inbox", HERE, "--json"],
        cwd=ROOT, env=env1, capture_output=True, text=True, check=False,
    )
    assert r_imp.returncode == 0, r_imp.stderr

    ws2 = tmp_path / "ws2"
    env2 = dict(os.environ, AMBER_WORK=str(ws2), PYTHONPATH=py_path)
    subprocess.run([sys.executable, "-m", "amber", "reset"], cwd=ROOT, env=env2, capture_output=True, text=True, check=True)
    r_run = subprocess.run(
        [sys.executable, "-m", "amber", "run", "Chase every submittal more than a week late and report risks",
         "--planner", "offline", "--inbox-dir", HERE, "--json"],
        cwd=ROOT, env=env2, capture_output=True, text=True, check=False,
    )
    assert r_run.returncode == 0, r_run.stderr
    assert "Voltera_Rev1_Submittal.pdf" in os.listdir(ws2 / "documents")
