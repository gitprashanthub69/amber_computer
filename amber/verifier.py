"""Deterministic output verifier: checks citations, recomputes specialist numbers, and enforces confidence/sources."""
import csv
import json
import os
import re
from . import config, documents, ingest, state, specialists
from .dataset import read_table

VERIFIER_VERSION = "1"
ROW_RE = re.compile(r"^([A-Za-z0-9_.-]+\.(?:csv|xlsx)):rows?\s+(\d+(?:\s*,\s*(?:row\s+)?\d+)*)$")
ROWS_RE = re.compile(r"^([A-Za-z0-9_.-]+\.(?:csv|xlsx)):rows?\s+(\d+)-(\d+)$")
PDF_RE = re.compile(r"^([A-Za-z0-9_./-]+\.pdf):pages?\s+(\d+(?:\s*-\s*\d+|\s*,\s*(?:page\s+)?\d+)*)$", re.I)
INBOX_RE = re.compile(r"^inbox\.jsonl:([A-Za-z0-9_-]+)$")
NEMA_TEXT_RE = re.compile(r"\bNEMA\s+([A-Z0-9]+)\b", re.I)
SUB_ID_RE = re.compile(r"\b(SUB-\d+)\b")
PO_ID_RE = re.compile(r"\b(PO-\d+)\b")
QUOTE_ID_RE = re.compile(r"\b(Q-\d+)\b")
SLACK_TEXT_RE = re.compile(r"slack(?:\s*:|\s+of)?\s*(-?\d+)\s*d(?:ay)?s?", re.I)
SHORT_TEXT_RE = re.compile(r"short(?:fall)?(?:\s+by|\s+of)?\s*(\d+)\b", re.I)
ORD_REC_RE = re.compile(r"ordered\s+(\d+)\s*,\s*received\s+(\d+)", re.I)
QUOTED_KAIC_RE = re.compile(r"quoted\s+(\d+(?:\.\d+)?)\s*kAIC", re.I)
QUOTED_LEAD_RE = re.compile(r"quoted\s+(\d+)\s*d(?:ay)?s?\s+lead", re.I)


def _csv_row_count(filename: str, work_dir: str) -> int | None:
    return ingest.count_table_rows(filename, work_dir)


def _inbox_ids(work_dir: str) -> set[str]:
    path = os.path.join(work_dir, "inbox.jsonl")
    if not os.path.exists(path):
        return set()
    ids = set()
    with open(path) as f:
        for line in f:
            if line.strip():
                em = json.loads(line)
                if em.get("day", 0) <= state.day():
                    ids.add(str(em.get("id")))
    return ids


def verify_citation(cite: str, work_dir: str | None = None, _cache: dict | None = None) -> tuple[bool, str]:
    """Verify a single citation string against the active workspace files."""
    if not isinstance(cite, str) or not cite.strip():
        return False, f"empty or invalid citation {cite!r}"
    c = cite.strip()
    wd = work_dir or config.work()
    row_cache = _cache.setdefault("rows", {}) if _cache is not None else None

    def _get_rows(fname):
        if row_cache is not None and fname in row_cache:
            return row_cache[fname]
        val = _csv_row_count(fname, wd)
        if row_cache is not None:
            row_cache[fname] = val
        return val

    m_row = ROW_RE.match(c)
    if m_row:
        fname = m_row.group(1)
        nums = [int(x) for x in re.findall(r"\d+", m_row.group(2))]
        n = _get_rows(fname)
        if n is None:
            return False, f"cited file does not exist: {fname}"
        for rnum in nums:
            if rnum < 2 or rnum > n + 1:
                return False, f"cited row {rnum} out of bounds for {fname} (valid 2..{n + 1})"
        return True, "ok"

    m_rows = ROWS_RE.match(c)
    if m_rows:
        fname, a, b = m_rows.group(1), int(m_rows.group(2)), int(m_rows.group(3))
        n = _get_rows(fname)
        if n is None:
            return False, f"cited file does not exist: {fname}"
        if a < 2 or b < a or b > n + 1:
            return False, f"cited row range {a}-{b} out of bounds for {fname} (valid 2..{n + 1})"
        return True, "ok"

    if c == "inbox.jsonl" and os.path.exists(os.path.join(wd, "inbox.jsonl")):
        return True, "ok"

    m_in = INBOX_RE.match(c)
    if m_in:
        eid = m_in.group(1)
        if _cache is not None:
            if "inbox" not in _cache:
                _cache["inbox"] = _inbox_ids(wd)
            inbox_ids = _cache["inbox"]
        else:
            inbox_ids = _inbox_ids(wd)
        if eid not in inbox_ids:
            return False, f"cited inbox email not found: {eid}"
        return True, "ok"

    m_pdf = PDF_RE.match(c)
    if m_pdf:
        fname = m_pdf.group(1)
        spec = m_pdf.group(2)
        if "-" in spec:
            parts = [int(x) for x in re.findall(r"\d+", spec)]
            if len(parts) != 2 or parts[1] < parts[0]:
                return False, f"invalid PDF page range: {c!r}"
            pages = list(range(parts[0], parts[1] + 1))
        else:
            pages = [int(x) for x in re.findall(r"\d+", spec)]
        pdf_cache = _cache.setdefault("pdf_pages", {}) if _cache is not None else None
        for pnum in pages:
            key = (fname, pnum)
            if pdf_cache is not None and key in pdf_cache:
                ok_p, txt_or_err = pdf_cache[key]
            else:
                ok_p, txt_or_err, _ = documents.get_pdf_page_text(fname, pnum, wd)
                if pdf_cache is not None:
                    pdf_cache[key] = (ok_p, txt_or_err)
            if not ok_p:
                return False, txt_or_err
        return True, "ok"

    return False, f"unrecognized citation format: {c!r}"


