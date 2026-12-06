"""Hand-computed tests for Phase 3.1 deterministic what_if_schedule simulator (specialist, tool, CLI, MCP, UI)."""
import json
import os
import subprocess
import sys
import threading
import urllib.request
from http.server import HTTPServer
import pytest
from amber import dataset, specialists, state, ui
from amber.tools import TOOLS


@pytest.fixture
def ws(tmp_path, monkeypatch):
    monkeypatch.setenv("AMBER_WORK", str(tmp_path))
    dataset.reset_workspace()
    state.init()
    return tmp_path


def test_what_if_hand_computed_transitions_and_read_only(ws):
    sub_before = (ws / "submittals.csv").read_text(encoding="utf-8")
    sch_before = (ws / "schedule.csv").read_text(encoding="utf-8")

    # SUB-004 Day 0: ret=7, rev=14, lead=160 -> arrive=181, need=185, float=7 -> ok (slack=+4, float_left=7)
    # 1) +10d slip -> arrive=191 -> slack=-6, consumes_float, float_left=1 (7 + (-6))
    r10 = specialists.what_if_schedule({"submittal_id": "SUB-004", "slip_days": 10})
    it10 = r10["items"][0]
    assert it10["before"]["level"] == "ok" and it10["before"]["slack_days"] == 4 and it10["before"]["float_left_days"] == 7
    assert it10["after"]["level"] == "consumes_float" and it10["after"]["slack_days"] == -6 and it10["after"]["float_left_days"] == 1
    assert it10["turned_amber"] is True and it10["turned_red"] is False

    # 2) +15d slip -> arrive=196 -> slack=-11, delays_activity (RED), float_left=-4 (7 - 11)
    r15 = specialists.what_if_schedule({"submittal_id": "SUB-004", "slip_days": 15})
    it15 = r15["items"][0]
    assert it15["after"]["level"] == "delays_activity" and it15["after"]["slack_days"] == -11 and it15["after"]["float_left_days"] == -4
    assert it15["turned_red"] is True and "SUB-004" in r15["newly_red"]

    # 3) SUB-001 Day 0: slack=-1, consumes_float, float_left=4 -> +10d -> slack=-11, float_left=-6, turns RED
    r_sub1 = specialists.what_if_schedule({"submittal_id": "SUB-001", "slip_days": 10})
    it1 = r_sub1["items"][0]
    assert it1["before"]["level"] == "consumes_float" and it1["before"]["float_left_days"] == 4
    assert it1["after"]["level"] == "delays_activity" and it1["after"]["slack_days"] == -11 and it1["after"]["float_left_days"] == -6
    assert it1["turned_red"] is True

    # 4) Lead time override (160 -> 180) on SUB-004 -> arrive=201, slack=-16, float_left=-9, turns RED
    r_lt = specialists.what_if_schedule({"submittal_id": "SUB-004", "lead_time_days": 180})
    assert r_lt["items"][0]["after"]["slack_days"] == -16
    assert r_lt["items"][0]["after"]["float_left_days"] == -9
    assert r_lt["items"][0]["turned_red"] is True

    # 5) Activity ACT-040 slip by 21 days -> need shifts from 185 to 164 -> slack = 164 - 181 = -17, float_left = -10
    r_act = specialists.what_if_schedule({"activity_id": "ACT-040", "activity_slip_days": 21})
    assert r_act["items"][0]["after"]["slack_days"] == -17
    assert r_act["items"][0]["after"]["float_left_days"] == -10
    assert r_act["items"][0]["turned_red"] is True

    # 6) Planner tool call works deterministically & workspace tables stayed read-only
    tool_res = TOOLS["call_specialist"].fn(name="what_if_schedule", input={"submittal_id": "SUB-004", "slip_days": 10})
    assert tool_res["data"]["items"][0]["after"]["slack_days"] == -6
    assert (ws / "submittals.csv").read_text(encoding="utf-8") == sub_before
    assert (ws / "schedule.csv").read_text(encoding="utf-8") == sch_before


def test_what_if_cli_mcp_and_cockpit_api(ws, monkeypatch):
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    py_path = root + (os.pathsep + os.environ["PYTHONPATH"] if os.environ.get("PYTHONPATH") else "")
    env = dict(os.environ, AMBER_WORK=str(ws), PYTHONPATH=py_path)

    # 1) CLI: python -m amber whatif SUB-004 --slip 10 --json
    cli_p = subprocess.run(
        [sys.executable, "-m", "amber", "whatif", "SUB-004", "--slip", "10", "--json"],
        cwd=root, env=env, capture_output=True, text=True, check=False,
    )
    assert cli_p.returncode == 0, cli_p.stderr
    cli_res = json.loads(cli_p.stdout)
    assert cli_res["items"][0]["after"]["slack_days"] == -6

    # 2) MCP stdio transport via specialists_mcp.py
    monkeypatch.setenv("AMBER_SPECIALISTS_MCP", "1")
    mcp_res = TOOLS["call_specialist"].fn(name="what_if_schedule", input={"submittal_id": "SUB-001", "slip_days": 10})
    assert mcp_res["data"]["transport"] == "mcp-stdio"
    assert "SUB-001" in mcp_res["data"]["newly_red"]
    monkeypatch.delenv("AMBER_SPECIALISTS_MCP", raising=False)

    # 3) Cockpit HTTP API: POST /api/whatif
    srv = HTTPServer(("127.0.0.1", 0), ui.make_cockpit_handler(approver="pm@test.local"))
    port = srv.server_address[1]
    t = threading.Thread(target=srv.serve_forever, daemon=True)
    t.start()
    try:
        req = urllib.request.Request(
            f"http://127.0.0.1:{port}/api/whatif",
            data=json.dumps({"submittal_id": "SUB-001", "slip_days": 10}).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=10) as resp:
            body = json.loads(resp.read().decode("utf-8"))
        assert body["ok"] is True
        assert body["result"]["items"][0]["turned_red"] is True
    finally:
        srv.shutdown()
        srv.server_close()
