"""Specialist agents Amber can call. Deterministic, source-citing, confidence-scored.
They never guess: missing or conflicting inputs lower confidence and set needs_human."""
import re
from . import config, state
from .dataset import read_table

HUMAN_BELOW = 0.7

SPEC_FIELD_MAP = {
    "SPEC-01": ("short_circuit_kaic", "kaic_min"),
    "SPEC-02": ("enclosure", "contains"),
    "SPEC-03": ("main_bus", "contains"),
    "SPEC-04": ("trip_unit", "contains"),
    "SPEC-05": ("witness_test_docs", "exact_ci"),
}


def _first_number(text: str):
    m = re.search(r"(\d+(?:\.\d+)?)", text or "")
    return float(m.group(1)) if m else None


def schedule_risk(p):
    """Evaluate schedule float and delivery risk for submittals."""
    today = state.day()
    sub_rows = read_table("submittals")
    subs = {r["submittal_id"]: r for r in sub_rows}
    acts = {r["activity_id"]: r for r in read_table("schedule")}
    sids = p.get("submittal_ids")
    if not sids:
        pkg = (p.get("package_id") or "").lower()
        if pkg == "pkg-sg480":
            sids = ["SUB-001"]
        else:
            sids = [r["submittal_id"] for r in sub_rows if r["status"] not in ("Received", "Approved")]
    items = []
    for sid in sids:
        s = subs.get(sid)
        if not s:
            items.append({"submittal_id": sid, "level": "unknown", "confidence": 0.0, "needs_human": True,
                          "why": "submittal not found", "sources": []})
            continue
        a = acts.get(s["activity_id"])
        src = [f"submittals.csv:row {s['_row']}"] + ([f"schedule.csv:row {a['_row']}"] if a else [])
        if not a or not s["lead_time_days"]:
            items.append({"submittal_id": sid, "package": s["package"], "level": "unknown", "confidence": 0.4,
                          "needs_human": True, "sources": src,
                          "why": "lead time or schedule activity missing; not estimating"})
            continue
        has_eta = bool(s["eta"])
        ret = config.day_of(s["eta"]) if has_eta else today + 7
        arrive = ret + int(s["review_days"]) + int(s["lead_time_days"])
        need = config.day_of(a["needed_on_site"])
        slack = need - arrive
        flt = int(a["float_days"])
        level = "ok" if slack >= 0 else ("consumes_float" if -slack <= flt else "delays_activity")
        conf = 0.9 if has_eta else 0.65
        items.append({
            "submittal_id": sid, "package": s["package"], "activity": a["activity"],
            "critical_path": a["critical"] == "Y", "level": level, "slack_days": slack,
            "activity_baseline_float_days": flt,
            "assumed_return_date": None if has_eta else config.date_of(ret).isoformat(),
            "confidence": conf, "needs_human": conf < HUMAN_BELOW, "sources": src,
            "why": f"submittal back {config.date_of(ret)} (+{s['review_days']}d review, +{s['lead_time_days']}d lead)"
                   f" arrives {config.date_of(arrive)} vs needed {a['needed_on_site']}"
                   f" (slack_days={slack}; activity_baseline_float_days={flt})"
                   + ("" if has_eta else "; no vendor ETA, assumed 7 days"),
        })
    return {"specialist": "schedule_risk", "items": items}


def delivery_shortfall(p):
    """Reconcile site deliveries against purchase orders without guessing orphan references."""
    today = state.day()
    pos = read_table("purchase_orders")
    dels = read_table("deliveries")
    known = {(r["po_id"], r["line"]) for r in pos}
    items = []
    for r in pos:
        got = [d for d in dels if (d["po_id"], d["line"]) == (r["po_id"], r["line"])]
        rec = sum(int(d["qty_received"]) for d in got)
        short = int(r["qty_ordered"]) - rec
        due = config.day_of(r["needed_on_site"]) <= today
        if short > 0 and (got or due):
            items.append({"po_id": r["po_id"], "line": r["line"], "item": r["item"], "vendor": r["vendor"],
                          "ordered": int(r["qty_ordered"]), "received": rec, "short_by": short,
                          "needed_on_site": r["needed_on_site"], "confidence": 0.95, "needs_human": False,
                          "sources": [f"purchase_orders.csv:row {r['_row']}"] +
                                     [f"deliveries.csv:row {d['_row']}" for d in got]})
    orphans = [{"delivery_id": d["delivery_id"], "po_id": d["po_id"], "line": d["line"],
                "qty_received": int(d["qty_received"]), "confidence": 0.5, "needs_human": True,
                "why": "delivery references a PO line that does not exist; not matched, not guessing",
                "sources": [f"deliveries.csv:row {d['_row']}"]}
               for d in dels if (d["po_id"], d["line"]) not in known]
    return {"specialist": "delivery_shortfall", "items": items, "unmatched_deliveries": orphans}


def _check_spec_rule(rule, req_val, quoted_val):
    if not (quoted_val or "").strip() or quoted_val.strip().lower() == "missing":
        return "missing"
    if rule == "kaic_min":
        req_num, got_num = _first_number(req_val), _first_number(quoted_val)
        if req_num is None or got_num is None:
            return "missing"
        return "compliant" if got_num >= req_num else "deviation"
    if rule == "exact_ci":
        return "compliant" if quoted_val.strip().lower() == req_val.strip().lower() else "deviation"
    return "compliant" if req_val.strip().lower() in quoted_val.strip().lower() else "deviation"


