"""MCP orchestrator/specialist stdio servers and Cockpit Web UI tests."""
import asyncio
import json
import os
import sys
import pytest
from amber import state, events, approvals
from amber.agent import Agent, SimulatedCrash
from amber.planner import OfflinePlanner
from amber.tools import TOOLS
from helpers import GOAL


def test_mcp_server_stdio_end_to_end(ws):
    from mcp import ClientSession, StdioServerParameters
    from mcp.client.stdio import stdio_client

    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    env = {**os.environ, "AMBER_WORK": str(ws)}

    async def run_mcp():
        params = StdioServerParameters(command=sys.executable, args=[os.path.join(root, "mcp_server.py")], env=env)
        async with stdio_client(params) as (read, write):
            async with ClientSession(read, write) as session:
                await session.initialize()
                tools = await session.list_tools()
                names = {t.name for t in tools.tools}
                assert {"run_job", "list_jobs", "job_plan", "pending_approvals",
                        "approve_action", "job_status", "action_log", "advance_simulated_days"} <= names
                res = await session.call_tool("run_job", {"goal": GOAL, "planner": "offline"})
                payload = json.loads(res.content[0].text)
                assert payload["job_id"] >= 1 and len(payload["pending_approvals"]) == 9
                aid = payload["pending_approvals"][0]["action_id"]
                pend = json.loads((await session.call_tool("pending_approvals", {"job_id": payload["job_id"]})).content[0].text)
                assert pend["count"] == 9
                dec = json.loads((await session.call_tool("approve_action", {"action_id": aid, "approve": True, "comment": "ok"})).content[0].text)
                assert dec["status"] == "done"
                plan = json.loads((await session.call_tool("job_plan", {"job_id": payload["job_id"]})).content[0].text)
                assert len(plan["steps"]) == 3
                log = json.loads((await session.call_tool("action_log", {"job_id": payload["job_id"]})).content[0].text)
                assert log["count"] >= 10

    asyncio.run(run_mcp())

def test_mcp_server_banner_and_clean_keyboard_interrupt(ws, capsys, monkeypatch):
    import subprocess
    import mcp_server

    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    p = subprocess.run(
        [sys.executable, os.path.join(root, "mcp_server.py")],
        cwd=root,
        env={**os.environ, "AMBER_WORK": str(ws)},
        stdin=subprocess.DEVNULL,
        capture_output=True,
        text=True,
        timeout=15,
        check=False,
    )
    assert p.returncode == 0
    assert "Amber MCP server ready (stdio, 8 tools); waiting for client" in p.stderr
    assert p.stdout == ""
    assert "Traceback" not in p.stderr

    def _raise_kb():
        raise KeyboardInterrupt()

    monkeypatch.setattr(mcp_server.mcp, "run", _raise_kb)
    mcp_server.main()
    err = capsys.readouterr().err
    assert "Amber MCP server ready (stdio, 8 tools); waiting for client" in err

def test_approvals_ui_busy_port_exits_nonzero_with_helpful_error(ws):
    import subprocess
    from http.server import BaseHTTPRequestHandler, HTTPServer

    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    blocker = HTTPServer(("127.0.0.1", 0), BaseHTTPRequestHandler)
    busy_port = blocker.server_port
    try:
        p = subprocess.run(
            [sys.executable, "-m", "amber.cli", "approvals-ui", "--port", str(busy_port)],
            cwd=root,
            env={**os.environ, "AMBER_WORK": str(ws)},
            capture_output=True,
            text=True,
            timeout=15,
            check=False,
        )
    finally:
        blocker.server_close()

    assert p.returncode != 0
    combined = p.stdout + p.stderr
    assert f"Port {busy_port} busy; try --port {busy_port + 1}" in combined
    assert "Traceback" not in combined