def _has_table(work_dir: str, stem: str) -> bool:
    return ingest.has_table(stem, work_dir)


def _build_baselines(work_dir: str) -> dict:
    sub_ids = [r["submittal_id"] for r in read_table("submittals")] if _has_table(work_dir, "submittals") else []
    sched_items = specialists.schedule_risk({"submittal_ids": sub_ids})["items"] if sub_ids else []
    short_items = specialists.delivery_shortfall({})["items"] if _has_table(work_dir, "purchase_orders") else []
    quotes = read_table("quotes") if _has_table(work_dir, "quotes") else []
    spec_items = specialists.spec_compliance({"package_id": ""})["items"] if quotes and _has_table(work_dir, "specs") else []
    bid_items = specialists.bid_and_lead_time({"package_id": ""})["items"] if quotes else []
    return {
        "schedule": {it["submittal_id"]: it for it in sched_items},
        "shortages": {(it["po_id"], str(it["line"])): it for it in short_items},
        "shortages_by_po": {it["po_id"]: it for it in short_items},
        "quotes": {q["quote_id"]: q for q in quotes},
        "spec": {it["quote_id"]: it for it in spec_items},
        "bids": {it["quote_id"]: it for it in bid_items},
    }


def _as_int(val):
    try:
        return int(val)
    except (TypeError, ValueError):
        return None


def _expand_pdf_pages(cite: str) -> tuple[str, list[int]] | None:
    m = PDF_RE.match(cite.strip())
    if not m:
        return None
    fname, spec = m.group(1), m.group(2)
    nums = [int(x) for x in re.findall(r"\d+", spec)]
    if "-" in spec and len(nums) == 2 and nums[1] >= nums[0]:
        return fname, list(range(nums[0], nums[1] + 1))
    return fname, nums


def _collect_cited_pdf_text(sources: list, work_dir: str, _cache: dict | None = None) -> str:
    """Return combined extracted text for valid PDF page citations on an item."""
    chunks = []
    pdf_cache = _cache.setdefault("pdf_pages", {}) if _cache is not None else None
    for s in sources or []:
        parsed = _expand_pdf_pages(str(s)) if isinstance(s, str) else None
        if not parsed:
            continue
        fname, pages = parsed
        for pnum in pages:
            key = (fname, pnum)
            if pdf_cache is not None and key in pdf_cache:
                ok_p, txt = pdf_cache[key]
            else:
                ok_p, txt, _ = documents.get_pdf_page_text(fname, pnum, work_dir)
                if pdf_cache is not None:
                    pdf_cache[key] = (ok_p, txt)
            if ok_p:
                chunks.append(txt)
    return "\n".join(chunks)


