"""Specialist agents Amber can call. Deterministic, source-citing, confidence-scored.
They never guess: missing or conflicting inputs lower confidence and set needs_human."""
import json
import math
import os
import re
import statistics
from . import config, documents, ingest, state
from .dataset import read_table

HUMAN_BELOW = 0.7
MIN_HISTORY_SAMPLES = 3

SPEC_FIELD_MAP = {
    "SPEC-01": ("short_circuit_kaic", "kaic_min"),
    "SPEC-02": ("enclosure", "contains"),
    "SPEC-03": ("main_bus", "contains"),
    "SPEC-04": ("trip_unit", "contains"),
    "SPEC-05": ("witness_test_docs", "exact_ci"),
}


def historical_lead_time(vendor: str, category: str, _rows: list[dict] | None = None, _hist_file: str | None = None) -> dict:
    """Compute P50/P80 lead-time days per vendor/category from history table; <3 samples -> insufficient history."""
    if _rows is None:
        if not ingest.has_table("history", config.work()):
            return {
                "vendor": vendor, "category": category, "sample_size": 0,
                "p50_days": None, "p80_days": None, "insufficient_history": True,
                "confidence": 0.45, "needs_human": True,
                "why": f"insufficient history for {vendor} / {category} (n=0 < {MIN_HISTORY_SAMPLES}); verify lead time manually",
                "sources": [],
            }
        rows = read_table("history")
        hist_file = ingest.table_filename("history", config.work())
    else:
        rows = _rows
        hist_file = _hist_file or "history.csv"
    v_low = (vendor or "").strip().lower()
    c_low = (category or "").strip().lower()
    matched = [
        r for r in rows
        if (not v_low or r.get("vendor", "").strip().lower() == v_low)
        and (not c_low or c_low in r.get("category", "").strip().lower() or r.get("category", "").strip().lower() in c_low)
        and str(r.get("actual_days") or "").strip().isdigit()
    ]
    n = len(matched)
    srcs = [f"{hist_file}:row {r['_row']}" for r in matched]
    if n < MIN_HISTORY_SAMPLES:
        return {
            "vendor": vendor, "category": category, "sample_size": n,
            "p50_days": None, "p80_days": None, "insufficient_history": True,
            "confidence": 0.45, "needs_human": True,
            "why": f"insufficient history for {vendor} / {category} (n={n} < {MIN_HISTORY_SAMPLES}); verify lead time manually",
            "sources": srcs,
        }
    vals = sorted(int(r["actual_days"]) for r in matched)
    p50 = int(round(statistics.median(vals)))
    p80 = vals[min(n - 1, math.ceil(0.8 * n) - 1)]
    conf = round(min(0.92, 0.70 + 0.04 * min(n, 5)), 2)
    return {
        "vendor": vendor, "category": category, "sample_size": n,
        "p50_days": p50, "p80_days": p80, "insufficient_history": False,
        "confidence": conf, "needs_human": False,
        "why": f"historical {vendor} / {category} lead time P50={p50}d, P80={p80}d (n={n})",
        "sources": srcs,
    }


def _first_number(text: str):
    m = re.search(r"(\d+(?:\.\d+)?)", text or "")
    return float(m.group(1)) if m else None


_LEVEL_RANK = {"delays_activity": 0, "consumes_float": 1, "float_unknown": 2, "unknown": 3, "ok": 4}


