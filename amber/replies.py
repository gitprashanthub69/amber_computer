"""Vendor reply parser: extracts dates, date ranges, slash dates, relative phrases,
conditional approvals, and partial shipments anchored to the email's date, while ignoring OOO / wrong-sender replies."""
import calendar
import datetime as dt
import re
from . import config

ISO_RE = re.compile(r"\b(\d{4}-\d{2}-\d{2})\b")
SLASH_DATE_RE = re.compile(r"\b(\d{1,2})/(\d{1,2})(?:/(\d{2,4}))?\b")
_MON_PAT = r"(?:Jan(?:uary)?|Feb(?:ruary)?|Mar(?:ch)?|Apr(?:il)?|May|Jun(?:e)?|Jul(?:y)?|Aug(?:ust)?|Sep(?:t(?:ember)?)?|Oct(?:ober)?|Nov(?:ember)?|Dec(?:ember)?)\.?"
DATE_RANGE_MON_RE = re.compile(
    rf"\b({_MON_PAT})\s+(\d{{1,2}})(?:st|nd|rd|th)?\s*(?:-|–|to|through|thru)\s*(?:({_MON_PAT})\s+)?(\d{{1,2}})(?:st|nd|rd|th)?\b",
    re.I,
)
MONTH_DAY_RE = re.compile(rf"\b({_MON_PAT})\s+(\d{{1,2}})(?:st|nd|rd|th)?(?:,\s*(\d{{4}}))?\b", re.I)
WEEK_OF_NUM_RE = re.compile(r"\bweek\s+of\s+(?:the\s+)?(\d{1,2})(?:st|nd|rd|th)?\b", re.I)
WEEK_OF_MON_RE = re.compile(rf"\bweek\s+of\s+(?:the\s+)?({_MON_PAT})\s+(\d{{1,2}})(?:st|nd|rd|th)?\b", re.I)
EOM_RE = re.compile(rf"\b(?:end\s+of\s+(?:the\s+)?(month|{_MON_PAT})|EOM)\b", re.I)
COB_WEEKDAY_RE = re.compile(r"\b(?:COB|EOD|close\s+of\s+business|end\s+of\s+day)\s+(monday|tuesday|wednesday|thursday|friday|saturday|sunday)\b", re.I)
REL_WEEKDAY_RE = re.compile(r"\b(next|this)\s+(monday|tuesday|wednesday|thursday|friday|saturday|sunday)\b", re.I)
AFTER_EVENT_RE = re.compile(
    r"\b(\d+|one|two|three|four|five|six|eight)\s+(days?|weeks?|wks?)\s+(?:after|from|following)\s+([a-z][a-z0-9 _-]{2,30})",
    re.I,
)
CONDITIONAL_APPROVAL_RE = re.compile(
    r"\b(?:pending|subject\s+to|upon|awaiting)\s+(?:your\s+|client\s+|engineer\s+)?(?:approval|sign[- ]?off)\b(?:\s+(?:of|on)\s+([^\n.;]{2,60}))?",
    re.I,
)
PARTIAL_QTY_RE = re.compile(r"\b(\d+)\s+(?:of|out\s+of)\s+(\d+)\b", re.I)
REST_LATER_RE = re.compile(r"\b(now|today|partial|rest\s+later|remaining|balance|backorder)\b", re.I)
PARTIAL_BAL_RE = re.compile(r",\s*(\d+)\s+(?:on|by)\s+([^\n.;]{3,35})", re.I)

OOO_RE = re.compile(
    r"\b(?:out\s+of\s+office|automatic\s+reply|auto[- ]?reply|ooo|on\s+(?:annual\s+)?leave|away\s+from\s+(?:my\s+)?office|limited\s+email\s+access)\b",
    re.I,
)
WRONG_SENDER_RE = re.compile(
    r"\b(?:wrong\s+(?:email|recipient|person|department|address|desk)|misdirected|not\s+our\s+department|please\s+resend\s+(?:this|to))\b",
    re.I,
)

