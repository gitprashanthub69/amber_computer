"""Amber Computer as an MCP server (stdio). Other agents (e.g. Amber) can hand it jobs.
Run: python mcp_server.py   |   Claude Desktop/Code: add as a stdio server with command `python mcp_server.py`."""
import os
import sys
from functools import partial
from mcp.server.fastmcp import FastMCP
from amber import dataset, state, events, diff, render
from amber.agent import Agent, export_log, make_planner

mcp = FastMCP("amber-computer")


def _ensure_ready():
    work = dataset.config.work()
    if not os.path.exists(os.path.join(work, "submittals.csv")) or not os.path.exists(os.path.join(work, "quotes.csv")):
        dataset.reset_workspace()
    state.init()


_ensure_ready()


@mcp.tool()
def run_job(goal: str, job_id: int = 0, planner: str = "auto", data_dir: str = "") -> dict:
    """Start (or resume with job_id) a construction procurement job described in plain English.
    Optional data_dir seeds the workspace from a custom CSV/XLSX directory for fresh jobs.
    Returns structured JSON with confidence, sources, plan, findings, needs_human, and pending_approvals.
    Irreversible actions (sending email) are queued until approve_action is called."""
    if data_dir and not job_id:
        dataset.reset_workspace(data_dir=data_dir)
    _ensure_ready()
    ag = Agent(partial(make_planner, planner))
    return ag.run(job_id or ag.start_job(goal))


@mcp.tool()
def list_jobs() -> dict:
    """List all jobs tracked in SQLite with status and day."""
    _ensure_ready()
    jobs = [{"job_id": j["id"], "goal": j["goal"], "status": j["status"],
             "planner": j["planner"], "created_day": j["created_day"]}
            for j in state.list_jobs()]
    return {"count": len(jobs), "jobs": jobs}


@mcp.tool()
def job_plan(job_id: int) -> dict:
    """Return the persisted multi-day plan steps for a job."""
    _ensure_ready()
    steps = state.get_plan(job_id)
    return {"job_id": job_id, "steps": steps}


@mcp.tool()
def pending_approvals(job_id: int = 0) -> dict:
    """List irreversible actions waiting for a human decision."""
    _ensure_ready()
    rows = state.pending(job_id or None)
    items = [{"action_id": p["id"], "job_id": p["job_id"], "tool": p["tool"], "args": p["args"], "reason": p["reason"]}
             for p in rows]
    return {"count": len(items), "pending": items}


@mcp.tool()
def approve_action(action_id: int, approve: bool, comment: str = "") -> dict:
    """Approve (executes it) or reject a pending irreversible action."""
    _ensure_ready()
    return Agent().decide(action_id, approve, who="mcp-caller", comment=comment)


@mcp.tool()
def job_status(job_id: int) -> dict:
    """Latest saved report, persisted plan, rendered brief ('brief_text'), day-over-day diff ('what_changed'), and status for a job."""
    _ensure_ready()
    j = state.get_job(job_id)
    if not j:
        return {"error": "unknown job"}
    rep = j.get("report") or {}
    c_diff = rep.get("changes_since_last_run")
    return {
        "status": j["status"],
        "plan": state.get_plan(job_id),
        "brief_text": render.render_brief(rep) if rep else "",
        "what_changed": diff.format_what_changed(c_diff),
        "changes_since_last_run": c_diff,
        "report": rep,
    }


@mcp.tool()
def action_log(job_id: int) -> dict:
    """Full audit trail: every tool and specialist call with reason, status, approver and sources."""
    _ensure_ready()
    rows = export_log(job_id)
    return {"job_id": job_id, "count": len(rows), "actions": rows}


@mcp.tool()
def advance_simulated_days(days: int) -> dict:
    """Demo only: move the simulated clock forward and inject scripted vendor replies/outages."""
    _ensure_ready()
    return {"as_of_day": events.advance(days)}


def main():
    """Start Amber FastMCP stdio server and exit cleanly on KeyboardInterrupt."""
    print("Amber MCP server ready (stdio, 8 tools); waiting for client", file=sys.stderr, flush=True)
    try:
        mcp.run()
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
