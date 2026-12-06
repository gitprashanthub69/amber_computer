"""End-to-end live MCP client walkthrough: Amber host -> mcp_server.py -> specialists_mcp.py.
Usage: python scripts/mcp_client_demo.py [--planner offline|llm|auto]"""
import argparse
import asyncio
import json
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client
from amber import config, dataset


async def run_walkthrough(planner: str = "offline", work_dir: str | None = None, specialists_mcp: bool = True):
    wd = work_dir or config.work()
    os.environ["AMBER_WORK"] = wd
    env = {**os.environ, "AMBER_WORK": wd}
    if specialists_mcp:
        env["AMBER_SPECIALISTS_MCP"] = "1"

    dataset.reset_workspace()

    # 1. Inspect Track 1.2 Specialist MCP server tools
    if specialists_mcp:
        sp_params = StdioServerParameters(command=sys.executable, args=[os.path.join(ROOT, "specialists_mcp.py")], env=env)
        async with stdio_client(sp_params) as (r_sp, w_sp):
            async with ClientSession(r_sp, w_sp) as sp_sess:
                await sp_sess.initialize()
                sp_tools = await sp_sess.list_tools()
                print("1. Connected to specialists_mcp.py -> tools:", [t.name for t in sp_tools.tools])
                spec_res = json.loads((await sp_sess.call_tool("spec_compliance", {"package_id": "PKG-SG480"})).content[0].text)
                print("   MCP spec_compliance(PKG-SG480):", [(it["quote_id"], it["overall_status"]) for it in spec_res["items"]])

    # 2. Connect to Amber orchestrator MCP server (mcp_server.py)
    main_params = StdioServerParameters(command=sys.executable, args=[os.path.join(ROOT, "mcp_server.py")], env=env)
    async with stdio_client(main_params) as (r_main, w_main):
        async with ClientSession(r_main, w_main) as sess:
            await sess.initialize()
            tools = await sess.list_tools()
            print(f"2. Connected to mcp_server.py -> {len(tools.tools)} tools:", [t.name for t in tools.tools])

            # 3. Hand Amber a plain-English chase job over MCP
            goal = "Chase every submittal more than a week late and tell me which ones put the schedule at risk"
            rep = json.loads((await sess.call_tool("run_job", {"goal": goal, "planner": planner})).content[0].text)
            jid = rep["job_id"]
            st0 = json.loads((await sess.call_tool("job_status", {"job_id": jid})).content[0].text)
            print(f"3. MCP run_job -> Job #{jid} status={st0['status']} conf={rep['confidence']} verifier={rep['verification']['passed']}/{rep['verification']['checked']}")

            # 4. Inspect pending approvals and approve #1 via MCP
            pend = json.loads((await sess.call_tool("pending_approvals", {"job_id": jid})).content[0].text)
            print(f"4. MCP pending_approvals -> count={pend['count']}")
            if pend["pending"]:
                first = pend["pending"][0]
                dec = json.loads((await sess.call_tool("approve_action", {
                    "action_id": first["action_id"],
                    "approve": True,
                    "comment": "approved over MCP host",
                })).content[0].text)
                print(f"   MCP approve_action #{first['action_id']} -> status={dec['status']} to={dec.get('result', {}).get('to')}")

            # 5. Advance 3 simulated days and resume same job via MCP
            adv = json.loads((await sess.call_tool("advance_simulated_days", {"days": 3})).content[0].text)
            print(f"5. MCP advance_simulated_days(3) -> day={adv['as_of_day']}")
            rep3 = json.loads((await sess.call_tool("run_job", {"goal": goal, "job_id": jid, "planner": planner})).content[0].text)
            st3 = json.loads((await sess.call_tool("job_status", {"job_id": jid})).content[0].text)
            print(f"   Resumed Day 3 summary: {rep3['summary'][:100]}")
            print(f"   What changed:\n{st3['what_changed']}")

            # 6. Inspect audit log over MCP
            log = json.loads((await sess.call_tool("action_log", {"job_id": jid})).content[0].text)
            print(f"6. MCP action_log -> {log['count']} audited records")
            return {"job_id": jid, "pending_initial": pend["count"], "action_log_count": log["count"]}


def main():
    ap = argparse.ArgumentParser(description="Live stdio MCP client walkthrough for Amber Computer.")
    ap.add_argument("--planner", default="offline", choices=["offline", "auto", "llm"])
    ap.add_argument("--no-specialist-mcp", action="store_true")
    a = ap.parse_args()
    asyncio.run(run_walkthrough(planner=a.planner, specialists_mcp=not a.no_specialist_mcp))


if __name__ == "__main__":
    main()