WEEKDAYS = {
    "monday": 0, "tuesday": 1, "wednesday": 2, "thursday": 3,
    "friday": 4, "saturday": 5, "sunday": 6,
}
NUM_WORDS = {"one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "eight": 8}
MONTHS = {
    "jan": 1, "january": 1, "feb": 2, "february": 2, "mar": 3, "march": 3,
    "apr": 4, "april": 4, "may": 5, "jun": 6, "june": 6, "jul": 7, "july": 7,
    "aug": 8, "august": 8, "sep": 9, "sept": 9, "september": 9,
    "oct": 10, "october": 10, "nov": 11, "november": 11, "dec": 12, "december": 12,
}


def _anchor_date(email_date: str | None = None, email_day: int = 0) -> dt.date:
    if email_date:
        try:
            return dt.date.fromisoformat(str(email_date).strip()[:10])
        except ValueError:
            pass
    return config.date_of(int(email_day or 0))


def _resolve_day_of_month(anchor: dt.date, day_num: int, month_num: int | None = None, year_num: int | None = None) -> dt.date | None:
    if day_num < 1 or day_num > 31:
        return None
    year = year_num if year_num is not None else anchor.year
    if month_num is not None:
        month = month_num
        if year_num is None and month < anchor.month:
            year += 1
    else:
        month = anchor.month
        if day_num < anchor.day:
            month += 1
            if month > 12:
                month = 1
                year += 1
    max_d = calendar.monthrange(year, month)[1]
    return dt.date(year, month, min(day_num, max_d))


def _line_matching(text: str, rx: re.Pattern | None = None, match: re.Match | None = None) -> str:
    txt = str(text or "")
    if match is None and rx is not None:
        match = rx.search(txt)
    if match is not None:
        start = txt.rfind("\n", 0, match.start()) + 1
        end = txt.find("\n", match.end())
        ln = txt[start:] if end == -1 else txt[start:end]
        ln = ln.strip()
        if ln:
            return ln
        return match.group(0).strip()
    for ln in txt.splitlines():
        if ln.strip():
            return ln.strip()
    return ""


def _make_span(source: str, text: str, field: str = "reply") -> dict:
    return {"field": field, "source": str(source or ""), "text": str(text or "").strip()}


def _resolve_slash_dates(txt: str, anchor: dt.date) -> dict | None:
    matches = list(SLASH_DATE_RE.finditer(txt))
    if not matches:
        return None
    saw_mdy = False
    saw_dmy = False
    for m in matches:
        a, b = int(m.group(1)), int(m.group(2))
        if 1 <= a <= 12 and b > 12:
            saw_mdy = True
        elif a > 12 and 1 <= b <= 12:
            saw_dmy = True

    m0 = matches[0]
    a, b = int(m0.group(1)), int(m0.group(2))
    raw_y = m0.group(3)
    if raw_y:
        yr = int(raw_y) + (2000 if len(raw_y) == 2 else 0)
    else:
        yr = anchor.year

    def _safe_date(y: int, m: int, d: int) -> dt.date | None:
        try:
            return dt.date(y, m, d)
        except ValueError:
            return None

    d_mdy = _safe_date(yr, a, b) if 1 <= a <= 12 else None
    d_dmy = _safe_date(yr, b, a) if 1 <= b <= 12 else None

    if d_mdy and not d_dmy:
        return {"raw": m0.group(0), "date": d_mdy.isoformat(), "format": "MM/DD", "ambiguous": False, "confidence": 0.9, "match": m0}
    if d_dmy and not d_mdy:
        return {"raw": m0.group(0), "date": d_dmy.isoformat(), "format": "DD/MM", "ambiguous": False, "confidence": 0.9, "match": m0}
    if not d_mdy and not d_dmy:
        return None

    # Same month & day (e.g. 12/12/2026)
    if d_mdy == d_dmy:
        return {"raw": m0.group(0), "date": d_mdy.isoformat(), "format": "equal", "ambiguous": False, "confidence": 0.9, "match": m0}

    # Explicit peer convention in same message (not conflicting)
    if saw_mdy and not saw_dmy:
        return {"raw": m0.group(0), "date": d_mdy.isoformat(), "format": "MM/DD (context)", "ambiguous": False, "confidence": 0.8, "match": m0}
    if saw_dmy and not saw_mdy:
        return {"raw": m0.group(0), "date": d_dmy.isoformat(), "format": "DD/MM (context)", "ambiguous": False, "confidence": 0.8, "match": m0}

    # Temporal disambiguation against email anchor date:
    # if one interpretation is >= anchor (plausible future ETA) and the other is strictly past (< anchor), prefer future one.
    mdy_future = d_mdy >= anchor
    dmy_future = d_dmy >= anchor
    if mdy_future and not dmy_future:
        return {"raw": m0.group(0), "date": d_mdy.isoformat(), "format": "MM/DD (email_date)", "ambiguous": False, "confidence": 0.78, "match": m0}
    if dmy_future and not mdy_future:
        return {"raw": m0.group(0), "date": d_dmy.isoformat(), "format": "DD/MM (email_date)", "ambiguous": False, "confidence": 0.78, "match": m0}

    # Genuinely ambiguous (e.g. 04/05/2026 anchored on 2026-04-01 or both in past): escalate to human
    return {
        "raw": m0.group(0),
        "date": d_mdy.isoformat(),
        "candidates": [d_dmy.isoformat(), d_mdy.isoformat()],
        "format": "ambiguous",
        "ambiguous": True,
        "confidence": 0.45,
        "match": m0,
    }


def _resolve_inline_date_snippet(snippet: str, anchor: dt.date) -> str:
    m_iso = ISO_RE.search(snippet)
    if m_iso:
        return m_iso.group(1)
    m_md = MONTH_DAY_RE.search(snippet)
    if m_md:
        mon_n = MONTHS.get(m_md.group(1).rstrip(".").lower())
        day_n = int(m_md.group(2))
        yr_n = int(m_md.group(3)) if m_md.group(3) else None
        cand = _resolve_day_of_month(anchor, day_n, mon_n, yr_n)
        if cand:
            return cand.isoformat()
    sl = _resolve_slash_dates(snippet, anchor)
    if sl and not sl["ambiguous"]:
        return sl["date"]
    return ""


def parse_reply(
    subject: str = "",
    body: str = "",
    email_date: str | None = None,
    email_day: int = 0,
    sender: str = "",
    expected_vendor_email: str = "",
    source: str = "",
    auto_reply: bool = False,
) -> dict:
    """Parse messy vendor replies into structured ETA, quantity, ambiguity, ignore signals, and evidence spans."""
    anchor = _anchor_date(email_date, email_day)
    subj = str(subject or "")
    txt = str(body or "")
    combined = f"{subj}\n{txt}"

    # 1. Ignore out-of-office / auto-replies completely (do not trust embedded return dates)
    m_ooo = OOO_RE.search(combined)
    if auto_reply or m_ooo:
        sp = _make_span(source, _line_matching(combined, match=m_ooo) if m_ooo else _line_matching(combined), "ignore_reason")
        return {
            "kind": "out_of_office",
            "ignored": True,
            "ignore_reason": "out_of_office",
            "anchor_date": anchor.isoformat(),
            "eta": "",
            "candidate_date": None,
            "date_confidence": 0.0,
            "quantity": None,
            "relative_offset": None,
            "ambiguous": False,
            "needs_human": False,
            "confidence": 0.95,
            "human_reason": "out-of-office auto-reply ignored",
            "evidence_span": sp,
            "evidence_spans": [sp] if sp["text"] else [],
        }

    # 2. Ignore wrong-sender / misdirected replies and alert human
    wrong_domain = False
    if sender and expected_vendor_email and "@" in sender and "@" in expected_vendor_email:
        s_dom = sender.split("@")[-1].lower().strip()
        e_dom = expected_vendor_email.split("@")[-1].lower().strip()
        if s_dom != e_dom and "unrelated" in s_dom:
            wrong_domain = True
    m_ws = WRONG_SENDER_RE.search(combined)
    if m_ws or wrong_domain:
        sp_txt = _line_matching(combined, match=m_ws) if m_ws else str(sender or "").strip()
        sp = _make_span(source, sp_txt, "wrong_sender")
        return {
            "kind": "wrong_sender",
            "ignored": True,
            "ignore_reason": "wrong_sender",
            "anchor_date": anchor.isoformat(),
            "eta": "",
            "candidate_date": None,
            "date_confidence": 0.0,
            "quantity": None,
            "relative_offset": None,
            "ambiguous": True,
            "needs_human": True,
            "confidence": 0.9,
            "human_reason": f"wrong-sender reply from {sender or 'unknown sender'}; confirm vendor contact email",
            "evidence_span": sp,
            "evidence_spans": [sp],
        }

    # 3. Extract partial quantity if present (e.g. "8 of 12 now, rest later" or "8 of 12 now, 4 on Dec 15")
    qty_info = None
    qty_span = None
    m_qty = PARTIAL_QTY_RE.search(txt)
    if m_qty:
        shipped, total = int(m_qty.group(1)), int(m_qty.group(2))
        if total > 0 and shipped <= total:
            has_rest_later = bool(REST_LATER_RE.search(txt))
            bal_date = ""
            bal_qty = total - shipped
            m_bal = PARTIAL_BAL_RE.search(txt[m_qty.end():])
            if m_bal:
                bal_q_cand = int(m_bal.group(1))
                d_iso = _resolve_inline_date_snippet(m_bal.group(2), anchor)
                if d_iso:
                    bal_date = d_iso
                    bal_qty = bal_q_cand
            qty_info = {
                "shipped_now": shipped,
                "ordered_total": total,
                "remaining": bal_qty,
                "balance_date": bal_date or None,
                "partial": shipped < total or has_rest_later or bool(bal_date),
                "confidence": 0.85 if not (has_rest_later or bal_date) else 0.65,
            }
            qty_span = _make_span(source, _line_matching(txt, match=m_qty), "quantity")

    # 4. Relative event offset ("2 weeks after approval") checked BEFORE general conditional approvals
    m_after = AFTER_EVENT_RE.search(txt)
    if m_after:
        raw_n, unit, event = m_after.group(1).lower(), m_after.group(2).lower(), m_after.group(3).strip().rstrip(".,;")
        num = NUM_WORDS.get(raw_n) if raw_n in NUM_WORDS else int(raw_n)
        days = num * (7 if unit.startswith("w") else 1)
        sp = _make_span(source, _line_matching(txt, match=m_after), "relative_offset")
        spans = [sp] + ([qty_span] if qty_span and qty_span["text"] != sp["text"] else [])
        return {
            "kind": "relative_event",
            "ignored": False,
            "ignore_reason": "",
            "anchor_date": anchor.isoformat(),
            "eta": "",
            "candidate_date": None,
            "date_confidence": 0.45,
            "quantity": qty_info,
            "relative_offset": {"days": days, "trigger": event, "phrase": m_after.group(0)},
            "ambiguous": True,
            "needs_human": True,
            "confidence": 0.45,
            "human_reason": f"conditional schedule '{m_after.group(0)}' ({days}d post-{event}); approval/trigger date needed",
            "evidence_span": sp,
            "evidence_spans": spans,
        }

    # 5. Conditional approval gate ("pending your approval of drawing Rev 2")
    m_cond = CONDITIONAL_APPROVAL_RE.search(txt)
    if m_cond:
        cond_obj = (m_cond.group(1) or "").strip() or m_cond.group(0).strip()
        cand_iso = _resolve_inline_date_snippet(txt, anchor) or None
        sp = _make_span(source, _line_matching(txt, match=m_cond), "condition")
        spans = [sp] + ([qty_span] if qty_span and qty_span["text"] != sp["text"] else [])
        return {
            "kind": "conditional_approval",
            "ignored": False,
            "ignore_reason": "",
            "anchor_date": anchor.isoformat(),
            "eta": "",
            "candidate_date": cand_iso,
            "date_confidence": 0.5 if cand_iso else 0.0,
            "condition": cond_obj,
            "quantity": qty_info,
            "relative_offset": None,
            "ambiguous": True,
            "needs_human": True,
            "confidence": 0.5,
            "human_reason": f"conditional commitment ('{m_cond.group(0).strip()}'); human sign-off required",
            "evidence_span": sp,
            "evidence_spans": spans,
        }

    # 6. Extract explicit ISO date
    m_iso = ISO_RE.search(txt)
    if m_iso:
        iso = m_iso.group(1)
        is_part = bool(qty_info and qty_info["partial"])
        eta_sp = _make_span(source, _line_matching(txt, match=m_iso), "eta")
        spans = [eta_sp] + ([qty_span] if qty_span and qty_span["text"] != eta_sp["text"] else [])
        return {
            "kind": "partial_with_date" if is_part else "firm_date",
            "ignored": False,
            "ignore_reason": "",
            "anchor_date": anchor.isoformat(),
            "eta": iso,
            "candidate_date": iso,
            "date_confidence": 0.95,
            "quantity": qty_info,
            "relative_offset": None,
            "ambiguous": is_part,
            "needs_human": is_part,
            "confidence": 0.65 if is_part else 0.95,
            "human_reason": (
                f"partial shipment {qty_info['shipped_now']} of {qty_info['ordered_total']} ({iso}); confirm balance"
                if is_part else ""
            ),
            "evidence_span": eta_sp,
            "evidence_spans": spans,
        }

    # 7. Date ranges ("Dec 9-12", "Dec 9 to Dec 12"): take later date conservatively, lower confidence
    m_rng = DATE_RANGE_MON_RE.search(txt)
    if m_rng:
        mon1 = MONTHS.get(m_rng.group(1).rstrip(".").lower())
        d1 = int(m_rng.group(2))
        mon2 = MONTHS.get(m_rng.group(3).rstrip(".").lower()) if m_rng.group(3) else mon1
        d2 = int(m_rng.group(4))
        c1 = _resolve_day_of_month(anchor, d1, mon1)
        c2 = _resolve_day_of_month(anchor, d2, mon2)
        if c1 and c2:
            later = max(c1, c2)
            sp = _make_span(source, _line_matching(txt, match=m_rng), "candidate_date")
            spans = [sp] + ([qty_span] if qty_span and qty_span["text"] != sp["text"] else [])
            return {
                "kind": "date_range",
                "ignored": False,
                "ignore_reason": "",
                "anchor_date": anchor.isoformat(),
                "eta": "",
                "candidate_date": later.isoformat(),
                "date_range": {"start": min(c1, c2).isoformat(), "end": later.isoformat()},
                "date_confidence": 0.6,
                "quantity": qty_info,
                "relative_offset": None,
                "ambiguous": True,
                "needs_human": True,
                "confidence": 0.6,
                "human_reason": f"date range '{m_rng.group(0)}' uses conservative upper bound {later.isoformat()}; confirm exact day",
                "evidence_span": sp,
                "evidence_spans": spans,
            }

    # 8. "week of <Month> <Day>" or "week of the 14th"
    m_wm = WEEK_OF_MON_RE.search(txt)
    m_wn = WEEK_OF_NUM_RE.search(txt)
    if m_wm or m_wn:
        if m_wm:
            mon_n = MONTHS.get(m_wm.group(1).rstrip(".").lower())
            day_n = int(m_wm.group(2))
            phrase = m_wm.group(0)
            m_w = m_wm
        else:
            mon_n = None
            day_n = int(m_wn.group(1))
            phrase = m_wn.group(0)
            m_w = m_wn
        cand = _resolve_day_of_month(anchor, day_n, mon_n)
        cand_iso = cand.isoformat() if cand else ""
        sp = _make_span(source, _line_matching(txt, match=m_w), "candidate_date")
        spans = [sp] + ([qty_span] if qty_span and qty_span["text"] != sp["text"] else [])
        return {
            "kind": "relative_week",
            "ignored": False,
            "ignore_reason": "",
            "anchor_date": anchor.isoformat(),
            "eta": "",
            "candidate_date": cand_iso,
            "date_confidence": 0.6,
            "quantity": qty_info,
            "relative_offset": None,
            "ambiguous": True,
            "needs_human": True,
            "confidence": 0.6,
            "human_reason": f"window '{phrase}' resolves near {cand_iso} (relative to {anchor}); confirm exact date",
            "evidence_span": sp,
            "evidence_spans": spans,
        }

    # 9. Month-Day explicit dates ("Dec 15", or partial "8 of 12 now, 4 on Dec 15")
    m_md = MONTH_DAY_RE.search(txt)
    if m_md:
        mon_n = MONTHS.get(m_md.group(1).rstrip(".").lower())
        day_n = int(m_md.group(2))
        yr_n = int(m_md.group(3)) if m_md.group(3) else None
        cand = _resolve_day_of_month(anchor, day_n, mon_n, yr_n)
        if cand:
            cand_iso = cand.isoformat()
            is_part = bool(qty_info and qty_info["partial"])
            sp = _make_span(source, _line_matching(txt, match=m_md), "candidate_date")
            spans = [sp] + ([qty_span] if qty_span and qty_span["text"] != sp["text"] else [])
            return {
                "kind": "partial_with_date" if is_part else "month_day_date",
                "ignored": False,
                "ignore_reason": "",
                "anchor_date": anchor.isoformat(),
                "eta": "" if is_part else cand_iso,
                "candidate_date": cand_iso,
                "date_confidence": 0.85,
                "quantity": qty_info,
                "relative_offset": None,
                "ambiguous": is_part,
                "needs_human": is_part,
                "confidence": 0.65 if is_part else 0.85,
                "human_reason": (
                    f"partial shipment {qty_info['shipped_now']} of {qty_info['ordered_total']}, balance expected {cand_iso}; confirm"
                    if is_part else ""
                ),
                "evidence_span": sp,
                "evidence_spans": spans,
            }

    # 10. Slash dates (DD/MM[/YYYY] vs MM/DD[/YYYY]) with email_date/context disambiguation
    sl = _resolve_slash_dates(txt, anchor)
    if sl:
        sp = _make_span(source, _line_matching(txt, match=sl["match"]), "candidate_date")
        spans = [sp] + ([qty_span] if qty_span and qty_span["text"] != sp["text"] else [])
        is_part = bool(qty_info and qty_info["partial"])
        is_amb = sl["ambiguous"] or is_part
        conf = min(sl["confidence"], 0.65 if is_part else 1.0)
        return {
            "kind": "ambiguous_slash_date" if sl["ambiguous"] else ("partial_with_date" if is_part else "slash_date"),
            "ignored": False,
            "ignore_reason": "",
            "anchor_date": anchor.isoformat(),
            "eta": "" if is_amb else sl["date"],
            "candidate_date": sl["date"],
            "date_candidates": sl.get("candidates"),
            "slash_format": sl["format"],
            "date_confidence": sl["confidence"],
            "quantity": qty_info,
            "relative_offset": None,
            "ambiguous": is_amb,
            "needs_human": is_amb,
            "confidence": conf,
            "human_reason": (
                f"ambiguous slash date '{sl['raw']}' ({' vs '.join(sl.get('candidates') or [])}); confirm DD/MM vs MM/DD"
                if sl["ambiguous"] else (f"partial shipment with date {sl['date']}; confirm balance" if is_part else "")
            ),
            "evidence_span": sp,
            "evidence_spans": spans,
        }

    # 11. "end of month" / "EOM" / "end of <Month>"
    m_eom = EOM_RE.search(txt)
    if m_eom:
        tok = (m_eom.group(1) or "").rstrip(".").lower()
        yr, mo = anchor.year, anchor.month
        if tok and tok in MONTHS:
            mo = MONTHS[tok]
            if mo < anchor.month:
                yr += 1
        last_d = calendar.monthrange(yr, mo)[1]
        cand_iso = dt.date(yr, mo, last_d).isoformat()
        sp = _make_span(source, _line_matching(txt, match=m_eom), "candidate_date")
        spans = [sp] + ([qty_span] if qty_span and qty_span["text"] != sp["text"] else [])
        return {
            "kind": "end_of_month",
            "ignored": False,
            "ignore_reason": "",
            "anchor_date": anchor.isoformat(),
            "eta": "",
            "candidate_date": cand_iso,
            "date_confidence": 0.55,
            "quantity": qty_info,
            "relative_offset": None,
            "ambiguous": True,
            "needs_human": True,
            "confidence": 0.55,
            "human_reason": f"phrase '{m_eom.group(0)}' resolves to month-end {cand_iso} (anchor {anchor}); confirm exact dispatch date",
            "evidence_span": sp,
            "evidence_spans": spans,
        }

    # 12. "COB Friday" / "EOD Friday" or "next Friday" / "this Friday"
    m_cob = COB_WEEKDAY_RE.search(txt)
    m_wd = REL_WEEKDAY_RE.search(txt)
    if m_cob or m_wd:
        if m_cob:
            wd_name = m_cob.group(1).lower()
            target_wd = WEEKDAYS[wd_name]
            delta = (target_wd - anchor.weekday()) % 7
            cand = anchor + dt.timedelta(days=delta)
            phrase = m_cob.group(0)
            m_use = m_cob
            is_cob = True
        else:
            wd_name = m_wd.group(2).lower()
            target_wd = WEEKDAYS[wd_name]
            delta = (target_wd - anchor.weekday()) % 7
            if delta == 0:
                delta = 7
            cand = anchor + dt.timedelta(days=delta)
            phrase = m_wd.group(0)
            m_use = m_wd
            is_cob = False
        cand_iso = cand.isoformat()
        conf = 0.65
        msg = f"relative weekday '{phrase}' resolved to {cand_iso} from email_date {anchor}"
        if qty_info:
            msg += f"; partial {qty_info['shipped_now']} of {qty_info['ordered_total']}"
        sp = _make_span(source, _line_matching(txt, match=m_use), "candidate_date")
        spans = [sp] + ([qty_span] if qty_span and qty_span["text"] != sp["text"] else [])
        return {
            "kind": "relative_weekday",
            "ignored": False,
            "ignore_reason": "",
            "anchor_date": anchor.isoformat(),
            "eta": "",
            "candidate_date": cand_iso,
            "cob": is_cob,
            "date_confidence": conf,
            "quantity": qty_info,
            "relative_offset": None,
            "ambiguous": True,
            "needs_human": True,
            "confidence": conf,
            "human_reason": msg,
            "evidence_span": sp,
            "evidence_spans": spans,
        }

    # 13. Partial quantity without any date
    if qty_info:
        sp = qty_span or _make_span(source, _line_matching(txt), "quantity")
        return {
            "kind": "partial_quantity",
            "ignored": False,
            "ignore_reason": "",
            "anchor_date": anchor.isoformat(),
            "eta": "",
            "candidate_date": None,
            "date_confidence": 0.0,
            "quantity": qty_info,
            "relative_offset": None,
            "ambiguous": True,
            "needs_human": True,
            "confidence": qty_info["confidence"],
            "human_reason": f"partial reply ({qty_info['shipped_now']} of {qty_info['ordered_total']}) without firm delivery date for balance",
            "evidence_span": sp,
            "evidence_spans": [sp],
        }

    # 14. Ambiguous non-date reply
    sp = _make_span(source, _line_matching(txt) or _line_matching(subj), "ambiguous")
    return {
        "kind": "ambiguous",
        "ignored": False,
        "ignore_reason": "",
        "anchor_date": anchor.isoformat(),
        "eta": "",
        "candidate_date": None,
        "date_confidence": 0.0,
        "quantity": None,
        "relative_offset": None,
        "ambiguous": True,
        "needs_human": True,
        "confidence": 0.4,
        "human_reason": "vendor replied without a firm date or schedule commitment",
        "evidence_span": sp,
        "evidence_spans": [sp] if sp["text"] else [],
    }
