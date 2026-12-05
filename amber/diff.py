"""Day-over-day / run-over-run report diffing for long-horizon tracking."""


def _risk_map(report: dict) -> dict[str, dict]:
    out = {}
    for r in report.get("schedule_risks") or []:
        if isinstance(r, dict) and r.get("submittal_id"):
            out[r["submittal_id"]] = r
    return out


def _shortage_map(report: dict) -> dict[tuple[str, str], dict]:
    out = {}
    for s in report.get("shortages") or []:
        if isinstance(s, dict) and s.get("po_id"):
            out[(str(s["po_id"]), str(s.get("line", "")))] = s
    return out


def _eta_map(report: dict, actions: list[dict], max_action_id: int | None = None) -> dict[str, str]:
    etas = {}
    for r in report.get("replies_logged") or []:
        if isinstance(r, dict) and r.get("submittal_id") and r.get("eta"):
            etas[r["submittal_id"]] = r["eta"]
    for a in actions:
        if max_action_id is not None and a["id"] > max_action_id:
            continue
        if a["tool"] == "update_submittal_log" and a["status"] == "done":
            args = a.get("args") or {}
            if args.get("submittal_id") and args.get("eta"):
                etas[args["submittal_id"]] = args["eta"]
    return etas


def compute_report_diff(
    prev_report: dict | None,
    curr_report: dict,
    actions: list[dict],
    prev_max_action_id: int = 0,
    prev_etas: dict[str, str] | None = None,
) -> dict | None:
    """Compute structured changes between prev_report and curr_report."""
    if not prev_report:
        return None

    prev_risks = _risk_map(prev_report)
    curr_risks = _risk_map(curr_report)
    risks_added = [
        {"submittal_id": sid, "level": curr_risks[sid].get("level"), "slack_days": curr_risks[sid].get("slack_days")}
        for sid in curr_risks if sid not in prev_risks
    ]
    risks_resolved = [
        {"submittal_id": sid, "level": prev_risks[sid].get("level"), "slack_days": prev_risks[sid].get("slack_days")}
        for sid in prev_risks if sid not in curr_risks
    ]
    slack_changes = []
    for sid in curr_risks:
        if sid in prev_risks:
            ps = prev_risks[sid].get("slack_days")
            cs = curr_risks[sid].get("slack_days")
            if ps is not None and cs is not None and int(ps) != int(cs):
                slack_changes.append({
                    "submittal_id": sid,
                    "from_slack": int(ps),
                    "to_slack": int(cs),
                    "label": f"{sid} slack {int(ps)}d -> {int(cs)}d",
                })

    prior_etas = prev_etas if prev_etas is not None else _eta_map(prev_report, actions, prev_max_action_id)
    curr_etas = _eta_map(curr_report, actions, None)
    vendor_dates_logged = [
        {"submittal_id": sid, "eta": eta, "previous_eta": prior_etas.get(sid)}
        for sid, eta in curr_etas.items()
        if prior_etas.get(sid) != eta
    ]

    prev_pend_ids = {p["action_id"] for p in prev_report.get("pending_approvals") or [] if isinstance(p, dict)}
    newly_pending = [
        {"action_id": p["action_id"], "tool": p["tool"], "args": p.get("args", {})}
        for p in curr_report.get("pending_approvals") or []
        if isinstance(p, dict) and p["action_id"] not in prev_pend_ids
    ]
    newly_rejected = [
        {"action_id": a["id"], "tool": a["tool"], "submittal_id": (a.get("args") or {}).get("submittal_id", ""),
         "comment": a.get("comment") or ""}
        for a in actions
        if a["status"] == "rejected" and (a["id"] > prev_max_action_id or a["id"] in prev_pend_ids)
    ]

    prev_short = _shortage_map(prev_report)
    curr_short = _shortage_map(curr_report)
    shortages_changed = []
    for k, s in curr_short.items():
        if k not in prev_short:
            shortages_changed.append({"po_id": k[0], "line": k[1], "change": "added", "short_by": s.get("short_by")})
        elif prev_short[k].get("short_by") != s.get("short_by"):
            shortages_changed.append({"po_id": k[0], "line": k[1], "change": "updated",
                                      "from_short_by": prev_short[k].get("short_by"), "to_short_by": s.get("short_by")})
    for k, s in prev_short.items():
        if k not in curr_short:
            shortages_changed.append({"po_id": k[0], "line": k[1], "change": "resolved", "previous_short_by": s.get("short_by")})

    lines = []
    if risks_added:
        lines.append("Risks appeared: " + ", ".join(f"{r['submittal_id']} ({r.get('slack_days')}d)" for r in risks_added))
    if risks_resolved:
        lines.append("Risks resolved: " + ", ".join(r["submittal_id"] for r in risks_resolved))
    if slack_changes:
        lines.append("Slack changes: " + ", ".join(s["label"] for s in slack_changes))
    if vendor_dates_logged:
        lines.append("New vendor dates: " + ", ".join(f"{v['submittal_id']} ({v['eta']})" for v in vendor_dates_logged))
    if newly_rejected:
        lines.append("Newly rejected: " + ", ".join(f"#{r['action_id']} {r['submittal_id'] or r['tool']}" for r in newly_rejected))
    if newly_pending:
        lines.append(f"Newly pending approval: {len(newly_pending)} action(s)")
    if shortages_changed:
        lines.append("Shortages changed: " + ", ".join(f"{c['po_id']} line {c['line']} ({c['change']})" for c in shortages_changed))
    if not lines:
        lines.append("No material changes since previous run.")

    return {
        "from_day": prev_report.get("as_of_day"),
        "to_day": curr_report.get("as_of_day"),
        "risks_added": risks_added,
        "risks_resolved": risks_resolved,
        "slack_changes": slack_changes,
        "vendor_dates_logged": vendor_dates_logged,
        "newly_pending": newly_pending,
        "newly_rejected": newly_rejected,
        "shortages_changed": shortages_changed,
        "summary_lines": lines,
    }


def format_what_changed(diff: dict | None) -> str:
    """Return a short human-readable 'What changed' block."""
    if not diff:
        return "What changed: Initial run (no prior report)."
    header = f"What changed (day {diff.get('from_day')} -> day {diff.get('to_day')}):"
    return "\n".join([header] + [f"  - {line}" for line in diff.get("summary_lines") or []])