def schedule_risk(p):
    """Evaluate schedule float and delivery risk for submittals, ranked by severity and slack."""
    today = state.day()
    wd = config.work()
    sub_file = ingest.table_filename("submittals", wd)
    sched_file = ingest.table_filename("schedule", wd)
    sub_rows = read_table("submittals")
    subs = {r["submittal_id"]: r for r in sub_rows}
    acts = {r["activity_id"]: r for r in read_table("schedule")}
    hist_rows = read_table("history") if ingest.has_table("history", wd) else []
    hist_file = ingest.table_filename("history", wd) if hist_rows else "history.csv"
    sids = p.get("submittal_ids")
    if not sids:
        pkg = (p.get("package_id") or "").strip().lower()
        if pkg:
            if ingest.has_table("quotes", wd):
                sids = list(dict.fromkeys(
                    q["submittal_id"] for q in read_table("quotes")
                    if (q.get("package_id") or "").strip().lower() == pkg and q.get("submittal_id")
                ))
            if not sids:
                sids = [r["submittal_id"] for r in sub_rows if pkg in (r.get("package") or "").lower()]
        else:
            sids = [r["submittal_id"] for r in sub_rows if not ingest.is_closed_submittal_status(r.get("status", ""))]
    items = []
    for sid in sids:
        s = subs.get(sid)
        if not s:
            items.append({"submittal_id": sid, "level": "unknown", "confidence": 0.0, "needs_human": True,
                          "why": "submittal not found", "sources": []})
            continue
        a = acts.get(s["activity_id"])
        src = [f"{sub_file}:row {s['_row']}"] + ([f"{sched_file}:row {a['_row']}"] if a else [])
        raw_lt = str(s.get("lead_time_days") or "").strip()
        if not a or not raw_lt or not re.match(r"^\d+$", raw_lt) or not a.get("needed_on_site"):
            items.append({"submittal_id": sid, "package": s["package"], "level": "unknown", "confidence": 0.4,
                          "needs_human": True, "sources": src,
                          "why": "lead time, schedule activity, or needed_on_site date missing; not estimating"})
            continue
        has_eta = bool(s["eta"])
        ret = config.day_of(s["eta"]) if has_eta else today + 7
        raw_rev = str(s.get("review_days") or "").strip()
        rev_days = int(raw_rev) if raw_rev.isdigit() else 0
        lead_days = int(raw_lt)
        arrive = ret + rev_days + lead_days
        need = config.day_of(a["needed_on_site"])
        cal_slack = need - arrive
        w_slack, hol_cnt = config.working_days_between(config.date_of(arrive), config.date_of(need))
        slack = w_slack if p.get("use_working_days") else cal_slack
        raw_flt = str(a.get("float_days") or "").strip()
        flt = int(raw_flt) if re.match(r"^-?\d+$", raw_flt) else None
        if flt is not None:
            level = "ok" if slack >= 0 else ("consumes_float" if -slack <= flt else "delays_activity")
            float_left = flt if slack >= 0 else (flt + slack)
            conf = 0.9 if has_eta else 0.65
            needs_h = conf < HUMAN_BELOW
            flt_note = f"activity_baseline_float_days={flt}"
        else:
            level = "ok" if slack >= 0 else "float_unknown"
            float_left = None
            conf = (0.75 if has_eta else 0.65) if slack >= 0 else 0.45
            needs_h = True
            flt_note = "activity_baseline_float_days=unknown; missing float_days in schedule — cannot classify consumes_float vs delays_activity"
        hist = historical_lead_time(s["vendor"], s["package"], _rows=hist_rows, _hist_file=hist_file)
        items.append({
            "submittal_id": sid, "package": s["package"], "activity": a["activity"],
            "critical_path": str(a.get("critical", "")).upper() == "Y", "level": level, "slack_days": slack,
            "working_slack_days": w_slack, "holidays_skipped": hol_cnt,
            "activity_baseline_float_days": flt,
            "float_left_days": float_left,
            "history_sample_size": hist["sample_size"], "history_p50_days": hist["p50_days"],
            "history_p80_days": hist["p80_days"], "insufficient_history": hist["insufficient_history"],
            "assumed_return_date": None if has_eta else config.date_of(ret).isoformat(),
            "confidence": conf, "needs_human": needs_h, "sources": src,
            "why": f"submittal back {config.date_of(ret)} (+{rev_days}d review, +{lead_days}d lead)"
                   f" arrives {config.date_of(arrive)} vs needed {a['needed_on_site']}"
                   f" (slack_days={slack}; working_slack_days={w_slack}; {flt_note})"
                   + ("" if has_eta else "; no vendor ETA, assumed 7 days"),
        })
    items.sort(key=lambda it: (
        _LEVEL_RANK.get(it.get("level"), 9),
        it["slack_days"] if isinstance(it.get("slack_days"), (int, float)) else 999999,
        it.get("submittal_id", ""),
    ))
    return {
        "specialist": "schedule_risk",
        "evaluated_count": len(items),
        "risk_count": sum(1 for it in items if it.get("level") in ("delays_activity", "consumes_float")),
        "ok_count": sum(1 for it in items if it.get("level") == "ok"),
        "items": items,
    }


