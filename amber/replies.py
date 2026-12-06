"""Vendor reply parser: extracts dates, relative dates, and partial quantities from messy text,
resolving relative dates against the email's own date and ignoring OOO / wrong-sender replies."""
import calendar
import datetime as dt
import re
from . import config

ISO_RE = re.compile(r"\b(\d{4}-\d{2}-\d{2})\b")
WEEK_OF_NUM_RE = re.compile(r"\bweek\s+of\s+(?:the\s+)?(\d{1,2})(?:st|nd|rd|th)?\b", re.I)
WEEK_OF_MON_RE = re.compile(r"\bweek\s+of\s+(?:the\s+)?([A-Za-z]{3,9})\s+(\d{1,2})(?:st|nd|rd|th)?\b", re.I)
REL_WEEKDAY_RE = re.compile(r"\b(next|this)\s+(monday|tuesday|wednesday|thursday|friday|saturday|sunday)\b", re.I)
AFTER_EVENT_RE = re.compile(
    r"\b(\d+|one|two|three|four|five|six|eight)\s+(days?|weeks?|wks?)\s+(?:after|from|following)\s+([a-z][a-z0-9 _-]{2,30})",
    re.I,
)
PARTIAL_QTY_RE = re.compile(r"\b(\d+)\s+(?:of|out\s+of)\s+(\d+)\b", re.I)
REST_LATER_RE = re.compile(r"\b(now|today|partial|rest\s+later|remaining|balance|backorder)\b", re.I)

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


def _resolve_day_of_month(anchor: dt.date, day_num: int, month_num: int | None = None) -> dt.date | None:
    if day_num < 1 or day_num > 31:
        return None
    year = anchor.year
    if month_num is not None:
        month = month_num
        if month < anchor.month:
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
            "evidence_spans": [sp],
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

    # 3. Extract partial quantity if present (e.g. "8 of 12 now, rest later")
    qty_info = None
    qty_span = None
    m_qty = PARTIAL_QTY_RE.search(txt)
    if m_qty:
        shipped, total = int(m_qty.group(1)), int(m_qty.group(2))
        if total > 0 and shipped <= total:
            has_rest_later = bool(REST_LATER_RE.search(txt))
            qty_info = {
                "shipped_now": shipped,
                "ordered_total": total,
                "remaining": total - shipped,
                "partial": shipped < total or has_rest_later,
                "confidence": 0.85 if not has_rest_later else 0.65,
            }
            qty_span = _make_span(source, _line_matching(txt, match=m_qty), "quantity")

    # 4. Extract explicit ISO date first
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

    # 5. Relative event offset ("2 weeks after approval")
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

    # 6. "week of <Month> <Day>" or "week of the 14th"
    m_wm = WEEK_OF_MON_RE.search(txt)
    m_wn = WEEK_OF_NUM_RE.search(txt)
    if m_wm or m_wn:
        if m_wm:
            mon_n = MONTHS.get(m_wm.group(1).lower())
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

    # 7. "next Friday" / "this Friday"
    m_wd = REL_WEEKDAY_RE.search(txt)
    if m_wd:
        qual, wd_name = m_wd.group(1).lower(), m_wd.group(2).lower()
        target_wd = WEEKDAYS[wd_name]
        delta = (target_wd - anchor.weekday()) % 7
        if delta == 0:
            delta = 7
        cand = anchor + dt.timedelta(days=delta)
        cand_iso = cand.isoformat()
        conf = 0.65
        msg = f"relative weekday '{m_wd.group(0)}' resolved to {cand_iso} from email_date {anchor}"
        if qty_info:
            msg += f"; partial {qty_info['shipped_now']} of {qty_info['ordered_total']}"
        sp = _make_span(source, _line_matching(txt, match=m_wd), "candidate_date")
        spans = [sp] + ([qty_span] if qty_span and qty_span["text"] != sp["text"] else [])
        return {
            "kind": "relative_weekday",
            "ignored": False,
            "ignore_reason": "",
            "anchor_date": anchor.isoformat(),
            "eta": "",
            "candidate_date": cand_iso,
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

    # 8. Partial quantity without any date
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

    # 9. Ambiguous non-date reply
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
