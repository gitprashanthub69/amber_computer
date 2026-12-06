"""CLI: python -m amber demo | reset | jobs | run "goal" [--day N] [--inbox-dir PATH] | import-inbox PATH | status JOB | plan JOB | approvals | ui | approvals-ui | pending | approve ID | reject ID | advance N | log JOB | verify-log [--job N]"""
import argparse, json
from functools import partial
from . import approvals, dataset, demo, events, inbox_import, render, state
from .agent import Agent, export_log, make_planner


def main():
    """CLI entrypoint for running demos, jobs, approvals, and inspecting audit logs."""
    render.ensure_utf8_stdio()
    ap = argparse.ArgumentParser(prog="amber")
    sub = ap.add_subparsers(dest="cmd", required=True)
    dm = sub.add_parser("demo")
    dm.add_argument("--planner", default="offline", choices=["offline", "auto", "llm"])
    dm.add_argument("--data-dir", default=None)
    dm.add_argument("--messy", action="store_true")
    dm.add_argument("--out-dir", default="outputs")
    rs = sub.add_parser("reset")
    rs.add_argument("--data-dir", default=None)
    rs.add_argument("--messy", action="store_true")
    sub.add_parser("jobs")
    r = sub.add_parser("run")
    r.add_argument("goal")
    r.add_argument("--job", type=int)
    r.add_argument("--planner", default="auto", choices=["auto", "offline", "llm"])
    r.add_argument("--crash-after", type=int, default=None)
    r.add_argument("--data-dir", default=None)
    r.add_argument("--inbox-dir", default=None, help="Optional directory or .eml/.mbox file to import before running")
    r.add_argument("--day", type=int, default=None, help="Advance simulation to day N before running")
    r.add_argument("--json", action="store_true", help="Print raw JSON report instead of brief")
    sub.add_parser("plan").add_argument("job", type=int)
    sub.add_parser("status").add_argument("job", type=int)
    ap_rev = sub.add_parser("approvals")
    ap_rev.add_argument("--job", type=int)
    ap_rev.add_argument("--approver", default=None)
    ap_ui = sub.add_parser("approvals-ui")
    ap_ui.add_argument("--port", type=int, default=8765)
    ap_ui.add_argument("--approver", default=None)
    ui_cmd = sub.add_parser("ui")
    ui_cmd.add_argument("--port", type=int, default=8765)
    ui_cmd.add_argument("--approver", default=None)
    sub.add_parser("pending")
    for n in ("approve", "reject"):
        p = sub.add_parser(n)
        p.add_argument("action_id", type=int)
        p.add_argument("--comment", default="")
        p.add_argument("--approver", default="cli")
    sub.add_parser("advance").add_argument("days", type=int)
    sub.add_parser("log").add_argument("job", type=int)
    vl = sub.add_parser("verify-log", help="Verify tamper-evident SHA-256 hash chain in SQLite actions")
    vl.add_argument("--job", type=int, default=None)
    vl.add_argument("--json", action="store_true")
    imp = sub.add_parser("import-inbox", help="Import .eml / .mbox files into workspace inbox and documents")
    imp.add_argument("path")
    imp.add_argument("--day", type=int, default=None)
    imp.add_argument("--replace", action="store_true")
    imp.add_argument("--json", action="store_true")
    a = ap.parse_args()
    if a.cmd == "demo":
        demo.run_demo(planner=a.planner, data_dir=a.data_dir, messy=a.messy, out_dir=a.out_dir)
        return
    state.init()
    if a.cmd == "reset":
        dataset.reset_workspace(messy=a.messy, data_dir=a.data_dir); state.init(); print("workspace reset (day 0)")
    elif a.cmd == "jobs":
        print(json.dumps([{"id": j["id"], "status": j["status"], "planner": j["planner"], "goal": j["goal"]}
                          for j in state.list_jobs()], indent=1))
    elif a.cmd == "run":
        if a.data_dir and not a.job:
            dataset.reset_workspace(data_dir=a.data_dir); state.init()
        if a.inbox_dir:
            inbox_import.import_inbox(a.inbox_dir)
        if a.day is not None:
            cur_day = state.day()
            if a.day < cur_day:
                raise SystemExit(f"Error: --day {a.day} is earlier than current workspace day {cur_day}; reset first.")
            if a.day > cur_day:
                events.advance(a.day - cur_day)
        ag = Agent(partial(make_planner, a.planner), crash_after=a.crash_after)
        job = a.job or ag.start_job(a.goal)
        rep = ag.run(job)
        render.write_brief_files(rep, out_dir="outputs")
        if a.json:
            print(json.dumps(rep, indent=1))
        else:
            render.print_brief(rep)
    elif a.cmd == "status":
        j = state.get_job(a.job)
        if not j:
            print(json.dumps({"error": "unknown job"}))
        else:
            rep = j.get("report") or {
                "job_id": j["id"],
                "goal": j.get("goal", ""),
                "as_of_day": state.day(),
                "planner": j.get("planner", ""),
                "summary": f"Job is {j['status']} (no report saved yet)",
            }
            render.print_brief(rep, title=f"Job #{j['id']} [{j['status']}]: {j.get('goal', '')}")
    elif a.cmd == "plan":
        print(json.dumps(state.get_plan(a.job), indent=1))
    elif a.cmd == "approvals":
        approvals.run_interactive_approvals(job_id=a.job, approver=a.approver)
    elif a.cmd in ("approvals-ui", "ui"):
        approvals.serve_approvals_ui(port=a.port, approver=a.approver)
    elif a.cmd == "pending":
        print(json.dumps([approvals.approval_context(p) for p in state.pending()], indent=1))
    elif a.cmd in ("approve", "reject"):
        print(json.dumps(Agent().decide(a.action_id, a.cmd == "approve", who=a.approver, comment=a.comment), indent=1, default=str))
    elif a.cmd == "advance":
        print("day", events.advance(a.days))
    elif a.cmd == "log":
        for row in export_log(a.job):
            print(row["id"], f"d{row['day']}", row["tool"], row["status"], row["reason"], row["notes"] or "")
    elif a.cmd == "verify-log":
        res = state.verify_action_chain(job_id=a.job)
        if a.json:
            print(json.dumps(res, indent=1))
        else:
            head_short = (res.get("head_hash") or "")[:12]
            if res["ok"]:
                extra = f" | job #{a.job} rows={res['job_rows']}" if a.job is not None else ""
                print(f"{res['status_label']}{extra} | head {head_short}")
            else:
                print(res["status_label"])
        if not res["ok"]:
            raise SystemExit(1)
    elif a.cmd == "import-inbox":
        res = inbox_import.import_inbox(a.path, day=a.day, replace=a.replace)
        if a.json:
            print(json.dumps(res, indent=1))
        else:
            print(f"Imported {res['imported']} email(s) (skipped dupes={res['skipped_duplicates']}, "
                  f"PDFs={len(res['extracted_pdfs'])}, warnings={len(res['warnings'])})")


if __name__ == "__main__":
    main()