def _safe_int(val) -> int | None:
    s = str(val if val is not None else "").strip()
    if re.match(r"^-?\d+$", s):
        return int(s)
    return None


def delivery_shortfall(p):
    """Reconcile site deliveries against purchase orders without guessing orphan references or unit conversions."""
    today = state.day()
    wd = config.work()
    po_file = ingest.table_filename("purchase_orders", wd)
    del_file = ingest.table_filename("deliveries", wd)
    pos = read_table("purchase_orders")
    dels = read_table("deliveries")
    known = {(r["po_id"], str(r["line"])) for r in pos}
    dels_by_key = {}
    for d in dels:
        dels_by_key.setdefault((d["po_id"], str(d["line"])), []).append(d)

    # Aggregate duplicate PO lines per (po_id, line) while flagging duplicates cleanly
    grouped = {}
    anomalies = []
    for r in pos:
        key = (r["po_id"], str(r["line"]))
        po_uom = (r.get("uom") or "").strip().lower()
        q_ord = _safe_int(r.get("qty_ordered"))
        if q_ord is None:
            anomalies.append({
                "type": "invalid_quantity", "po_id": r["po_id"], "line": str(r["line"]),
                "confidence": 0.45, "needs_human": True,
                "why": f"missing or invalid qty_ordered ({r.get('qty_ordered')!r}) on {r['po_id']} line {r['line']}",
                "sources": [f"{po_file}:row {r['_row']}"],
            })
            continue
        if key not in grouped:
            grouped[key] = {"rows": [r], "ordered": q_ord, "uom": po_uom,
                            "needed": r["needed_on_site"], "po_date": r.get("po_date", "")}
        else:
            grouped[key]["rows"].append(r)
            grouped[key]["ordered"] += q_ord
            anomalies.append({
                "type": "duplicate_po_line", "po_id": r["po_id"], "line": str(r["line"]),
                "confidence": 0.55, "needs_human": True,
                "why": f"duplicate PO line ({r['po_id']} line {r['line']}) across rows {[x['_row'] for x in grouped[key]['rows']]}",
                "sources": [f"{po_file}:row {x['_row']}" for x in grouped[key]["rows"]],
            })

    items = []
    for key, info in grouped.items():
        r = info["rows"][0]
        got = dels_by_key.get(key, [])
        srcs = list(dict.fromkeys(
            [f"{po_file}:row {x['_row']}" for x in info["rows"]] + [f"{del_file}:row {d['_row']}" for d in got]
        ))
        po_uom = info["uom"]
        mismatched = [d for d in got if po_uom and d.get("uom") and d["uom"].strip().lower() != po_uom]
        if mismatched:
            d0 = mismatched[0]
            anomalies.append({
                "type": "uom_mismatch", "po_id": r["po_id"], "line": str(r["line"]),
                "confidence": 0.45, "needs_human": True,
                "why": f"incompatible units on {r['po_id']} line {r['line']}: ordered {info['ordered']} {po_uom} vs delivery {d0['delivery_id']} ({d0['qty_received']} {d0['uom']}); manual unit conversion required",
                "sources": srcs,
            })
            continue
        bad_rec = [d for d in got if _safe_int(d.get("qty_received")) is None]
        if bad_rec:
            d0 = bad_rec[0]
            anomalies.append({
                "type": "invalid_quantity", "po_id": r["po_id"], "line": str(r["line"]),
                "delivery_id": d0.get("delivery_id", ""), "confidence": 0.45, "needs_human": True,
                "why": f"missing or invalid qty_received ({d0.get('qty_received')!r}) on {d0.get('delivery_id', '')} ({r['po_id']} line {r['line']})",
                "sources": srcs,
            })
            continue
        rec = sum(_safe_int(d["qty_received"]) or 0 for d in got)
        short = info["ordered"] - rec
        due = bool(info["needed"]) and config.day_of(info["needed"]) <= today
        if short > 0 and (got or due):
            items.append({"po_id": r["po_id"], "line": str(r["line"]), "item": r["item"], "vendor": r["vendor"],
                          "ordered": info["ordered"], "received": rec, "short_by": short, "uom": po_uom,
                          "needed_on_site": info["needed"], "confidence": 0.95, "needs_human": False,
                          "sources": srcs})
        elif short < 0:
            anomalies.append({
                "type": "over_delivery", "po_id": r["po_id"], "line": str(r["line"]),
                "confidence": 0.6, "needs_human": True,
                "why": f"over-delivery on {r['po_id']} line {r['line']}: ordered {info['ordered']}, received {rec}",
                "sources": srcs,
            })
        for d in got:
            if "damag" in (d.get("note") or "").lower():
                anomalies.append({
                    "type": "damaged_delivery", "po_id": r["po_id"], "line": str(r["line"]),
                    "delivery_id": d["delivery_id"], "confidence": 0.6, "needs_human": True,
                    "why": f"damaged goods on {d['delivery_id']} ({r['po_id']} line {r['line']}): {d.get('note')}",
                    "sources": [f"{del_file}:row {d['_row']}", f"{po_file}:row {r['_row']}"],
                })
            if info["po_date"] and d.get("date") and config.day_of(d["date"]) < config.day_of(info["po_date"]):
                anomalies.append({
                    "type": "early_before_po", "po_id": r["po_id"], "line": str(r["line"]),
                    "delivery_id": d["delivery_id"], "confidence": 0.6, "needs_human": True,
                    "why": f"delivery {d['delivery_id']} ({d['date']}) precedes PO date ({info['po_date']})",
                    "sources": [f"{del_file}:row {d['_row']}", f"{po_file}:row {r['_row']}"],
                })

    orphans = [{"delivery_id": d["delivery_id"], "po_id": d["po_id"], "line": str(d["line"]),
                "qty_received": _safe_int(d.get("qty_received")), "confidence": 0.5, "needs_human": True,
                "why": "delivery references a PO line that does not exist; not matched, not guessing",
                "sources": [f"{del_file}:row {d['_row']}"]}
               for d in dels if (d["po_id"], str(d["line"])) not in known]
    return {"specialist": "delivery_shortfall", "items": items, "unmatched_deliveries": orphans, "anomalies": anomalies}