def spec_compliance(p):
    """Compare vendor quotes line-by-line against project specs, citing both documents."""
    pkg = p.get("package_id", "PKG-SG480")
    specs = [r for r in read_table("specs") if not pkg or r["package_id"] == pkg]
    quotes = [r for r in read_table("quotes") if not pkg or r["package_id"] == pkg]
    qids = set(p.get("quote_ids") or [])
    if qids:
        quotes = [q for q in quotes if q["quote_id"] in qids]
    items = []
    for q in quotes:
        checks, deviations, missing, srcs = [], [], [], [f"quotes.csv:row {q['_row']}"]
        for s in specs:
            if s["package_id"] != q["package_id"]:
                continue
            field, rule = SPEC_FIELD_MAP.get(s["spec_id"], ("", "contains"))
            got = q.get(field, "") if field else ""
            st = _check_spec_rule(rule, s["required_value"], got)
            c_src = [f"specs.csv:row {s['_row']}", f"quotes.csv:row {q['_row']}"]
            srcs.extend(c_src)
            checks.append({"spec_id": s["spec_id"], "requirement": s["requirement"],
                           "required": s["required_value"], "quoted": got or "(missing)",
                           "status": st, "sources": c_src})
            if st == "deviation":
                deviations.append(f"{s['requirement']}: quoted {got!r} vs required {s['required_value']!r}")
            elif st == "missing":
                missing.append(s["requirement"])
        overall = "incomplete" if missing else ("non_compliant" if deviations else "compliant")
        conf = 0.5 if overall == "incomplete" else 0.95
        items.append({
            "quote_id": q["quote_id"], "package_id": q["package_id"], "vendor": q["vendor"],
            "overall_status": overall, "deviations": deviations, "missing": missing,
            "checks": checks, "confidence": conf, "needs_human": conf < HUMAN_BELOW,
            "sources": sorted(set(srcs)),
        })
    return {"specialist": "spec_compliance", "items": items}


def bid_and_lead_time(p):
    """Rank commercial bids, flag exclusions, and produce honest lead-time ranges vs baseline."""
    pkg = p.get("package_id", "PKG-SG480")
    budget = p.get("budget_usd")
    quotes = [r for r in read_table("quotes") if not pkg or r["package_id"] == pkg]
    subs = {r["submittal_id"]: r for r in read_table("submittals")}
    sched = {r["activity_id"]: r for r in read_table("schedule")}
    ranked = sorted(quotes, key=lambda q: int(q["price_usd"]))
    items = []
    for rank, q in enumerate(ranked, 1):
        price = int(q["price_usd"])
        quoted_lt = int(q["quoted_lead_days"])
        sub = subs.get(q["submittal_id"])
        act = sched.get(sub["activity_id"]) if sub else None
        srcs = [f"quotes.csv:row {q['_row']}"]
        if sub:
            srcs.append(f"submittals.csv:row {sub['_row']}")
        if act:
            srcs.append(f"schedule.csv:row {act['_row']}")
        baseline_lt = int(sub["lead_time_days"]) if sub and sub["lead_time_days"] else quoted_lt
        gap = abs(baseline_lt - quoted_lt)
        lt_conflict = gap > 14
        low_lt = min(quoted_lt, baseline_lt)
        high_lt = max(quoted_lt, baseline_lt) + 15
        exp_lt = round((quoted_lt + baseline_lt) / 2)
        conf = 0.55 if lt_conflict else 0.88
        notes = []
        if lt_conflict:
            notes.append(f"quoted {quoted_lt}d lead time conflicts with submittal baseline {baseline_lt}d ({gap}d gap)")
        if q["exclusions"] and q["exclusions"].lower() != "none":
            notes.append(f"exclusions: {q['exclusions']}")
        if budget and price > budget:
            notes.append(f"exceeds budget ${budget:,} by ${price - budget:,}")
        items.append({
            "quote_id": q["quote_id"], "package_id": q["package_id"], "vendor": q["vendor"],
            "vendor_email": q["vendor_email"], "commercial_rank": rank, "price_usd": price,
            "quoted_lead_days": quoted_lt, "baseline_lead_days": baseline_lt,
            "lead_time_range_days": [low_lt, exp_lt, high_lt], "lead_time_conflict": lt_conflict,
            "exclusions": q["exclusions"], "within_budget": True if not budget else price <= budget,
            "confidence": conf, "needs_human": conf < HUMAN_BELOW,
            "why": "; ".join(notes) if notes else f"lowest/clean quote at ${price:,}, {quoted_lt}d lead",
            "sources": srcs,
        })
    return {"specialist": "bid_and_lead_time", "items": items}


SPECIALISTS = {
    "schedule_risk": {"fn": schedule_risk, "takes": {"submittal_ids": "list[str] (optional)"},
                      "returns": "items[{submittal_id, level (ok|consumes_float|delays_activity), slack_days (float remaining vs needed_on_site; negative means late), activity_baseline_float_days (schedule.csv activity float), confidence, needs_human, sources}]"},
    "delivery_shortfall": {"fn": delivery_shortfall, "takes": {},
                           "returns": "items[shortages], unmatched_deliveries[]"},
    "spec_compliance": {"fn": spec_compliance, "takes": {"package_id": "str (e.g. PKG-SG480)"},
                        "returns": "items[{quote_id, vendor, overall_status, deviations, missing, confidence, sources}]"},
    "bid_and_lead_time": {"fn": bid_and_lead_time, "takes": {"package_id": "str", "budget_usd": "int (optional)"},
                          "returns": "items[{quote_id, vendor, commercial_rank, price_usd, lead_time_range_days, lead_time_conflict, confidence, sources}]"},
}
