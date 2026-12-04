"""CLI: python -m amber.cli reset | jobs | run "goal" | plan JOB | pending | approve ID | reject ID | advance N | log JOB"""
import argparse, json
from functools import partial
from . import dataset, state, events
from .agent import Agent, export_log, make_planner


def main():
    ap = argparse.ArgumentParser(prog="amber")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("reset")
    sub.add_parser("jobs")
    r = sub.add_parser("run")
    r.add_argument("goal")
    r.add_argument("--job", type=int)
    r.add_argument("--planner", default="auto", choices=["auto", "offline", "llm"])
    sub.add_parser("plan").add_argument("job", type=int)
    sub.add_parser("pending")
    for n in ("approve", "reject"):
        p = sub.add_parser(n)
        p.add_argument("action_id", type=int)
        p.add_argument("--comment", default="")
    sub.add_parser("advance").add_argument("days", type=int)
    sub.add_parser("log").add_argument("job", type=int)
    a = ap.parse_args()
    state.init()
    if a.cmd == "reset":
        dataset.reset_workspace(); state.init(); print("workspace reset (day 0)")
    elif a.cmd == "jobs":
        print(json.dumps([{"id": j["id"], "status": j["status"], "planner": j["planner"], "goal": j["goal"]}
                          for j in state.list_jobs()], indent=1))
    elif a.cmd == "run":
        ag = Agent(partial(make_planner, a.planner))
        job = a.job or ag.start_job(a.goal)
        print(json.dumps(ag.run(job), indent=1))
    elif a.cmd == "plan":
        print(json.dumps(state.get_plan(a.job), indent=1))
    elif a.cmd == "pending":
        print(json.dumps([{"id": p["id"], "job_id": p["job_id"], "tool": p["tool"], "args": p["args"], "reason": p["reason"]}
                          for p in state.pending()], indent=1))
    elif a.cmd in ("approve", "reject"):
        print(json.dumps(Agent().decide(a.action_id, a.cmd == "approve", who="cli", comment=a.comment), indent=1, default=str))
    elif a.cmd == "advance":
        print("day", events.advance(a.days))
    elif a.cmd == "log":
        for row in export_log(a.job):
            print(row["id"], f"d{row['day']}", row["tool"], row["status"], row["reason"], row["notes"] or "")


if __name__ == "__main__":
    main()
