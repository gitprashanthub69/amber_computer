"""End-to-end demo: crash + restart, approvals, multi-day events, tool outage, unseen job, and specialist conflict detection.
Usage: python run_demo.py [--planner offline|llm|auto]"""
import argparse, json, os, time
from functools import partial
from amber import dataset, state, events, diff
from amber.agent import Agent, SimulatedCrash, make_planner, export_log


def human(p: dict) -> tuple[bool, str]:
    """Simulated project manager deciding pending irreversible actions."""
    if "brightline" in p["args"].get("to", ""):
        return False, "PM will phone the fire-protection vendor directly"
    return True, "ok"


def show(title: str, rep: dict):
    """Print concise human-readable job summary, risks, conflicts, security alerts, and diffs."""
    print(f"\n=== {title} (day {rep['as_of_day']}, planner={rep['planner']}, conf={rep.get('confidence')}) ===")
    print(rep.get("summary", ""))
    if rep.get("plan"):
        print("  plan:", " | ".join(f"{s['step_key']}:{s['status']}" for s in rep["plan"]))
    for r in rep.get("schedule_risks") or []:
        if r.get("level") in ("consumes_float", "delays_activity"):
            print(f"  RISK {r.get('submittal_id','')} {r.get('package',''):<18} {r.get('level',''):<15} slack {r.get('slack_days','')}d conf {r.get('confidence','')}")
    for c in rep.get("conflicts") or []:
        print(f"  CONFLICT [{c.get('type','')}] {c.get('detail','')}")
    for al in rep.get("security_alerts") or []:
        print(f"  SECURITY: possible prompt injection blocked in {al.get('email_id')} ({al.get('submittal_id','')}) -> {al.get('matches')}")
    if rep.get("changes_since_last_run"):
        print("  " + diff.format_what_changed(rep["changes_since_last_run"]).replace("\n", "\n  "))
    for n in rep.get("needs_human") or []:
        print("  HUMAN:", n)
    print(f"  sources cited: {len(rep.get('sources') or [])} | actions: {rep.get('action_counts')}")


def main():
    """Run the 3-job multi-day demonstration with crash/restart, approvals, outage recovery, and specialist conflict catching."""
    ap = argparse.ArgumentParser()
    ap.add_argument("--planner", default="auto", choices=["auto", "offline", "llm"])
    args = ap.parse_args()
    factory = partial(make_planner, args.planner)
    os.makedirs("outputs", exist_ok=True)

    t0 = time.time()
    dataset.reset_workspace(); state.init()
    usage_totals = {"calls": 0, "input_tokens": 0, "output_tokens": 0, "estimated_cost_usd": 0.0, "wall_seconds": 0.0, "provider": None, "model": None}

    def accum_usage(rep):
        u = rep.get("llm_usage")
        if u:
            usage_totals["provider"] = u.get("provider")
            usage_totals["model"] = u.get("model")
            usage_totals["calls"] += u.get("calls", 0)
            usage_totals["input_tokens"] += u.get("input_tokens", 0)
            usage_totals["output_tokens"] += u.get("output_tokens", 0)
            usage_totals["wall_seconds"] = round(usage_totals["wall_seconds"] + u.get("wall_seconds", 0.0), 3)
            usage_totals["estimated_cost_usd"] = round(usage_totals["estimated_cost_usd"] + u.get("estimated_cost_usd", 0.0), 6)

    goal_a = "Chase every submittal more than a week late, update the log as vendors reply, and tell me which ones put the schedule at risk"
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

    events.advance(3); print("\n>> 3 days pass: vendor replies arrive, UPS activity slips 21 days")
    rep = agent.run_until_settled(job_a, human)
    accum_usage(rep)
    show("Job A, day 3", rep)

    events.advance(2); print("\n>> 2 more days: more replies, mail gateway outage injected")
    rep = agent.run_until_settled(job_a, human)
    accum_usage(rep)
    show("Job A, day 5", rep)

    sent_path = os.path.join(dataset.config.work(), "sent.jsonl")
    sent = [json.loads(l) for l in open(sent_path) if l.strip()] if os.path.exists(sent_path) else []
    dupes = len(sent) - len({(s["to"], s["subject"]) for s in sent})
    print(f"\nEmails actually sent: {len(sent)}; duplicates: {dupes}")

    recovered = [r for r in export_log(job_a) if r["notes"] and r["status"] == "done"]
    for r in recovered:
        print(f"Recovered by itself: action #{r['id']} {r['tool']} {r['args'].get('to','')} -> done after: {r['notes']}")

    goal_b = "Check Project Alpha deliveries against the purchase orders and tell the vendors about any shortages"
    job_b = agent.start_job(goal_b)
    rep_b = agent.run_until_settled(job_b, human)
    accum_usage(rep_b)
    show("Job B (unseen delivery reconciliation, same agent)", rep_b)

    goal_c = "Evaluate the 480V switchgear vendor quotes against project specs and schedule, catch any specialist conflicts, and recommend who to award or clarify"
    job_c = agent.start_job(goal_c)
    rep_c = agent.run_until_settled(job_c, human)
    accum_usage(rep_c)
    show("Job C (Track 1.2 conductor: specialist orchestration + conflict catching)", rep_c)

    for j in (job_a, job_b, job_c):
        with open(f"outputs/report_job{j}.json", "w") as f:
            json.dump(state.get_job(j)["report"], f, indent=1)
        with open(f"outputs/action_log_job{j}.jsonl", "w") as f:
            f.writelines(json.dumps(r) + "\n" for r in export_log(j))

    total_acc = {"calls": 0, "input_tokens": 0, "output_tokens": 0, "estimated_cost_usd": 0.0, "wall_seconds": 0.0, "provider": None, "model": None}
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
            total_acc["estimated_cost_usd"] = round(total_acc["estimated_cost_usd"] + u.get("estimated_cost_usd", 0.0), 6)
    final_usage = total_acc if total_acc["calls"] else (usage_totals if usage_totals["calls"] else None)
    u_str = json.dumps(final_usage) if final_usage else "n/a (offline planner)"
    print(f"\nWall time {time.time()-t0:.2f}s. LLM usage: {u_str}")
    print("Wrote outputs/report_job*.json and outputs/action_log_job*.jsonl")


if __name__ == "__main__":
    main()