def _check_numbers(item: dict, category: str, base: dict, work_dir: str | None = None, _cache: dict | None = None) -> list[str]:
    errs = []
    text = f"{item.get('item', '')} {item.get('detail', '')} {item.get('why', '')}"

    # 1. Schedule risk numeric verification
    sid = item.get("submittal_id")
    if not sid:
        m = SUB_ID_RE.search(str(item.get("item", "")))
        if m:
            sid = m.group(1)
    if sid and sid in base["schedule"]:
        exp = base["schedule"][sid]
        if "slack_days" in item and item["slack_days"] is not None:
            got_sl = _as_int(item["slack_days"])
            if got_sl is None or exp.get("slack_days") is None or got_sl != int(exp["slack_days"]):
                errs.append(f"{sid}: reported slack_days={item['slack_days']} != recomputed {exp.get('slack_days')}")
        if category == "schedule_risks" and item.get("level") and item["level"] != exp.get("level"):
            errs.append(f"{sid}: reported level={item['level']!r} != recomputed {exp.get('level')!r}")
        m_sl = SLACK_TEXT_RE.search(text)
        if m_sl and exp.get("slack_days") is not None and int(m_sl.group(1)) != int(exp["slack_days"]):
            errs.append(f"{sid}: text slack {m_sl.group(1)}d != recomputed {exp['slack_days']}d")
    elif category == "schedule_risks" and sid:
        errs.append(f"unknown submittal_id {sid!r} in schedule_risks")

    # 2. Delivery shortage numeric verification
    po_id = item.get("po_id")
    line = item.get("line")
    if not po_id:
        m_po = PO_ID_RE.search(str(item.get("item", "")) + " " + str(item.get("detail", "")))
        if m_po:
            po_id = m_po.group(1)
    if po_id:
        line_key = re.sub(r"^\s*line\s*#?\s*", "", str(line), flags=re.I).strip() if line is not None else None
        exp = base["shortages"].get((po_id, line_key)) if line_key is not None else base["shortages_by_po"].get(po_id)
        if category == "shortages" and not exp:
            errs.append(f"shortage ({po_id}, line {line}) does not match recomputation")
        elif exp:
            for fld in ("ordered", "received", "short_by"):
                if fld in item and item[fld] is not None:
                    got_v = _as_int(item[fld])
                    if got_v is None or got_v != int(exp[fld]):
                        errs.append(f"{po_id} line {exp['line']}: {fld}={item[fld]} != recomputed {exp[fld]}")
            m_sh = SHORT_TEXT_RE.search(text)
            if m_sh and int(m_sh.group(1)) != int(exp["short_by"]):
                errs.append(f"{po_id}: text short_by {m_sh.group(1)} != recomputed {exp['short_by']}")
            m_or = ORD_REC_RE.search(text)
            if m_or and (int(m_or.group(1)) != int(exp["ordered"]) or int(m_or.group(2)) != int(exp["received"])):
                errs.append(f"{po_id}: text ordered/received ({m_or.group(1)}/{m_or.group(2)}) != recomputed ({exp['ordered']}/{exp['received']})")

    # 3. Quote / spec / lead-time numeric verification
    qid = item.get("quote_id")
    if not qid:
        m_q = QUOTE_ID_RE.search(str(item.get("item", "")) + " " + str(item.get("detail", "")))
        if m_q:
            qid = m_q.group(1)
    if qid and qid in base["quotes"]:
        q = base["quotes"][qid]
        if "price_usd" in item and item["price_usd"] is not None and int(item["price_usd"]) != int(q["price_usd"]):
            errs.append(f"{qid}: price_usd={item['price_usd']} != {q['price_usd']}")
        if "quoted_lead_days" in item and item["quoted_lead_days"] is not None and int(item["quoted_lead_days"]) != int(q["quoted_lead_days"]):
            errs.append(f"{qid}: quoted_lead_days={item['quoted_lead_days']} != {q['quoted_lead_days']}")
        m_ka = QUOTED_KAIC_RE.search(text)
        if m_ka:
            exp_ka = specialists._first_number(q.get("short_circuit_kaic", ""))
            if exp_ka is not None and float(m_ka.group(1)) != float(exp_ka):
                errs.append(f"{qid}: quoted kAIC {m_ka.group(1)} != {exp_ka}")
        m_ld = QUOTED_LEAD_RE.search(text)
        if m_ld and int(m_ld.group(1)) != int(q["quoted_lead_days"]):
            errs.append(f"{qid}: quoted lead {m_ld.group(1)}d != {q['quoted_lead_days']}d")

    # 4. Cited PDF page claim check (verifies kAIC, NEMA, quoted lead against cited page text)
    pdf_txt = _collect_cited_pdf_text(item.get("sources") or [], work_dir, _cache) if work_dir else ""
    if pdf_txt:
        norm_pdf = re.sub(r"\s+", " ", pdf_txt).lower()
        for m_ka in QUOTED_KAIC_RE.finditer(text):
            val = m_ka.group(1)
            if not re.search(rf"\b{re.escape(val)}\s*kaic\b", norm_pdf):
                errs.append(f"cited PDF page(s) do not contain quoted {val} kAIC")
        for m_nm in NEMA_TEXT_RE.finditer(text):
            nval = m_nm.group(1).lower()
            if not re.search(rf"\bnema\s+{re.escape(nval)}\b", norm_pdf):
                errs.append(f"cited PDF page(s) do not contain NEMA {m_nm.group(1)}")
        for m_ld in QUOTED_LEAD_RE.finditer(text):
            dval = m_ld.group(1)
            if not re.search(rf"\b{re.escape(dval)}\s*(?:calendar\s+|business\s+)?days?\b", norm_pdf):
                errs.append(f"cited PDF page(s) do not contain {dval} days lead time")

    return errs


