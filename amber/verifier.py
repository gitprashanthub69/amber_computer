"""Deterministic output verifier: checks citations, recomputes specialist numbers, and enforces confidence/sources."""
import csv
import datetime as dt
import json
import logging
import os
import re
import sqlite3
from . import config, documents, ingest, replies, security, state, specialists
from .dataset import read_table

logger = logging.getLogger(__name__)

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

    po_line_totals = {}
    po_totals = {}
    if _has_table(work_dir, "purchase_orders"):
        del_line = {}
        del_po = {}
        if _has_table(work_dir, "deliveries"):
            for d in ingest.load_table("deliveries", work_dir):
                pid = str(d.get("po_id") or "").upper()
                ln = str(d.get("line") or "").strip()
                q = _as_int(d.get("qty_received")) or 0
                if pid:
                    del_line[(pid, ln)] = del_line.get((pid, ln), 0) + q
                    del_po[pid] = del_po.get(pid, 0) + q
        for r in ingest.load_table("purchase_orders", work_dir):
            pid = str(r.get("po_id") or "").upper()
            ln = str(r.get("line") or "").strip()
            qo = _as_int(r.get("qty_ordered")) or 0
            if not pid:
                continue
            key = (pid, ln)
            cur = po_line_totals.setdefault(key, {"po_id": pid, "line": ln, "ordered": 0, "received": del_line.get(key, 0), "short_by": 0})
            cur["ordered"] += qo
            cur["short_by"] = max(0, cur["ordered"] - cur["received"])
            pcur = po_totals.setdefault(pid, {"po_id": pid, "line": "", "ordered": 0, "received": del_po.get(pid, 0), "short_by": 0})
            pcur["ordered"] += qo
            pcur["short_by"] = max(0, pcur["ordered"] - pcur["received"])

    return {
        "schedule": {it["submittal_id"]: it for it in sched_items},
        "shortages": {(it["po_id"], str(it["line"])): it for it in short_items},
        "shortages_by_po": {it["po_id"]: it for it in short_items},
        "po_line_totals": po_line_totals,
        "po_totals": po_totals,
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
            po_id = m_po.group(1).upper()
    if line is None:
        m_ln = re.search(r"\bline\s*#?\s*(\d+)\b|\bL(\d+)\b", text, re.I)
        if m_ln:
            line = m_ln.group(1) or m_ln.group(2)
    if po_id:
        po_id = str(po_id).upper()
        line_key = re.sub(r"^\s*line\s*#?\s*", "", str(line), flags=re.I).strip() if line is not None else None
        exp = base["shortages"].get((po_id, line_key)) if line_key is not None else base["shortages_by_po"].get(po_id)
        tot = (
            base.get("po_line_totals", {}).get((po_id, line_key))
            if line_key is not None
            else base.get("po_totals", {}).get(po_id)
        )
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
        elif tot is not None:
            m_sh = SHORT_TEXT_RE.search(text)
            if m_sh and int(m_sh.group(1)) > 0 and int(m_sh.group(1)) != int(tot["short_by"]):
                errs.append(f"{po_id}: text claims short_by {m_sh.group(1)}, but recomputed short_by is {tot['short_by']}")
            m_or = ORD_REC_RE.search(text)
            if m_or and (int(m_or.group(1)) != int(tot["ordered"]) or int(m_or.group(2)) != int(tot["received"])):
                errs.append(f"{po_id}: text ordered/received ({m_or.group(1)}/{m_or.group(2)}) != recomputed ({tot['ordered']}/{tot['received']})")
        elif category == "findings":
            m_sh = SHORT_TEXT_RE.search(text)
            if m_sh and int(m_sh.group(1)) > 0:
                errs.append(f"unknown PO {po_id!r} claimed short by {m_sh.group(1)}")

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
_EMPTY_APPROVAL_OK_RE = re.compile(
    r"\b(?:no\s+(?:unresponsive|non[- ]?responsive|unreplied|vendor|email|notice|action|overdue)\w*|0\s+(?:emails?|notices?|vendors?|drafts?)\b|none\b)",
    re.I,
)
_NEXT_DAYS_RE = re.compile(r"\bwithin\s+(?:the\s+)?next\s+(\d+)\s+(days?|weeks?)\b|\bnext\s+(\d+)\s+(days?|weeks?)\b", re.I)
_LAST_DAYS_RE = re.compile(r"\b(?:within|in)\s+(?:the\s+)?(?:last|past)\s+\d+\s+(?:days?|weeks?)\b", re.I)
_NO_DELIVERY_GOAL_RE = re.compile(r"\b(?:no\s+deliver(?:y|ies)|without\s+(?:a\s+)?deliver(?:y|ies)|undelivered|not\s+(?:yet\s+)?delivered)\b", re.I)
_PARTIAL_OPEN_GOAL_RE = re.compile(
    r"\b(?:partial(?:ly)?\s+deliver\w*|incomplete\s+deliver\w*|outstanding\s+deliver\w*|open\s+deliver\w*|partial\s+shipment\w*)\b",
    re.I,
)
_UNREPLIED_GOAL_RE = re.compile(r"\b(?:not\s+replied|haven't\s+replied|have\s+not\s+replied|unreplied|no\s+reply)\b", re.I)
_APPROVED_SUB_GOAL_RE = re.compile(r"\bapproved\s+submittals?\b|\bsubmittals?\s+marked\s+(?:as\s+)?['\"]?approved['\"]?\b", re.I)


def _extract_next_days(goal: str) -> int | None:
    m = _NEXT_DAYS_RE.search(goal or "")
    if not m:
        return None
    val = int(m.group(1) or m.group(3))
    unit = (m.group(2) or m.group(4) or "days").lower()
    return val * 7 if unit.startswith("week") else val


def _semantic_check_approval(goal: str, summary: str, report: dict, work_dir: str | None = None) -> tuple[list[dict], bool]:
    if not (_APPROVAL_REQ_RE.search(goal) or _APPROVAL_REQ_RE.search(summary)):
        return [], False
    errs = []
    pend = report.get("pending_approvals") or []
    sent_job = int(report.get("emails_sent_job") or 0)
    send_pending, send_done, send_rejected, send_failed, send_unfinished = [], [], [], [], []
    has_draft_act = False
    jid = report.get("job_id")
    dbp = os.path.join(work_dir, "amber_state.db") if work_dir else config.db_path()
    if jid is not None and os.path.exists(dbp):
        try:
            acts = state.list_actions(int(jid))
            for a in acts:
                tl = a.get("tool")
                st = a.get("status")
                if tl == "send_email":
                    if st == "pending_approval":
                        send_pending.append(a)
                    elif st == "done":
                        send_done.append(a)
                    elif st == "rejected":
                        send_rejected.append(a)
                    elif st == "failed":
                        send_failed.append(a)
                    else:
                        send_unfinished.append(a)
                elif tl == "draft_email":
                    has_draft_act = True
        except (sqlite3.Error, json.JSONDecodeError, TypeError, ValueError, OSError) as exc:
            logger.error("Verifier failed reading SQLite actions for job %s in approval check: %s", jid, exc)
            errs.append({
                "scope": "goal_semantics",
                "item": "pending_approvals",
                "reason": f"verifier failed reading SQLite actions for job {jid}: {type(exc).__name__}: {exc}",
            })
            return errs, True

    empty_ok = bool(_EMPTY_APPROVAL_OK_RE.search(summary))
    claims_drafted = bool(re.search(r"\b(drafted|prepared|queued)\b", summary, re.I)) and bool(_APPROVAL_REQ_RE.search(summary)) and not empty_ok
    # Active pending count vs explicit count claimed in summary
    m_cnt = re.search(r"\b(\d+)\s+(?:[a-z-]+\s+){0,3}emails?\s+(?:are\s+)?(?:pending|awaiting|queued\s+for)\s+(?:your|my|human)?\s*approval\b", summary, re.I)
    if m_cnt and int(m_cnt.group(1)) != len(pend) and int(m_cnt.group(1)) != sent_job:
        errs.append({
            "scope": "goal_semantics",
            "item": "pending_approvals",
            "reason": f"summary claims {m_cnt.group(1)} email(s) pending approval, but pending_approvals has {len(pend)}",
        })

    if not pend and sent_job == 0 and not send_pending and not send_done:
        if send_failed:
            errs.append({
                "scope": "goal_semantics",
                "item": "pending_approvals",
                "reason": f"{len(send_failed)} send_email action(s) failed; cannot claim emails are queued pending approval",
            })
        elif send_unfinished:
            errs.append({
                "scope": "goal_semantics",
                "item": "pending_approvals",
                "reason": "send_email action(s) remain unqueued (planned/approved) instead of pending_approval",
            })
        elif send_rejected and (claims_drafted or not re.search(r"\breject", summary, re.I)):
            errs.append({
                "scope": "goal_semantics",
                "item": "pending_approvals",
                "reason": f"{len(send_rejected)} send_email action(s) were rejected; pending_approvals is empty",
            })
        elif has_draft_act or claims_drafted or (not empty_ok and not send_rejected):
            errs.append({
                "scope": "goal_semantics",
                "item": "pending_approvals",
                "reason": "goal/summary requires emails pending human approval, but pending_approvals is empty (call send_email, not draft_email)",
            })
    return errs, True


def _semantic_check_action_truthfulness(goal: str, summary: str, report: dict, work_dir: str | None = None) -> tuple[list[dict], bool]:
    """Ensure rejected or failed SQLite actions are never reported as sent/successful."""
    jid = report.get("job_id")
    dbp = os.path.join(work_dir, "amber_state.db") if work_dir else config.db_path()
    if jid is None or not os.path.exists(dbp):
        return [], False
    try:
        acts = state.list_actions(int(jid))
    except (sqlite3.Error, json.JSONDecodeError, TypeError, ValueError, OSError) as exc:
        logger.error("Verifier failed reading SQLite actions for job %s in truthfulness check: %s", jid, exc)
        return [{
            "scope": "goal_semantics",
            "item": "actions",
            "reason": f"verifier failed reading SQLite actions for job {jid}: {type(exc).__name__}: {exc}",
        }], True
    if not acts:
        return [], False

    errs = []
    done_sends = [a for a in acts if a.get("tool") == "send_email" and a.get("status") == "done"]
    pend_sends = [a for a in acts if a.get("tool") == "send_email" and a.get("status") == "pending_approval"]
    bad_sends = [a for a in acts if a.get("tool") == "send_email" and a.get("status") in ("rejected", "failed")]
    bad_other = [a for a in acts if a.get("tool") != "send_email" and a.get("status") in ("rejected", "failed")]
    ran = bool(bad_sends or bad_other or done_sends or pend_sends)

    if "emails_sent_job" in report and report.get("emails_sent_job") is not None:
        if int(report["emails_sent_job"]) != len(done_sends):
            errs.append({
                "scope": "goal_semantics",
                "item": "emails_sent_job",
                "reason": f"reported emails_sent_job={report['emails_sent_job']} != actual SQLite done send_email count {len(done_sends)}",
            })

    if bad_sends or bad_other:
        if re.search(r"\b(?:all\s+(?:[a-z-]+\s+){0,2}(?:emails?|notices?|actions?)\s+(?:were\s+|have\s+been\s+)?(?:sent|completed|succeeded)|all\s+actions?\s+succeeded)\b", summary, re.I):
            errs.append({
                "scope": "goal_semantics",
                "item": "summary",
                "reason": f"summary claims all emails/actions succeeded despite {len(bad_sends) + len(bad_other)} rejected/failed action(s)",
            })
        m_sent_sum = re.search(r"\b(\d+)\s+(?:[a-z-]+\s+){0,2}emails?\s+(?:were\s+|have\s+been\s+|are\s+)?sent\b", summary, re.I)
        if m_sent_sum and int(m_sent_sum.group(1)) > len(done_sends):
            errs.append({
                "scope": "goal_semantics",
                "item": "summary",
                "reason": f"summary claims {m_sent_sum.group(1)} emails sent, but only {len(done_sends)} send_email action(s) are done",
            })
    if len(done_sends) == 0:
        for m_claim in re.finditer(
            r"\b(?:sent\s+(?:the\s+|an?\s+|all\s+)?emails?|emails?\s+(?:has\s+been|have\s+been|was|were)\s+sent)\b",
            summary,
            re.I,
        ):
            pre = summary[max(0, m_claim.start() - 25):m_claim.start()].lower()
            if not re.search(r"\b(?:no|not|never|0|zero|before|unless|until|without\s+having)\s*$", pre.strip()):
                errs.append({
                    "scope": "goal_semantics",
                    "item": "summary",
                    "reason": "summary claims email(s) were sent, but 0 send_email actions are done (still gated or rejected)",
                })
                break

        findings = [f for f in (report.get("findings") or []) if isinstance(f, dict)]
        for ba in bad_sends:
            args = ba.get("args") or {}
            sid = str(args.get("submittal_id") or "").upper()
            to = str(args.get("to") or "").lower()
            st_ba = ba.get("status")
            for f in findings:
                det = f"{f.get('item', '')} {f.get('detail', '')} {f.get('status', '')}"
                det_low = det.lower()
                matches_act = (sid and re.search(rf"\b{re.escape(sid)}\b", det, re.I)) or (to and to in det_low)
                if not matches_act:
                    continue
                fst = str(f.get("status") or "").strip().lower()
                claims_sent = (
                    fst in ("sent", "done", "completed", "success", "succeeded")
                    or bool(re.search(r"\b(?:email\s+sent|successfully\s+sent|sent\s+(?:email|notice|chase))\b", det_low))
                )
                discloses_bad = bool(re.search(r"\b(?:reject\w*|fail\w*|not\s+sent|declin\w*|blocked|manual|pending)\b", det_low))
                if claims_sent and not discloses_bad:
                    errs.append({
                        "scope": "goal_semantics",
                        "item": sid or to or f"action#{ba['id']}",
                        "reason": f"{ba['tool']} #{ba['id']} has status={st_ba!r}; finding cannot report it as sent/successful",
                    })
    return errs, ran


def _semantic_check_po_window(goal: str, summary: str, report: dict, work_dir: str) -> tuple[list[dict], bool]:
    n_days = _extract_next_days(goal)
    asks_po = bool(re.search(r"\b(?:purchase orders?|pos?)\b", goal, re.I))
    asks_no_del = bool(_NO_DELIVERY_GOAL_RE.search(goal))
    asks_partial = bool(_PARTIAL_OPEN_GOAL_RE.search(goal))
    if not asks_po or (n_days is None and not asks_no_del and not asks_partial):
        return [], False
    errs = []
    if n_days is not None and _LAST_DAYS_RE.search(summary):
        errs.append({
            "scope": "goal_semantics",
            "item": "summary",
            "reason": "goal requested items due within the 'next N days', but summary inverted window to 'last/past N days'",
        })
    if not _has_table(work_dir, "purchase_orders"):
        return errs, True

    as_of_iso = str(report.get("as_of_date") or "").strip()[:10]
    if not as_of_iso:
        as_of_iso = config.date_of(int(report.get("as_of_day", state.day()))).isoformat()
    as_of_dt = dt.date.fromisoformat(as_of_iso)
    win_end_iso = (as_of_dt + dt.timedelta(days=n_days)).isoformat() if n_days is not None else None

    del_by_po = {}
    if _has_table(work_dir, "deliveries"):
        for d in ingest.load_table("deliveries", work_dir):
            pid = str(d.get("po_id") or "").upper()
            qty_r = _as_int(d.get("qty_received")) or 0
            if pid:
                del_by_po[pid] = del_by_po.get(pid, 0) + qty_r

    ord_by_po = {}
    po_dates: dict[str, list[str]] = {}
    for r in ingest.load_table("purchase_orders", work_dir):
        pid = str(r.get("po_id") or "").upper()
        if not pid:
            continue
        ord_by_po[pid] = ord_by_po.get(pid, 0) + (_as_int(r.get("qty_ordered")) or 0)
        nd = str(r.get("needed_on_site") or "")[:10]
        if re.match(r"^\d{4}-\d{2}-\d{2}$", nd):
            po_dates.setdefault(pid, []).append(nd)

    in_window_pos = set()
    in_window_undelivered = set()
    in_window_partial = set()
    past_due_only = set()
    beyond_window_only = set()
    all_partial = set()
    all_full = set()
    all_undelivered = set()

    for pid, ord_q in ord_by_po.items():
        rec_q = del_by_po.get(pid, 0)
        if ord_q > 0 and rec_q == 0:
            all_undelivered.add(pid)
        elif 0 < rec_q < ord_q:
            all_partial.add(pid)
        elif ord_q > 0 and rec_q >= ord_q:
            all_full.add(pid)

        dates = po_dates.get(pid) or []
        if win_end_iso is not None and dates:
            if any(as_of_iso <= nd <= win_end_iso for nd in dates):
                in_window_pos.add(pid)
                if rec_q == 0:
                    in_window_undelivered.add(pid)
                elif rec_q < ord_q:
                    in_window_partial.add(pid)
            elif all(nd < as_of_iso for nd in dates):
                past_due_only.add(pid)
            elif all(nd > win_end_iso for nd in dates):
                beyond_window_only.add(pid)

    findings = [f for f in (report.get("findings") or []) if isinstance(f, dict)]
    shortages_l = [s for s in (report.get("shortages") or []) if isinstance(s, dict)]
    blob_all = summary + "\n" + "\n".join(
        f"{x.get('item', '')} {x.get('po_id', '')} {x.get('detail', '')} {x.get('status', '')}"
        for x in findings + shortages_l
    )
    clarifies_none = bool(re.search(
        r"\b(none|zero|0\s+(?:po|purchase order)|no\s+(?:po|purchase order)s?\s+(?:are|with|due|found|lack|match))\b",
        summary.lower(),
    ))

    # Reject past-due or beyond-window POs falsely cited as matching the future window
    if win_end_iso is not None:
        bad_window = []
        for f in findings:
            det = f"{f.get('item', '')} {f.get('detail', '')}"
            det_low = det.lower()
            if any(w in det_low for w in ("past due", "past-due", "prior", "outside", "beyond", "overdue")):
                continue
            for m in PO_ID_RE.finditer(det):
                pid = m.group(1).upper()
                if pid in past_due_only and not clarifies_none:
                    bad_window.append(f"{pid} (needed_on_site {min(po_dates[pid])} < {as_of_iso})")
                elif pid in beyond_window_only and not clarifies_none:
                    bad_window.append(f"{pid} (needed_on_site {min(po_dates[pid])} > {win_end_iso})")
        if bad_window:
            errs.append({
                "scope": "goal_semantics",
                "item": "findings",
                "reason": f"reported out-of-window PO(s) as matching 'next {n_days} days' ({as_of_iso}..{win_end_iso}): {', '.join(list(dict.fromkeys(bad_window)))}",
            })

    # Recompute missing findings for requested filter
    if asks_no_del and n_days is not None:
        missing_undel = [pid for pid in sorted(in_window_undelivered) if pid not in blob_all.upper()]
        if missing_undel:
            errs.append({
                "scope": "goal_semantics",
                "item": "findings",
                "reason": f"omitted in-window undelivered PO(s): {', '.join(missing_undel)}",
            })
        if not in_window_undelivered:
            m_pos = re.search(r"\b([1-9]\d*)\s+(?:purchase orders?|pos?)\b[^.\n]{0,120}\b(?:no\s+deliver(?:y|ies|ed)?|undelivered)\b", summary, re.I)
            if m_pos:
                errs.append({
                    "scope": "goal_semantics",
                    "item": "summary",
                    "reason": f"summary claims {m_pos.group(1)} in-window PO(s) with no delivery, but 0 POs in window lack logged deliveries",
                })
    elif asks_partial:
        target_part = in_window_partial if (n_days is not None and "partial" in goal.lower()) else (
            (in_window_partial | in_window_undelivered) if n_days is not None else all_partial
        )
        missing_part = [pid for pid in sorted(target_part) if pid not in blob_all.upper()]
        if missing_part:
            errs.append({
                "scope": "goal_semantics",
                "item": "findings",
                "reason": f"omitted partial/outstanding PO(s): {', '.join(missing_part)}",
            })
    elif n_days is not None:
        missing_win = [pid for pid in sorted(in_window_pos) if pid not in blob_all.upper()]
        if missing_win:
            errs.append({
                "scope": "goal_semantics",
                "item": "findings",
                "reason": f"omitted in-window PO(s) due in next {n_days} days: {', '.join(missing_win)}",
            })

    # Verify delivery-state classification (partial vs full vs undelivered) per cited PO
    for f in findings:
        det = f"{f.get('item', '')} {f.get('detail', '')} {f.get('status', '')}"
        det_low = det.lower()
        for m in PO_ID_RE.finditer(det):
            pid = m.group(1).upper()
            ord_q = ord_by_po.get(pid, 0)
            rec_q = del_by_po.get(pid, 0)
            claims_no_del = bool(re.search(r"\b(?:no\s+deliver(?:y|ies|ed)?|undelivered|not\s+(?:yet\s+)?delivered|0\s+received)\b", det_low))
            notes_del = bool(re.search(
                r"(?<!\bno\s)(?<!\bwithout\s)\b(?:deliver(?:y|ies)\s+(?:was\s+|were\s+|has\s+been\s+|have\s+been\s+)?logged|already\s+(?:has\s+)?(?:a\s+)?(?:full\s+)?deliver|received|full\s+delivery|d-\d+)\b",
                det_low,
            ))
            claims_full = bool(re.search(r"\b(?:fully\s+delivered|complete\s+delivery|all\s+\d*\s*units\s+received|100%\s+delivered|no\s+shortage|0\s+short)\b", det_low))
            claims_partial = bool(re.search(r"\b(?:partial(?:ly)?\s+delivered|partial\s+delivery|short\s+by\s+[1-9]\d*|missing\s+\d+\s+unit)\b", det_low)) and not re.search(r"\b(?:no\s+shortage|not\s+partial|not\s+short)\b", det_low)

            if pid in all_partial:
                if claims_full:
                    errs.append({
                        "scope": "goal_semantics",
                        "item": pid,
                        "reason": f"{pid} is partially delivered ({rec_q}/{ord_q}), cannot report full delivery / no shortage",
                    })
                elif claims_no_del and not re.search(r"\bpartial|\bremaining|\boutstanding", det_low):
                    errs.append({
                        "scope": "goal_semantics",
                        "item": pid,
                        "reason": f"{pid} has partial delivery ({rec_q}/{ord_q}); cannot report 'no delivery'",
                    })
            elif pid in all_full:
                if claims_no_del and not notes_del:
                    errs.append({
                        "scope": "goal_semantics",
                        "item": pid,
                        "reason": f"{pid} has {rec_q} unit(s) delivered in deliveries; cannot report 'no delivery'",
                    })
                if claims_partial:
                    errs.append({
                        "scope": "goal_semantics",
                        "item": pid,
                        "reason": f"{pid} is fully delivered ({rec_q}/{ord_q}), cannot report partial/short delivery",
                    })
            elif pid in all_undelivered:
                if claims_full or claims_partial:
                    errs.append({
                        "scope": "goal_semantics",
                        "item": pid,
                        "reason": f"{pid} has 0/{ord_q} received; cannot report full or partial delivery",
                    })

    return errs, True


def _semantic_check_unreplied(goal: str, summary: str, report: dict, work_dir: str) -> tuple[list[dict], bool]:
    if not _UNREPLIED_GOAL_RE.search(goal):
        return [], False
    if not _has_table(work_dir, "submittals"):
        return [], True
    errs = []
    as_of_day = int(report.get("as_of_day", state.day()))
    subs = ingest.load_table("submittals", work_dir)
    expected_by_sid = {r.get("submittal_id", ""): r.get("vendor_email", "") for r in subs}
    vendor_by_sid = {r.get("submittal_id", ""): r.get("vendor", "") for r in subs}
    replied_sids: set[str] = set()
    inbox_path = os.path.join(work_dir, "inbox.jsonl")
    if os.path.exists(inbox_path):
        with open(inbox_path, encoding="utf-8", errors="replace") as f:
            for ln in f:
                if not ln.strip():
                    continue
                em = json.loads(ln)
                if int(em.get("day", 0)) > as_of_day:
                    continue
                sid = str(em.get("submittal_id") or "").upper()
                if not sid:
                    continue
                if security.detect_prompt_injection(f"{em.get('subject', '')}\n{em.get('body', '')}"):
                    continue
                parsed = replies.parse_reply(
                    subject=em.get("subject", ""),
                    body=em.get("body", ""),
                    email_date=em.get("date"),
                    email_day=em.get("day", 0),
                    sender=em.get("from", ""),
                    expected_vendor_email=expected_by_sid.get(sid, ""),
                )
                if not parsed.get("ignored"):
                    replied_sids.add(sid)

    for f in (report.get("findings") or []):
        if not isinstance(f, dict):
            continue
        det = f"{f.get('item', '')} {f.get('detail', '')} {f.get('status', '')}"
        if not re.search(r"\b(?:not\s+replied|unreplied|non-responsive|no\s+reply)\b", det, re.I):
            continue
        for m in SUB_ID_RE.finditer(det):
            sid = m.group(1).upper()
            if sid in replied_sids:
                errs.append({
                    "scope": "goal_semantics",
                    "item": sid,
                    "reason": f"{sid} ({vendor_by_sid.get(sid, '')}) has a valid reply in inbox.jsonl; cannot mark unreplied",
                })
    for p in (report.get("pending_approvals") or []):
        args = p.get("args") or {}
        sid = str(args.get("submittal_id") or "").upper()
        if sid and sid in replied_sids and re.search(r"\b(?:final\s+notice|not\s+replied|no\s+reply|unreplied)\b",
                                                     f"{args.get('subject', '')} {p.get('reason', '')}", re.I):
            errs.append({
                "scope": "goal_semantics",
                "item": sid,
                "reason": f"queued unreplied/final notice for {sid}, which already replied in inbox.jsonl",
            })
    return errs, True


def _semantic_check_approved_submittals(goal: str, summary: str, report: dict, work_dir: str) -> tuple[list[dict], bool]:
    if not _APPROVED_SUB_GOAL_RE.search(goal) or not _has_table(work_dir, "submittals"):
        return [], False
    errs = []
    subs = ingest.load_table("submittals", work_dir)
    approved_sids = {r.get("submittal_id", "").upper() for r in subs if str(r.get("status") or "").strip().lower() in ("approved", "a")}
    non_approved = {r.get("submittal_id", "").upper(): r.get("status", "") for r in subs if r.get("submittal_id", "").upper() not in approved_sids}
    for f in (report.get("findings") or []):
        if not isinstance(f, dict):
            continue
        det = f"{f.get('item', '')} {f.get('detail', '')} {f.get('status', '')}"
        det_low = det.lower()
        if "approved" not in det_low or any(w in det_low for w in ("not approved", "unapproved", "pending", "missing", "rejected")):
            continue
        for m in SUB_ID_RE.finditer(det):
            sid = m.group(1).upper()
            if sid in non_approved:
                errs.append({
                    "scope": "goal_semantics",
                    "item": sid,
                    "reason": f"{sid} has status={non_approved[sid]!r}, not 'Approved'",
                })
    if approved_sids and re.search(
        r"\b(?:0|no)\s+approved\s+submittals?\s+(?:exist|found|present|in\s+the|were\s+found|marked)\b|\bno\s+submittals?\s+(?:are\s+)?marked\s+(?:as\s+)?['\"]?approved['\"]?\b",
        summary, re.I,
    ):
        errs.append({
            "scope": "goal_semantics",
            "item": "summary",
            "reason": f"summary claims 0 approved submittals exist, but workspace has {len(approved_sids)}: {', '.join(sorted(approved_sids))}",
        })
    return errs, True


def _check_goal_semantics(report: dict, work_dir: str) -> tuple[list[dict], bool]:
    """Independently recompute goal predicates (approvals, PO windows/deliveries, replies, status filters)."""
    goal = str(report.get("goal") or "")
    summary = str(report.get("summary") or "")
    if not goal and not summary:
        return [], False
    all_errs: list[dict] = []
    ran_any = False
    for errs, ran in (
        _semantic_check_action_truthfulness(goal, summary, report, work_dir),
        _semantic_check_approval(goal, summary, report, work_dir),
        _semantic_check_po_window(goal, summary, report, work_dir),
        _semantic_check_unreplied(goal, summary, report, work_dir),
        _semantic_check_approved_submittals(goal, summary, report, work_dir),
    ):
        all_errs.extend(errs)
        ran_any = ran_any or ran
    return all_errs, ran_any


def _norm_ws(text: str) -> str:
    return re.sub(r"\s+", " ", str(text or "")).strip()


def _fetch_source_text(cite: str, work_dir: str, _cache: dict | None = None) -> tuple[bool, str]:
    """Load plain text for a cited PDF page, inbox email, CSV/XLSX row, or document."""
    c = (cite or "").strip()
    if not c:
        return False, "empty source citation"

    m_pdf = PDF_RE.match(c)
    if m_pdf:
        fname = m_pdf.group(1)
        spec = m_pdf.group(2)
        pages = list(range(*([int(x) for x in re.findall(r"\d+", spec)][:1] + [int(x) for x in re.findall(r"\d+", spec)][1:2]))) if False else []
        if "-" in spec:
            parts = [int(x) for x in re.findall(r"\d+", spec)]
            pages = list(range(parts[0], parts[1] + 1)) if len(parts) == 2 and parts[1] >= parts[0] else []
        else:
            pages = [int(x) for x in re.findall(r"\d+", spec)]
        chunks = []
        pdf_cache = _cache.setdefault("pdf_pages", {}) if _cache is not None else None
        for pnum in pages:
            key = (fname, pnum)
            if pdf_cache is not None and key in pdf_cache:
                ok_p, txt_or_err = pdf_cache[key]
            else:
                ok_p, txt_or_err, _ = documents.get_pdf_page_text(fname, pnum, work_dir)
                if pdf_cache is not None:
                    pdf_cache[key] = (ok_p, txt_or_err)
            if not ok_p:
                return False, txt_or_err
            chunks.append(txt_or_err)
        return True, "\n".join(chunks)

    m_in = INBOX_RE.match(c)
    if m_in:
        eid = m_in.group(1)
        inbox_path = os.path.join(work_dir, "inbox.jsonl")
        if not os.path.exists(inbox_path):
            return False, "inbox.jsonl does not exist"
        with open(inbox_path, encoding="utf-8", errors="replace") as f:
            for ln in f:
                if not ln.strip():
                    continue
                em = json.loads(ln)
                if str(em.get("id")) == eid and int(em.get("day", 0)) <= state.day():
                    return True, f"{em.get('from', '')}\n{em.get('subject', '')}\n{em.get('body', '')}"
        return False, f"inbox email {eid} not found"

    m_row = ROW_RE.match(c) or ROWS_RE.match(c)
    if m_row:
        fname = m_row.group(1)
        nums = [int(x) for x in re.findall(r"\d+", c.split(":", 1)[1])]
        targets = list(range(nums[0], nums[1] + 1)) if "-" in c.split(":", 1)[1] and len(nums) == 2 else nums
        stem = os.path.splitext(fname)[0].lower()
        rows = None
        if ingest.has_table(stem, work_dir) and ingest.table_filename(stem, work_dir).lower() == fname.lower():
            rows = ingest.load_table(stem, work_dir)
        elif os.path.isfile(os.path.join(work_dir, fname)) and fname.lower().endswith(".csv"):
            with open(os.path.join(work_dir, fname), encoding="utf-8", errors="replace") as f:
                rows = [{"_row": i, **r} for i, r in enumerate(csv.DictReader(f), 2)]
        if rows is None:
            return False, f"table {fname} not found"
        picked = [r for r in rows if r.get("_row") in targets]
        if not picked:
            return False, f"row(s) {targets} not found in {fname}"
        return True, "\n".join(" ".join(str(v) for k, v in r.items() if k != "_row") for r in picked)

    path = documents.resolve_document_path(c, work_dir)
    if path and path.lower().endswith((".txt", ".md")):
        return True, open(path, encoding="utf-8", errors="replace").read()

    return False, f"source text unavailable for {c!r}"


def _is_pdf_or_email_extraction(item: dict, category: str) -> bool:
    """Return True when item asserts extracted fields from a PDF page or inbox email."""
    if category == "replies_logged" or "extracted" in item:
        return True
    srcs = [str(s) for s in (item.get("sources") or [])]
    cites_doc_or_mail = any(".pdf:page" in s.lower() or s.lower().startswith("inbox.jsonl:") for s in srcs)
    if not cites_doc_or_mail:
        return False
    blob = " ".join(str(item.get(k) or "") for k in ("item", "detail", "why", "eta"))
    return bool(
        QUOTED_KAIC_RE.search(blob)
        or NEMA_TEXT_RE.search(blob)
        or QUOTED_LEAD_RE.search(blob)
        or re.search(r"\b\d+(?:\.\d+)?\s*kAIC\b|\$\s*\d[\d,]*|quoted\b|short_circuit|witness|trip\s+unit|\d{4}-\d{2}-\d{2}", blob, re.I)
        or any(k in item for k in ("eta", "price_usd", "quoted_lead_days", "short_circuit_kaic"))
    )


def _verify_single_span(span: object, work_dir: str, _cache: dict | None = None) -> list[str]:
    if not isinstance(span, dict):
        return ["invalid evidence_span entry (expected dict with 'source' and 'text')"]
    src = str(span.get("source") or "").strip()
    txt = str(span.get("text") or "").strip()
    if not src:
        return ["evidence_span missing source"]
    if len(txt) < 3:
        return [f"missing or too-short evidence_span text for {src!r}"]
    ok_f, src_text = _fetch_source_text(src, work_dir, _cache)
    if not ok_f:
        return [f"evidence_span invalid source {src!r}: {src_text}"]
    if _norm_ws(txt) not in _norm_ws(src_text):
        return [f"evidence_span snippet does not appear verbatim in {src!r}: {txt!r}"]
    return []


def _check_evidence_spans(item: dict, category: str, work_dir: str, _cache: dict | None = None) -> list[str]:
    """Validate verbatim evidence_span / evidence_spans on PDF and email extractions."""
    errs: list[str] = []
    has_single = "evidence_span" in item
    has_multi = "evidence_spans" in item
    spans_to_check: list = []

    if has_single:
        sp = item.get("evidence_span")
        if not sp:
            errs.append("missing or empty evidence_span")
        else:
            spans_to_check.append(sp)
    if has_multi:
        sps = item.get("evidence_spans")
        if not isinstance(sps, list) or not sps:
            errs.append("missing or empty evidence_spans list")
        else:
            spans_to_check.extend(sps)

    for sp in spans_to_check:
        errs.extend(_verify_single_span(sp, work_dir, _cache))

    if not has_single and not has_multi and _is_pdf_or_email_extraction(item, category):
        errs.append("missing verbatim evidence_span for extracted PDF/email claim")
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
            item_errs.extend(_check_evidence_spans(it, cat, wd, _cache=cite_cache))

            if item_errs:
                cur_c = float(conf) if isinstance(conf, (int, float)) and not isinstance(conf, bool) else 0.4
                it["confidence"] = round(min(cur_c, 0.4), 2)
                reason_str = "; ".join(item_errs)
                failures.append({"scope": f"{cat}[{idx}]", "item": label, "reason": reason_str})
                add_human(f"Verifier flagged {label} ({cat}): {reason_str}")
            else:
                passed += 1

    # Verify evidence spans on extracted inbox reply logs when present
    for idx, rl in enumerate(report.get("replies_logged") or []):
        if not isinstance(rl, dict):
            continue
        checked += 1
        rl_errs: list[str] = []
        eid = rl.get("email_id")
        if eid:
            cite = f"inbox.jsonl:{eid}"
            ok_c, reason = verify_citation(cite, wd, _cache=cite_cache)
            if not ok_c:
                rl_errs.append(f"invalid source {cite!r} ({reason})")
            else:
                valid_sources.append(cite)
        rl_errs.extend(_check_evidence_spans(rl, "replies_logged", wd, _cache=cite_cache))
        if rl_errs:
            cur_rc = rl.get("confidence")
            rc_num = float(cur_rc) if isinstance(cur_rc, (int, float)) and not isinstance(cur_rc, bool) else 0.9
            rl["confidence"] = round(min(rc_num, 0.4), 2)
            r_msg = "; ".join(rl_errs)
            failures.append({"scope": f"replies_logged[{idx}]", "item": rl.get("submittal_id") or eid or f"replies_logged[{idx}]", "reason": r_msg})
            add_human(f"Verifier flagged reply extraction {eid or idx}: {r_msg}")
        else:
            passed += 1

    # Semantic contract checks (approval gate status, PO date-window & delivery recomputation, replies, status filters)
    sem_errs, ran_sem = _check_goal_semantics(report, wd)
    if sem_errs:
        for se in sem_errs:
            checked += 1
            failures.append(se)
            add_human(f"Verifier semantic check flagged {se['item']}: {se['reason']}")
    elif ran_sem:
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
