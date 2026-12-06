"""Tests for Phase 3.2 print-friendly one-page executive brief export (html|md|pdf)."""
import os
import subprocess
import sys
import threading
import urllib.request
from http.server import HTTPServer
import pytest
from pypdf import PdfReader
from amber import dataset, render, state, ui
from amber.agent import Agent
from amber.planner import OfflinePlanner


@pytest.fixture
def ws(tmp_path, monkeypatch):
    monkeypatch.setenv("AMBER_WORK", str(tmp_path))
    dataset.reset_workspace()
    state.init()
    return tmp_path


def test_cli_brief_export_html_md_pdf_and_cockpit_endpoint(ws, tmp_path):
    ag = Agent(OfflinePlanner)
    jid = ag.start_job("Chase every submittal more than a week late and tell me which put the schedule at risk")
    rep = ag.run_until_settled(jid, lambda p: (True, "ok"))

    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    py_path = root + (os.pathsep + os.environ["PYTHONPATH"] if os.environ.get("PYTHONPATH") else "")
    env = dict(os.environ, AMBER_WORK=str(ws), PYTHONPATH=py_path)

    out_html = tmp_path / "exec_brief.html"
    out_md = tmp_path / "exec_brief.md"
    out_pdf = tmp_path / "exec_brief.pdf"

    for fmt, target in (("html", out_html), ("md", out_md), ("pdf", out_pdf)):
        p = subprocess.run(
            [sys.executable, "-m", "amber", "brief", "--job", str(jid), "--format", fmt, "--out", str(target)],
            cwd=root, env=env, capture_output=True, text=True, check=False,
        )
        assert p.returncode == 0, p.stderr
        assert target.exists() and target.stat().st_size > 100

    html_txt = out_html.read_text(encoding="utf-8")
    assert "@page" in html_txt and "@media print" in html_txt and "Audit chain: intact" in html_txt

    md_txt = out_md.read_text(encoding="utf-8")
    assert f"Job #{jid}" in md_txt and "Audit chain: intact" in md_txt

    pdf_reader = PdfReader(str(out_pdf))
    assert len(pdf_reader.pages) >= 1
    pdf_txt = "\n".join(pg.extract_text() or "" for pg in pdf_reader.pages)
    assert "AMBER BRIEF" in pdf_txt and "Audit chain: intact" in pdf_txt

    # Cockpit /api/brief endpoint exports HTML, MD, and valid PDF bytes
    srv = HTTPServer(("127.0.0.1", 0), ui.make_cockpit_handler(approver="pm@test.local"))
    port = srv.server_address[1]
    t = threading.Thread(target=srv.serve_forever, daemon=True)
    t.start()
    try:
        for fmt, magic in (("html", b"<!doctype html>"), ("md", b"# Amber Brief"), ("pdf", b"%PDF-1.4")):
            with urllib.request.urlopen(f"http://127.0.0.1:{port}/api/brief?job={jid}&format={fmt}", timeout=10) as resp:
                raw = resp.read()
                assert raw.startswith(magic)
    finally:
        srv.shutdown()
        srv.server_close()