_APPROVAL_REQ_RE = re.compile(r"\b(?:pending|awaiting|for)\s+(?:my|your|user|human)?\s*approval\b", re.I)
_EMPTY_APPROVAL_OK_RE = re.compile(r"\b(?:no\s+(?:unresponsive|vendor|email|notice|action)|0\s+(?:email|notice|vendor)|none\b)", re.I)
_NEXT_DAYS_RE = re.compile(r"\b(?:due|scheduled|needed)?.*?\bwithin\s+(?:the\s+)?next\s+(\d+)\s+days?\b|\bwithin\s+(?:the\s+)?next\s+(\d+)\s+days?\b", re.I)
_LAST_DAYS_RE = re.compile(r"\b(?:within|in)\s+(?:the\s+)?(?:last|past)\s+\d+\s+days?\b", re.I)


def _check_goal_semantics(report: dict, work_dir: str) -> list[dict]:
    """Catch high-impact goal-vs-output semantic mismatches (approval bypass via draft_email, inverted date windows)."""
    errs = []
    goal = str(report.get("goal") or "")
    summary = str(report.get("summary") or "")
    if not goal and not summary:
        return errs

    # 1. Approval gate semantic check: "pending my approval" / "for user approval" cannot be satisfied via draft_email alone.
    if _APPROVAL_REQ_RE.search(goal) or _APPROVAL_REQ_RE.search(summary):
        pend = report.get("pending_approvals") or []
        sent_job = int(report.get("emails_sent_job") or 0)
        has_send_act = False
        has_draft_act = False
        jid = report.get("job_id")
        if jid is not None:
            try:
                acts = state.list_actions(int(jid))
                has_send_act = any(a.get("tool") == "send_email" for a in acts)
                has_draft_act = any(a.get("tool") == "draft_email" for a in acts)
            except Exception:
                pass
        claims_drafted = bool(re.search(r"\b(drafted|prepared|queued)\b", summary, re.I)) and _APPROVAL_REQ_RE.search(summary)
        if not pend and sent_job == 0 and not has_send_act and (
            has_draft_act or claims_drafted or not _EMPTY_APPROVAL_OK_RE.search(summary)
        ):
            errs.append({
                "scope": "goal_semantics",
                "item": "pending_approvals",
                "reason": "goal/summary requires emails pending human approval, but pending_approvals is empty (call send_email, not draft_email)",
            })

    # 2. Temporal window check for PO due queries ("within the next N days").
    if _NEXT_DAYS_RE.search(goal) and re.search(r"\b(?:purchase orders?|pos?)\b", goal, re.I):
        if _LAST_DAYS_RE.search(summary):
            errs.append({
                "scope": "goal_semantics",
                "item": "summary",
                "reason": "goal requested items due within the 'next N days', but summary inverted window to 'last/past N days'",
            })
        as_of = str(report.get("as_of_date") or "").strip()[:10]
        if not as_of:
            as_of = config.date_of(int(report.get("as_of_day", state.day()))).isoformat()
        if _has_table(work_dir, "purchase_orders"):
            po_dates = {}
            for r in ingest.load_table("purchase_orders", work_dir):
                pid = str(r.get("po_id") or "").upper()
                nd = str(r.get("needed_on_site") or "")[:10]
                if pid and nd and pid not in po_dates:
                    po_dates[pid] = nd
            past_due_pos = []
            sum_low = summary.lower()
            clarifies_none = bool(re.search(r"\b(none|zero|0\s+(?:po|purchase order)|no\s+(?:po|purchase order)s?\s+(?:are|with|due|found))\b", sum_low))
            for f in report.get("findings") or []:
                if not isinstance(f, dict):
                    continue
                det = f"{f.get('item', '')} {f.get('detail', '')}"
                if any(w in det.lower() for w in ("past due", "past-due", "prior", "outside")):
                    continue
                for m in PO_ID_RE.finditer(det):
                    pid = m.group(1).upper()
                    nd = po_dates.get(pid, "")
                    if nd and nd < as_of and not clarifies_none:
                        past_due_pos.append(f"{pid} (needed_on_site {nd} < {as_of})")
            if past_due_pos:
                errs.append({
                    "scope": "goal_semantics",
                    "item": "findings",
                    "reason": f"reported past-due PO(s) as matching 'next N days' window without distinguishing as_of_date {as_of}: {', '.join(list(dict.fromkeys(past_due_pos)))}",
                })
    return errs