def test_specialist_mcp_server_and_client_routing(ws, monkeypatch):
    import subprocess
    from mcp import ClientSession, StdioServerParameters
    from mcp.client.stdio import stdio_client

    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    # 1. Verify banner & clean EOF exit
    p = subprocess.run(
        [sys.executable, os.path.join(root, "specialists_mcp.py")],
        cwd=root,
        env={**os.environ, "AMBER_WORK": str(ws)},
        stdin=subprocess.DEVNULL,
        capture_output=True,
        text=True,
        timeout=15,
        check=False,
    )
    assert p.returncode == 0
    assert "Amber Specialists MCP server ready (stdio, 6 tools); waiting for client" in p.stderr

    # 2. Route Agent specialist calls through specialists_mcp.py via AMBER_SPECIALISTS_MCP=1
    monkeypatch.setenv("AMBER_SPECIALISTS_MCP", "1")
    res_sp = TOOLS["call_specialist"].fn(name="spec_compliance", input={"package_id": "PKG-SG480"})
    assert res_sp["data"]["transport"] == "mcp-stdio"
    assert any(it["quote_id"] == "Q-01" and it["overall_status"] == "non_compliant" for it in res_sp["data"]["items"])

    # 3. Direct stdio test of specialists_mcp.py + full walkthrough script
    async def check_sp_mcp():
        params = StdioServerParameters(command=sys.executable, args=[os.path.join(root, "specialists_mcp.py")],
                                       env={**os.environ, "AMBER_WORK": str(ws)})
        async with stdio_client(params) as (r, w):
            async with ClientSession(r, w) as sess:
                await sess.initialize()
                t = await sess.list_tools()
                assert {x.name for x in t.tools} == {
                    "schedule_risk", "delivery_shortfall", "spec_compliance", "bid_and_lead_time", "historical_lead_time", "what_if_schedule"
                }

    asyncio.run(check_sp_mcp())
    monkeypatch.delenv("AMBER_SPECIALISTS_MCP", raising=False)
    sys.path.insert(0, os.path.join(root, "scripts"))
    import mcp_client_demo
    walk = asyncio.run(mcp_client_demo.run_walkthrough(planner="offline", work_dir=str(ws), specialists_mcp=False))
    assert walk["job_id"] >= 1 and walk["pending_initial"] == 9 and walk["action_log_count"] >= 15

def test_cockpit_ui_api_run_crash_resume_decide_and_citation_inspector(ws):
    import threading
    import urllib.request
    from http.server import HTTPServer
    from amber import ui

    srv = HTTPServer(("127.0.0.1", 0), ui.make_cockpit_handler("cockpit-pm"))
    t = threading.Thread(target=srv.serve_forever, daemon=True)
    t.start()
    base = f"http://127.0.0.1:{srv.server_address[1]}"

    def post_json(path, payload):
        req = urllib.request.Request(
            base + path,
            data=json.dumps(payload).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        return json.loads(urllib.request.urlopen(req).read().decode("utf-8"))

    def get_json(path):
        return json.loads(urllib.request.urlopen(base + path).read().decode("utf-8"))

    try:
        st0 = get_json("/api/state")
        assert st0["day"] == 0 and st0["duplicates"] == 0
        assert any(d["filename"] == "Q-01_Voltera_Switchgear_Co_Quote.pdf" for d in st0["documents"])

        # Crash mid-job -> Resume from SQLite -> 0 duplicates
        cr = post_json("/api/run", {"goal": GOAL, "planner": "offline", "crash_after": 5})
        assert cr["crashed"] is True and cr["job_id"] >= 1
        res = post_json("/api/run", {"job_id": cr["job_id"], "planner": "offline"})
        assert res["crashed"] is False
        assert res["report"]["verification"]["failed"] == []

        det = get_json(f"/api/job?id={cr['job_id']}")
        assert len(det["plan_steps"]) == 3 and det["brief_data"]["do_today"]

        # Clickable citation inspector: CSV row, PDF page, path-traversal guard
        csv_src = get_json("/api/source?cite=" + urllib.parse.quote("submittals.csv:row 3"))
        assert csv_src["ok"] and csv_src["kind"] == "table"
        assert any(r["highlighted"] and r["row"] == 3 for r in csv_src["rows"])

        pdf_src = get_json("/api/source?cite=" + urllib.parse.quote("Q-01_Voltera_Switchgear_Co_Quote.pdf:page 2"))
        assert pdf_src["ok"] and pdf_src["kind"] == "pdf"
        assert "42 kAIC" in pdf_src["text"]

        bad_src = get_json("/api/source?cite=" + urllib.parse.quote("../../.env"))
        assert bad_src["ok"] is False

        # Approve 1 email via Cockpit API -> verify .eml outbox & day advance + inbox citation
        st1 = get_json("/api/state")
        aid = st1["pending_approvals"][0]["action_id"]
        dec = post_json("/api/decide", {"action_id": aid, "decision": "approve", "comment": "cockpit ok"})
        assert dec["ok"] and dec["result"]["status"] == "done"

        st2 = get_json("/api/state")
        assert st2["emails_sent"] == 1 and st2["duplicates"] == 0 and len(st2["outbox"]) == 1
        eml_res = get_json("/api/outbox?file=" + urllib.parse.quote(st2["outbox"][0]))
        assert eml_res["ok"] and "Subject:" in eml_res["content"]

        adv = post_json("/api/advance", {"days": 3})
        assert adv["day"] == 3
        em_src = get_json("/api/source?cite=" + urllib.parse.quote("inbox.jsonl:EM-1-0"))
        assert em_src["ok"] and em_src["kind"] == "inbox"
    finally:
        srv.shutdown()
        srv.server_close()