def _check_spec_rule(rule, req_val, quoted_val):
    if not (quoted_val or "").strip() or quoted_val.strip().lower() == "missing":
        return "missing"
    if rule in ("kaic_min", "min_num"):
        req_num, got_num = _first_number(req_val), _first_number(quoted_val)
        if req_num is None or got_num is None:
            return "missing"
        return "compliant" if got_num >= req_num else "deviation"
    if rule == "max_num":
        req_num, got_num = _first_number(req_val), _first_number(quoted_val)
        if req_num is None or got_num is None:
            return "missing"
        return "compliant" if got_num <= req_num else "deviation"
    if rule == "exact_ci":
        return "compliant" if quoted_val.strip().lower() == req_val.strip().lower() else "deviation"
    return "compliant" if req_val.strip().lower() in quoted_val.strip().lower() else "deviation"


def _quote_spec_val(quote_row: dict, field: str) -> str:
    if field and quote_row.get(field):
        return str(quote_row.get(field) or "")
    raw_sv = (quote_row.get("spec_values") or "").strip()
    if raw_sv:
        try:
            parsed = json.loads(raw_sv)
            if isinstance(parsed, dict) and field in parsed:
                return str(parsed.get(field) or "")
        except json.JSONDecodeError:
            pass
    return ""


def spec_compliance(p):
    """Compare vendor quotes line-by-line against project specs, citing both documents."""
    pkg = p.get("package_id", "PKG-SG480")
    specs = [r for r in read_table("specs") if not pkg or r["package_id"].lower() == pkg.lower()]
    quotes = [r for r in read_table("quotes") if not pkg or r["package_id"].lower() == pkg.lower()]
    pdf_specs = documents.extract_quote_specs_from_pdfs(config.work())
    qids = set(p.get("quote_ids") or [])
    if qids:
        quotes = [q for q in quotes if q["quote_id"] in qids]
    items = []
    for q in quotes:
        checks, deviations, missing, srcs = [], [], [], [f"quotes.csv:row {q['_row']}"]
        item_spans = []
        pdf_q = pdf_specs.get(q["quote_id"]) or {}
        pdf_src_map = pdf_q.get("source_by_field") or {}
        pdf_span_map = pdf_q.get("evidence_spans") or {}
        for s in specs:
            if s["package_id"] != q["package_id"]:
                continue
            mapped_field, mapped_rule = SPEC_FIELD_MAP.get(s["spec_id"], ("", "contains"))
            field = (s.get("field") or "").strip() or mapped_field
            rule = (s.get("rule") or "").strip() or mapped_rule
            got = _quote_spec_val(q, field)
            used_pdf_cite = ""
            matched_span = None
            if not got and field and pdf_q.get(field):
                got = str(pdf_q[field])
                used_pdf_cite = pdf_src_map.get(field, "")
                matched_span = pdf_span_map.get(field)
            elif got and field and pdf_q.get(field) and pdf_span_map.get(field):
                p_val = str(pdf_q[field]).strip().lower()
                g_val = str(got).strip().lower()
                if p_val == g_val or p_val in g_val or g_val in p_val:
                    used_pdf_cite = pdf_src_map.get(field, "")
                    matched_span = pdf_span_map.get(field)
            st = _check_spec_rule(rule, s["required_value"], got)
            c_src = [f"specs.csv:row {s['_row']}", f"quotes.csv:row {q['_row']}"]
            if used_pdf_cite and used_pdf_cite not in c_src:
                c_src.append(used_pdf_cite)
            srcs.extend(c_src)
            chk = {"spec_id": s["spec_id"], "requirement": s["requirement"],
                   "required": s["required_value"], "quoted": got or "(missing)",
                   "status": st, "sources": c_src}
            if isinstance(matched_span, dict) and matched_span.get("source") and matched_span.get("text"):
                chk["evidence_span"] = matched_span
                if matched_span not in item_spans:
                    item_spans.append(matched_span)
            checks.append(chk)
            if st == "deviation":
                deviations.append(f"{s['requirement']}: quoted {got!r} vs required {s['required_value']!r}")
            elif st == "missing":
                missing.append(s["requirement"])
        overall = "incomplete" if missing else ("non_compliant" if deviations else "compliant")
        conf = 0.5 if overall == "incomplete" else 0.95
        entry = {
            "quote_id": q["quote_id"], "package_id": q["package_id"], "vendor": q["vendor"],
            "overall_status": overall, "deviations": deviations, "missing": missing,
            "checks": checks, "confidence": conf, "needs_human": conf < HUMAN_BELOW,
            "sources": sorted(set(srcs)),
        }
        if item_spans:
            entry["evidence_spans"] = item_spans
            entry["evidence_span"] = item_spans[0]
        items.append(entry)
    return {"specialist": "spec_compliance", "items": items}