def verify_report(report: dict, work_dir: str | None = None) -> dict:
    """Verify report citations, confidence/sources completeness, and recomputed specialist numbers.
    Mutates failing item confidences (capped at 0.4) and appends reasons to needs_human."""
    wd = work_dir or config.work()
    base = _build_baselines(wd)
    cite_cache = {}
    failures = []
    checked = 0
    passed = 0
    valid_sources = []

    needs_human = list(report.get("needs_human") or [])

    def add_human(msg: str):
        if msg not in needs_human:
            needs_human.append(msg)

    # Verify top-level sources
    for cite in list(report.get("sources") or []):
        checked += 1
        ok, reason = verify_citation(cite, wd, _cache=cite_cache)
        if ok:
            passed += 1
            valid_sources.append(cite)
        else:
            failures.append({"scope": "report.sources", "citation": cite, "reason": reason})
            add_human(f"Verifier flagged invalid top-level source {cite!r}: {reason}")

    # Verify structured findings across all report sections
    for cat in ("findings", "schedule_risks", "shortages", "conflicts"):
        items = report.get(cat) or []
        for idx, it in enumerate(items):
            if not isinstance(it, dict):
                continue
            checked += 1
            item_errs = []
            label = it.get("item") or it.get("submittal_id") or it.get("po_id") or it.get("quote_id") or f"{cat}[{idx}]"

            conf = it.get("confidence")
            if not isinstance(conf, (int, float)) or isinstance(conf, bool) or not (0.0 <= float(conf) <= 1.0):
                item_errs.append("missing or invalid confidence")

            srcs = it.get("sources")
            if not isinstance(srcs, list) or not srcs:
                item_errs.append("missing non-empty sources list")
            else:
                for cite in srcs:
                    ok, reason = verify_citation(cite, wd, _cache=cite_cache)
                    if not ok:
                        item_errs.append(f"invalid source {cite!r} ({reason})")
                    else:
                        valid_sources.append(cite)

            item_errs.extend(_check_numbers(it, cat, base, work_dir=wd, _cache=cite_cache))

            if item_errs:
                cur_c = float(conf) if isinstance(conf, (int, float)) and not isinstance(conf, bool) else 0.4
                it["confidence"] = round(min(cur_c, 0.4), 2)
                reason_str = "; ".join(item_errs)
                failures.append({"scope": f"{cat}[{idx}]", "item": label, "reason": reason_str})
                add_human(f"Verifier flagged {label} ({cat}): {reason_str}")
            else:
                passed += 1

    # Semantic contract checks (approval gate usage & future date-window consistency)
    sem_errs = _check_goal_semantics(report, wd)
    if sem_errs:
        for se in sem_errs:
            checked += 1
            failures.append(se)
            add_human(f"Verifier semantic check flagged {se['item']}: {se['reason']}")
    elif _APPROVAL_REQ_RE.search(str(report.get("goal") or "")) or (
        _NEXT_DAYS_RE.search(str(report.get("goal") or "")) and re.search(r"\b(?:purchase orders?|pos?)\b", str(report.get("goal") or ""), re.I)
    ):
        checked += 1
        passed += 1

    if failures:
        cur_top = report.get("confidence")
        top_c = float(cur_top) if isinstance(cur_top, (int, float)) and not isinstance(cur_top, bool) else 0.4
        report["confidence"] = round(min(top_c, 0.4), 2)

    report["needs_human"] = needs_human
    verification = {
        "checked": checked,
        "passed": passed,
        "failed": failures,
        "verifier_version": VERIFIER_VERSION,
    }
    report["verification"] = verification
    return {
        "verification": verification,
        "valid_sources": list(dict.fromkeys(valid_sources)),
    }
