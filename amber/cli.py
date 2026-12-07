"""CLI: python -m amber demo | reset | jobs | run "goal" [--day N] [--inbox-dir PATH] | import-inbox PATH | whatif [SUB/ACT] --slip N | brief --job N | doctor [--json] | status JOB | plan JOB | approvals | ui | approvals-ui | pending | approve ID | reject ID | advance N | log JOB | verify-log [--job N]"""
import argparse, json
from functools import partial
from . import __version__, approvals, dataset, demo, doctor, events, inbox_import, render, specialists, state
from .agent import Agent, export_log, make_planner


def main():
    """CLI entrypoint for running demos, jobs, approvals, and inspecting audit logs."""
    render.ensure_utf8_stdio()
    ap = argparse.ArgumentParser(prog="amber")
    ap.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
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
    wi = sub.add_parser("whatif", help="Simulate schedule impact of submittal/activity slip or lead-time change")
    wi.add_argument("target", nargs="?", default="", help="Optional submittal ID (SUB-...) or activity ID (ACT-...)")
    wi.add_argument("--submittal", default="")
    wi.add_argument("--activity", default="")
    wi.add_argument("--slip", type=int, default=0, help="Submittal delay in days")
    wi.add_argument("--lead-time", type=int, default=None, help="Override vendor lead_time_days")
    wi.add_argument("--activity-slip", type=int, default=0, help="Pull activity needed_on_site earlier by N days")
    wi.add_argument("--working-days", action="store_true")
    wi.add_argument("--json", action="store_true")
    br = sub.add_parser("brief", help="Export a print-friendly one-page brief (html|md|pdf)")
    br.add_argument("--job", type=int, required=True)
    br.add_argument("--format", default="html", choices=["html", "md", "pdf"])
    br.add_argument("--out", default="", help="Optional output file path (or '-' for html/md stdout)")
    dr = sub.add_parser("doctor", help="Check Python, dependencies, provider config, workspace, MCP, and audit chain")
    dr.add_argument("--json", action="store_true")
    a = ap.parse_args()
    if a.cmd == "demo":
        demo.run_demo(planner=a.planner, data_dir=a.data_dir, messy=a.messy, out_dir=a.out_dir)
        return
    if a.cmd == "doctor":
        res = doctor.run_doctor()
        if a.json:
            print(json.dumps(res, indent=1))
        else:
            print(doctor.format_doctor_report(res))
        if not res["ok"]:
            raise SystemExit(1)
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
    elif a.cmd == "whatif":
        tgt = (a.target or "").strip().upper()
        sid = a.submittal or (tgt if tgt.startswith("SUB-") else "")
        aid = a.activity or (tgt if tgt.startswith("ACT-") else "")
        res = specialists.what_if_schedule({
            "submittal_id": sid,
            "activity_id": aid,
            "slip_days": a.slip,
            "lead_time_days": a.lead_time,
            "activity_slip_days": a.activity_slip,
            "use_working_days": a.working_days,
        })
        if a.json:
            print(json.dumps(res, indent=1))
        else:
            print(res["summary"])
            for it in res["items"][:15]:
                b, af = it["before"], it["after"]
                tag = " [NEW RED]" if it["turned_red"] else (" [NEW AMBER]" if it["turned_amber"] else "")
                print(
                    f"  {it['submittal_id']:<8} {b.get('level')}(slack={b.get('slack_days')}, float_left={b.get('float_left_days')}) -> "
                    f"{af.get('level')}(slack={af.get('slack_days')}, float_left={af.get('float_left_days')}){tag}"
                )
    elif a.cmd == "brief":
        j = state.get_job(a.job)
        if not j:
            raise SystemExit(f"Error: unknown job #{a.job}")
        rep = j.get("report") or {
            "job_id": j["id"],
            "goal": j.get("goal", ""),
            "as_of_day": state.day(),
            "as_of_date": dataset.config.date_of(state.day()).isoformat(),
            "planner": j.get("planner", ""),
            "summary": f"Job is {j['status']} (no report saved yet)",
            "confidence": 0.4,
            "sources": [],
        }
        if a.out == "-" and a.format in ("html", "md"):
            txt = render.render_brief_html(rep) if a.format == "html" else render.render_brief_markdown(rep)
            print(txt)
        else:
            out_p = render.export_brief(rep, fmt=a.format, out_path=a.out)
            print(out_p)


if __name__ == "__main__":
    main()