def bid_and_lead_time(p):
    """Rank commercial bids, flag exclusions, and produce honest lead-time ranges vs baseline."""
    pkg = p.get("package_id", "PKG-SG480")
    budget = p.get("budget_usd")
    quotes = [r for r in read_table("quotes") if not pkg or r["package_id"].lower() == pkg.lower()]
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
        hist = historical_lead_time(q["vendor"], sub["package"] if sub else pkg)
        low_lt = min(quoted_lt, baseline_lt, hist["p50_days"] or quoted_lt)
        high_lt = max(quoted_lt, baseline_lt, hist["p80_days"] or quoted_lt) + 15
        exp_lt = hist["p50_days"] if hist["p50_days"] is not None else round((quoted_lt + baseline_lt) / 2)
        conf = 0.55 if lt_conflict else 0.88
        notes = []
        if lt_conflict:
            notes.append(f"quoted {quoted_lt}d lead time conflicts with submittal baseline {baseline_lt}d ({gap}d gap)")
        if hist["insufficient_history"]:
            notes.append(f"insufficient history (n={hist['sample_size']} < {MIN_HISTORY_SAMPLES})")
        else:
            notes.append(f"history P50/P80={hist['p50_days']}/{hist['p80_days']}d (n={hist['sample_size']})")
        if q["exclusions"] and q["exclusions"].lower() != "none":
            notes.append(f"exclusions: {q['exclusions']}")
        if budget and price > budget:
            notes.append(f"exceeds budget ${budget:,} by ${price - budget:,}")
        items.append({
            "quote_id": q["quote_id"], "package_id": q["package_id"], "vendor": q["vendor"],
            "vendor_email": q["vendor_email"], "commercial_rank": rank, "price_usd": price,
            "quoted_lead_days": quoted_lt, "baseline_lead_days": baseline_lt,
            "lead_time_range_days": [low_lt, exp_lt, high_lt], "lead_time_conflict": lt_conflict,
            "history_lead_time": hist,
            "exclusions": q["exclusions"], "within_budget": True if not budget else price <= budget,
            "confidence": conf, "needs_human": conf < HUMAN_BELOW,
            "why": "; ".join(notes) if notes else f"lowest/clean quote at ${price:,}, {quoted_lt}d lead",
            "sources": srcs,
        })
    return {"specialist": "bid_and_lead_time", "items": items}


