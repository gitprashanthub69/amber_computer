"""End-to-end demo runner: crash + restart, approvals, multi-day events, tool outage, unseen job, and specialist conflict detection."""
import argparse
import json
import os
import time
from functools import partial
from . import dataset, events, render, state
from .agent import Agent, SimulatedCrash, export_log, make_planner


def human(p: dict) -> tuple[bool, str]:
    """Simulated project manager deciding pending irreversible actions."""
    if "brightline" in p["args"].get("to", ""):
        return False, "PM will phone the fire-protection vendor directly"
    return True, "ok"


def show(title: str, rep: dict):
    """Print concise human-readable job brief using amber.render."""
    render.print_brief(rep, title=title)


def run_demo(
    planner: str = "offline",
    data_dir: str | None = None,
    messy: bool = False,
    out_dir: str = "outputs",
) -> dict:
    """Run the 3-job multi-day demonstration and return summary metadata."""
    render.ensure_utf8_stdio()
    factory = partial(make_planner, planner)
    os.makedirs(out_dir, exist_ok=True)

    t0 = time.time()
    dataset.reset_workspace(messy=messy, data_dir=data_dir)
    state.init()
    usage_totals = {
        "calls": 0,
        "input_tokens": 0,
        "output_tokens": 0,
        "estimated_cost_usd": 0.0,
        "wall_seconds": 0.0,
        "provider": None,
        "model": None,
    }

    def accum_usage(rep):
        u = rep.get("llm_usage")
        if u:
            usage_totals["provider"] = u.get("provider")
            usage_totals["model"] = u.get("model")
            usage_totals["calls"] += u.get("calls", 0)
            usage_totals["input_tokens"] += u.get("input_tokens", 0)
            usage_totals["output_tokens"] += u.get("output_tokens", 0)
            usage_totals["wall_seconds"] = round(usage_totals["wall_seconds"] + u.get("wall_seconds", 0.0), 3)
            usage_totals["estimated_cost_usd"] = round(
                usage_totals["estimated_cost_usd"] + u.get("estimated_cost_usd", 0.0), 6
            )

    goal_a = (
        "Chase every submittal more than a week late, update the log as vendors reply, "
        "and tell me which ones put the schedule at risk"
    )
    agent = Agent(factory, crash_after=5)
    job_a = agent.start_job(goal_a)
    print("DAY 0: starting job", job_a)
    try:
        agent.run(job_a)
    except SimulatedCrash as e:
        print(f"!! {e} -- process killed. Restarting a fresh agent from saved state...")
    agent = Agent(factory)
    rep = agent.run_until_settled(job_a, human)
    accum_usage(rep)
    show("Job A after restart + approvals", rep)

    events.advance(3)
    print("\n>> 3 days pass: vendor replies arrive, UPS activity slips 21 days")
    rep = agent.run_until_settled(job_a, human)
    accum_usage(rep)
    show("Job A, day 3", rep)

    events.advance(2)
    print("\n>> 2 more days: more replies, mail gateway outage injected")
    rep = agent.run_until_settled(job_a, human)
    accum_usage(rep)
    show("Job A, day 5", rep)

    sent_path = os.path.join(dataset.config.work(), "sent.jsonl")
    sent = [json.loads(l) for l in open(sent_path, encoding="utf-8") if l.strip()] if os.path.exists(sent_path) else []
    dupes = len(sent) - len({(s["to"], s["subject"]) for s in sent})
    print(f"\nEmails actually sent: {len(sent)}; duplicates: {dupes}")

    recovered = [r for r in export_log(job_a) if r["notes"] and r["status"] == "done"]
    for r in recovered:
        print(f"Recovered by itself: action #{r['id']} {r['tool']} {r['args'].get('to', '')} -> done after: {r['notes']}")

    goal_b = "Check Project Alpha deliveries against the purchase orders and tell the vendors about any shortages"
    job_b = agent.start_job(goal_b)
    rep_b = agent.run_until_settled(job_b, human)
    accum_usage(rep_b)
    show("Job B (unseen delivery reconciliation, same agent)", rep_b)

    goal_c = (
        "Evaluate the 480V switchgear vendor quotes against project specs and schedule, "
        "catch any specialist conflicts, and recommend who to award or clarify"
    )
    job_c = agent.start_job(goal_c)
    rep_c = agent.run_until_settled(job_c, human)
    accum_usage(rep_c)
    show("Job C (Track 1.2 conductor: specialist orchestration + conflict catching)", rep_c)

    for j in (job_a, job_b, job_c):
        rep_j = state.get_job(j)["report"]
        with open(os.path.join(out_dir, f"report_job{j}.json"), "w", encoding="utf-8") as f:
            json.dump(rep_j, f, indent=1)
        with open(os.path.join(out_dir, f"action_log_job{j}.jsonl"), "w", encoding="utf-8") as f:
            f.writelines(json.dumps(r) + "\n" for r in export_log(j))
        render.write_brief_files(rep_j, out_dir=out_dir)

    total_acc = {
        "calls": 0,
        "input_tokens": 0,
        "output_tokens": 0,
        "estimated_cost_usd": 0.0,
        "wall_seconds": 0.0,
        "provider": None,
        "model": None,
    }
    for j in (job_a, job_b, job_c):
        raw = state.get_meta(f"usage:{j}")
        if raw:
            u = json.loads(raw)
            total_acc["provider"] = u.get("provider")
            total_acc["model"] = u.get("model")
            total_acc["calls"] += u.get("calls", 0)
            total_acc["input_tokens"] += u.get("input_tokens", 0)
            total_acc["output_tokens"] += u.get("output_tokens", 0)
            total_acc["wall_seconds"] = round(total_acc["wall_seconds"] + u.get("wall_seconds", 0.0), 3)
            total_acc["estimated_cost_usd"] = round(
                total_acc["estimated_cost_usd"] + u.get("estimated_cost_usd", 0.0), 6
            )
    final_usage = total_acc if total_acc["calls"] else (usage_totals if usage_totals["calls"] else None)
    u_str = json.dumps(final_usage) if final_usage else "n/a (offline planner)"
    print(f"\nWall time {time.time() - t0:.2f}s. LLM usage: {u_str}")
    print(f"Wrote {out_dir}/report_job*.json, {out_dir}/action_log_job*.jsonl, and {out_dir}/brief_job_*.{{md,html}}")
    return {"jobs": [job_a, job_b, job_c], "emails_sent": len(sent), "duplicates": dupes, "usage": final_usage}


def main(default_planner: str = "offline", argv: list[str] | None = None):
    """CLI wrapper for running the 3-job demonstration."""
    ap = argparse.ArgumentParser(description="Run the Amber Computer multi-day procurement demo.")
    ap.add_argument("--planner", default=default_planner, choices=["auto", "offline", "llm"])
    ap.add_argument("--data-dir", default=None)
    ap.add_argument("--messy", action="store_true")
    ap.add_argument("--out-dir", default="outputs")
    args = ap.parse_args(argv)
    return run_demo(planner=args.planner, data_dir=args.data_dir, messy=args.messy, out_dir=args.out_dir)