def what_if_schedule(p):
    """Pure read-only deterministic sensitivity simulator: project submittal slip, lead-time change, or activity slip."""
    today = state.day()
    wd = config.work()
    sub_file = ingest.table_filename("submittals", wd)
    sched_file = ingest.table_filename("schedule", wd)
    sub_rows = read_table("submittals")
    subs = {r["submittal_id"]: r for r in sub_rows}
    acts = {r["activity_id"]: r for r in read_table("schedule")}

    slip_days = int(p.get("slip_days") if p.get("slip_days") is not None else (p.get("slip") or 0))
    act_slip_days = int(p.get("activity_slip_days") or 0)
    lead_override = p.get("lead_time_days")
    lead_override = int(lead_override) if lead_override is not None and str(lead_override).strip() != "" else None
    use_wd = bool(p.get("use_working_days"))

    target_act = str(p.get("activity_id") or "").strip().upper()
    sids = list(p.get("submittal_ids") or [])
    if p.get("submittal_id"):
        sid_one = str(p["submittal_id"]).strip().upper()
        if sid_one and sid_one not in sids:
            sids.append(sid_one)
    if not sids and target_act:
        sids = [r["submittal_id"] for r in sub_rows if str(r.get("activity_id") or "").strip().upper() == target_act]
    if not sids:
        pkg = (p.get("package_id") or "").strip().lower()
        if pkg:
            sids = [r["submittal_id"] for r in sub_rows if pkg in (r.get("package") or "").lower()]
        else:
            sids = [r["submittal_id"] for r in sub_rows if not ingest.is_closed_submittal_status(r.get("status", ""))]

    def _calc(ret_day: int, rev_d: int, ld_d: int, need_day: int, flt_val: int | None) -> dict:
        arr = ret_day + rev_d + ld_d
        cal_sl = need_day - arr
        w_sl, hols = config.working_days_between(config.date_of(arr), config.date_of(need_day))
        sl = w_sl if use_wd else cal_sl
        if flt_val is not None:
            lvl = "ok" if sl >= 0 else ("consumes_float" if -sl <= flt_val else "delays_activity")
            fleft = flt_val if sl >= 0 else (flt_val + sl)
        else:
            lvl = "ok" if sl >= 0 else "float_unknown"
            fleft = None
        return {
            "level": lvl,
            "slack_days": sl,
            "cal_slack_days": cal_sl,
            "working_slack_days": w_sl,
            "holidays_skipped": hols,
            "float_left_days": fleft,
            "arrive_date": config.date_of(arr).isoformat(),
            "needed_on_site": config.date_of(need_day).isoformat(),
            "lead_time_days": ld_d,
        }

    items = []
    all_srcs = []
    for sid in sids:
        s = subs.get(sid)
        if not s:
            items.append({
                "submittal_id": sid, "before": {"level": "unknown"}, "after": {"level": "unknown"},
                "turned_red": False, "turned_amber": False, "worsened": False,
                "confidence": 0.0, "needs_human": True, "sources": [], "why": "submittal not found",
            })
            continue
        a = acts.get(s.get("activity_id", ""))
        src = [f"{sub_file}:row {s['_row']}"] + ([f"{sched_file}:row {a['_row']}"] if a else [])
        all_srcs.extend(src)
        raw_lt = str(s.get("lead_time_days") or "").strip()
        if not a or not a.get("needed_on_site") or ((not raw_lt or not re.match(r"^\d+$", raw_lt)) and lead_override is None):
            items.append({
                "submittal_id": sid, "package": s["package"], "activity_id": s.get("activity_id", ""),
                "before": {"level": "unknown", "slack_days": None, "float_left_days": None},
                "after": {"level": "unknown", "slack_days": None, "float_left_days": None},
                "turned_red": False, "turned_amber": False, "worsened": False,
                "confidence": 0.4, "needs_human": True, "sources": src,
                "why": "lead time, schedule activity, or needed_on_site date missing; not estimating",
            })
            continue
        has_eta = bool(s.get("eta"))
        base_ret = config.day_of(s["eta"]) if has_eta else today + 7
        raw_rev = str(s.get("review_days") or "").strip()
        rev_days = int(raw_rev) if raw_rev.isdigit() else 0
        base_lt = int(raw_lt) if re.match(r"^\d+$", raw_lt) else int(lead_override or 0)
        new_lt = int(lead_override) if lead_override is not None else base_lt
        base_need = config.day_of(a["needed_on_site"])
        new_need = base_need - act_slip_days
        raw_flt = str(a.get("float_days") or "").strip()
        flt = int(raw_flt) if re.match(r"^-?\d+$", raw_flt) else None

        before = _calc(base_ret, rev_days, base_lt, base_need, flt)
        after = _calc(base_ret + slip_days, rev_days, new_lt, new_need, flt)
        turned_red = before["level"] != "delays_activity" and after["level"] == "delays_activity"
        turned_amber = before["level"] == "ok" and after["level"] == "consumes_float"
        worsened = _LEVEL_RANK.get(after["level"], 9) < _LEVEL_RANK.get(before["level"], 9)
        conf = 0.9 if has_eta else 0.65
        if flt is None and after["level"] != "ok":
            conf = 0.45
        items.append({
            "submittal_id": sid,
            "package": s["package"],
            "vendor": s.get("vendor", ""),
            "activity_id": a["activity_id"],
            "activity_baseline_float_days": flt,
            "before": before,
            "after": after,
            "delta_slack_days": after["slack_days"] - before["slack_days"],
            "turned_red": turned_red,
            "turned_amber": turned_amber,
            "worsened": worsened,
            "confidence": conf,
            "needs_human": conf < HUMAN_BELOW or turned_red,
            "sources": src,
            "why": f"{sid} ({s['package']}): {before['level']} ({before['slack_days']}d slack, float_left={before['float_left_days']}) -> "
                   f"{after['level']} ({after['slack_days']}d slack, float_left={after['float_left_days']})",
        })

    items.sort(key=lambda it: (
        0 if it.get("turned_red") else (1 if it.get("turned_amber") else 2),
        _LEVEL_RANK.get((it.get("after") or {}).get("level"), 9),
        (it.get("after") or {}).get("slack_days") if isinstance((it.get("after") or {}).get("slack_days"), (int, float)) else 999999,
    ))
    newly_red = [it["submittal_id"] for it in items if it.get("turned_red")]
    newly_amber = [it["submittal_id"] for it in items if it.get("turned_amber")]
    before_red = sum(1 for it in items if (it.get("before") or {}).get("level") == "delays_activity")
    after_red = sum(1 for it in items if (it.get("after") or {}).get("level") == "delays_activity")
    confs = [it["confidence"] for it in items if isinstance(it.get("confidence"), (int, float))]
    return {
        "specialist": "what_if_schedule",
        "scenario": {
            "submittal_ids": sids if len(sids) <= 10 else sids[:10],
            "activity_id": target_act or None,
            "slip_days": slip_days,
            "lead_time_days": lead_override,
            "activity_slip_days": act_slip_days,
            "use_working_days": use_wd,
        },
        "evaluated_count": len(items),
        "before_red_count": before_red,
        "after_red_count": after_red,
        "newly_red": newly_red,
        "newly_amber": newly_amber,
        "summary": f"Simulated {len(items)} item(s): RED {before_red} -> {after_red}"
                   + (f"; newly RED: {', '.join(newly_red)}" if newly_red else "; 0 new RED transitions")
                   + (f"; newly AMBER: {', '.join(newly_amber)}" if newly_amber else ""),
        "confidence": round(min(confs), 2) if confs else 0.9,
        "sources": list(dict.fromkeys(all_srcs)),
        "items": items,
    }


SPECIALISTS = {
    "schedule_risk": {"fn": schedule_risk, "takes": {"submittal_ids": "list[str] (optional; omit or pass {} to evaluate ALL open submittals)", "package_id": "str (optional)", "use_working_days": "bool (optional)"},
                      "returns": "ranked items[{submittal_id, level (delays_activity|consumes_float|unknown|ok), slack_days (float remaining vs needed_on_site; negative means late), working_slack_days, activity_baseline_float_days, history_sample_size, confidence, needs_human, sources}]"},
    "delivery_shortfall": {"fn": delivery_shortfall, "takes": {},
                           "returns": "items[shortages], unmatched_deliveries[]"},
    "spec_compliance": {"fn": spec_compliance, "takes": {"package_id": "str (e.g. PKG-SG480)"},
                        "returns": "items[{quote_id, vendor, overall_status, deviations, missing, confidence, sources}]"},
    "bid_and_lead_time": {"fn": bid_and_lead_time, "takes": {"package_id": "str", "budget_usd": "int (optional)"},
                          "returns": "items[{quote_id, vendor, commercial_rank, price_usd, lead_time_range_days, lead_time_conflict, confidence, sources}]"},
    "what_if_schedule": {"fn": what_if_schedule,
                         "takes": {"submittal_id": "str (optional)", "activity_id": "str (optional)", "slip_days": "int (optional)", "lead_time_days": "int (optional)", "activity_slip_days": "int (optional)"},
                         "returns": "before/after levels, slack_days, float_left_days, newly_red[], newly_amber[], sources[]"},
}
