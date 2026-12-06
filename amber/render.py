"""Human-readable, ASCII-safe brief renderer for CLI, demo, MCP, Markdown, and self-contained HTML.
Uses `rich` when installed, with a pure-Python <100-col ASCII fallback and UTF-8 stdio guard."""
import csv
import html
import json
import os
import re
import sys
import textwrap
from . import approvals, config, diff, documents, scope as scope_mod, state
from .dataset import _slug

try:
    from rich.console import Console as _RichConsole
except ImportError:
    _RichConsole = None

MAX_LINE = 100
MAX_RENDER_RISKS = 15
MAX_RENDER_DECISIONS = 15


def ensure_utf8_stdio() -> None:
    """Safely reconfigure Windows stdio streams to UTF-8 with replacement so cp1252 never crashes."""
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            try:
                stream.reconfigure(encoding="utf-8", errors="replace")
            except Exception:
                pass


def ascii_clean(text) -> str:
    """Normalize arbitrary text to printable 7-bit ASCII without emoji or control characters."""
    s = str(text or "")
    for src, dst in (
        ("\u2192", "->"),
        ("\u2190", "<-"),
        ("\u2014", "--"),
        ("\u2013", "-"),
        ("\u2018", "'"),
        ("\u2019", "'"),
        ("\u201c", '"'),
        ("\u201d", '"'),
        ("\u2026", "..."),
        ("\u2265", ">="),
        ("\u2264", "<="),
        ("\u00a0", " "),
        ("\r", " "),
        ("\n", " "),
    ):
        s = s.replace(src, dst)
    s = s.encode("ascii", "replace").decode("ascii")
    return " ".join(s.split())


def _trunc(text, width: int) -> str:
    s = ascii_clean(text)
    if len(s) <= width:
        return s
    if width <= 3:
        return s[:width]
    limit = width - 3
    cut = s[:limit]
    if len(s) > limit and s[limit] != " ":
        sp = cut.rfind(" ")
        if sp > 0 and sp >= max(4, limit // 3):
            cut = cut[:sp]
    cut = cut.rstrip(" ,;:-/")
    return (cut or s[:limit]) + "..."


def _shorten_why(why: str, item: str = "", owner: str = "") -> str:
    """Compact common verbose DO TODAY Why phrasing while keeping key metrics intact."""
    s = ascii_clean(why)
    s = s.replace("delays_activity (", "delays activity (")
    s = s.replace("consumes_float (", "consumes float (")
    s = re.sub(r"^Round\s+(\d+)\s+chase:\s+submittal\s+[A-Z0-9-]+\s+is\s+", r"R\1 chase: ", s, flags=re.I)
    s = re.sub(r"\s*\(no vendor reply yet\)", " (no reply)", s, flags=re.I)
    s = re.sub(r"^Spec\s+non_compliant:\s*", "Spec fail: ", s, flags=re.I)
    s = re.sub(r"^Spec\s+incomplete:\s*", "Incomplete: ", s, flags=re.I)
    if owner and len(owner) > 4:
        s = re.sub(rf"(?<!\w){re.escape(ascii_clean(owner))}(?!\w)\s*(?:\([^)]*\))?\s*", "", s)
    s = re.sub(r"^(?:quote|submittal|po)\s+[A-Z0-9-]+\s+for\s+[A-Z0-9_-]+\s+is\s+non-compliant:\s*", "", s, flags=re.I)
    s = re.sub(r"\bis non-compliant for package\s+[A-Z0-9_-]+\s+due to\s+", "", s, flags=re.I)
    s = re.sub(r"\bShort-circuit withstand rating:\s*", "", s, flags=re.I)
    s = re.sub(r"\bEnclosure rating:\s*", "", s, flags=re.I)
    s = re.sub(r"\bquoted\s+'([^']+)'\s+vs required\s+'([^']+)'", r"\1 vs \2", s, flags=re.I)
    s = re.sub(r"quoted\s+(\d+d)\s+lead time conflicts with submittal baseline\s+(\d+d)\s*\((\d+d gap)\)", r"\1 vs \2 lead (\3)", s, flags=re.I)
    s = re.sub(r";\s*insufficient history[^;]*", "", s, flags=re.I)
    s = re.sub(r"\s*\(([^)]+)\)\s*$", r": \1", s) if s.startswith("short by ") else s
    s = s.replace("lead time or schedule activity missing; not estimating (confidence 0.4); not estimated", "missing lead time/sched")
    s = s.replace("chase email rejected by approver, handle manually", "chase rejected")
    s = " ".join(s.split())
    # Strip duplicated leading prefix/word (e.g. "Incomplete: incomplete: ..." or "Incomplete: incomplete ...") before _trunc.
    s = re.sub(r"^([A-Za-z]+(?:\s+[A-Za-z]+)?):\s*\1:\s*", r"\1: ", s, flags=re.I)
    s = re.sub(r"^([A-Za-z]+):\s*\1\b\s*", r"\1 ", s, flags=re.I)
    s = re.sub(r"^([A-Za-z]+)\s+\1\b", r"\1", s, flags=re.I)
    return s.strip()


def _wrap_lines(text: str, prefix: str = "", subsequent: str = "  ", width: int = MAX_LINE) -> list[str]:
    s = ascii_clean(text)
    if not s:
        return [prefix.rstrip()] if prefix.strip() else []
    avail = max(20, width - len(prefix))
    lines = textwrap.wrap(s, width=avail, break_long_words=True, break_on_hyphens=False)
    if not lines:
        return []
    out = [f"{prefix}{lines[0]}"]
    sub_w = max(20, width - len(subsequent))
    rest = " ".join(lines[1:])
    if rest:
        for chunk in textwrap.wrap(rest, width=sub_w, break_long_words=True, break_on_hyphens=False):
            out.append(f"{subsequent}{chunk}")
    return out


def _wrap_comma_items(text: str, prefix: str, subsequent: str = "  ", width: int = MAX_LINE) -> list[str]:
    s = ascii_clean(text)
    if not s:
        return []
    if len(prefix) + len(s) <= width:
        return [f"{prefix}{s}"]
    parts = s.split(", ")
    if len(parts) == 1 or len(prefix) + len(parts[0]) >= width or any(len(subsequent) + len(p) >= width for p in parts[1:]):
        return _wrap_lines(s, prefix=prefix, subsequent=subsequent, width=width)
    lines: list[str] = []
    cur = prefix
    for idx_p, part in enumerate(parts):
        sep = "" if cur in (prefix, subsequent) else ", "
        trail = 1 if idx_p < len(parts) - 1 else 0
        if len(cur) + len(sep) + len(part) + trail <= width:
            cur = f"{cur}{sep}{part}"
        else:
            lines.append(f"{cur},")
            cur = f"{subsequent}{part}"
    if cur.strip():
        lines.append(cur)
    return lines


def _sent_stats(work_dir: str | None = None) -> tuple[int, int]:
    wd = work_dir or config.work()
    path = os.path.join(wd, "sent.jsonl")
    if not os.path.exists(path):
        return 0, 0
    rows = []
    with open(path, encoding="utf-8", errors="replace") as f:
        for line in f:
            if line.strip():
                rows.append(json.loads(line))
    dupes = len(rows) - len({(r.get("to", ""), r.get("subject", "")) for r in rows})
    return len(rows), dupes


def _verifier_badge(rep: dict) -> str:
    ver = rep.get("verification") or {}
    checked = int(ver.get("checked", 0) or 0)
    passed = int(ver.get("passed", 0) or 0)
    failed = ver.get("failed") or []
    if failed:
        return f"FLAGGED {len(failed)} ({passed}/{checked})"
    if checked:
        return f"VERIFIED {passed}/{checked}"
    return "UNVERIFIED"


def _plural(n: int, singular: str, plural: str | None = None) -> str:
    return f"{n} {singular}" if n == 1 else f"{n} {plural or singular + 's'}"


def _spec_non_compliance_findings(rep: dict) -> list[dict]:
    """Return findings that flag spec non-compliance, deviations, or incomplete submittals."""
    out = []
    for f in rep.get("findings") or []:
        if not isinstance(f, dict):
            continue
        st = str(f.get("status") or "").strip().lower()
        det = str(f.get("detail") or "").lower()
        is_bad = (
            st in ("non_compliant", "non-compliant", "fail", "failed", "deviation", "incomplete")
            or ("spec" in det and any(w in det for w in ("non_compliant", "non-compliant", "deviation", "fails mandatory", "incomplete")))
            or ("deviation" in det and st != "compliant")
        )
        if is_bad:
            out.append(f)
    return out


def _verdict_scope_prefix(scope: dict | None) -> str:
    """Return clean scope label for verdict without trailing ID lists."""
    if not scope_mod.is_scoped(scope):
        return ""
    vendors = scope.get("vendors") or []
    if vendors:
        return ", ".join(vendors)
    pkgs = scope.get("package_ids") or []
    if pkgs:
        return ", ".join(pkgs)
    ids = []
    for k in ("submittal_ids", "po_ids", "quote_ids"):
        ids.extend(scope.get(k) or [])
    if len(ids) <= 2:
        return ", ".join(ids)
    return f"{len(ids)} scoped items"


def _plain_verdict(rep: dict) -> str:
    late = rep.get("late_submittals")
    risks = [r for r in (rep.get("schedule_risks") or []) if r.get("level") in ("consumes_float", "delays_activity")]
    spec_bad = _spec_non_compliance_findings(rep)
    shorts = rep.get("shortages") or []
    confs = rep.get("conflicts") or []
    pend = len(rep.get("pending_approvals") or [])
    parts = []
    if isinstance(late, int):
        parts.append(f"{late} submittals late")
        parts.append(f"{len(risks)} threaten the schedule")
    elif risks or spec_bad or shorts or confs:
        if risks:
            parts.append(_plural(len(risks), "schedule risk"))
        if spec_bad:
            spec_ids = []
            for f in spec_bad:
                blob = " ".join(str(f.get(k) or "") for k in ("quote_id", "item", "detail"))
                m = re.search(r"\b(Q-\d+|SUB-\d+|PO-\d+)\b", blob, re.I)
                if m and m.group(1).upper() not in spec_ids:
                    spec_ids.append(m.group(1).upper())
            lbl = _plural(len(spec_bad), "spec non-compliance", "spec non-compliance")
            if len(spec_ids) == 1:
                lbl += f" ({spec_ids[0]})"
            parts.append(lbl)
        if confs:
            parts.append(_plural(len(confs), "conflict"))
        if shorts:
            parts.append(_plural(len(shorts), "PO shortage"))
    else:
        summary = ascii_clean(rep.get("summary") or "Completed run.")
        first = summary.split(". ")[0].rstrip(".")
        parts.append(first)
    if pend:
        parts.append(f"{pend} email(s) waiting for your approval")
    elif not parts:
        parts.append("No pending approvals")

    verdict_body = ", ".join(parts) + "."
    s_prefix = _verdict_scope_prefix(rep.get("scope"))
    if s_prefix and not verdict_body.lower().startswith(s_prefix.lower() + ":"):
        return f"{s_prefix}: {verdict_body}"
    return verdict_body


def _build_vendor_lookup(work_dir: str | None = None) -> dict:
    """Resolve vendor display names from submittals, purchase_orders, and quotes in workspace."""
    wd = work_dir or config.work()
    by_sub, by_po, by_quote, by_email, by_slug = {}, {}, {}, {}, {}

    def _rows(stem: str) -> list[dict]:
        p = os.path.join(wd, f"{stem}.csv")
        if not os.path.exists(p):
            return []
        try:
            with open(p, newline="", encoding="utf-8", errors="replace") as f:
                return list(csv.DictReader(f))
        except Exception:
            return []

    def _reg(v: str):
        vs = (v or "").strip()
        if vs:
            by_slug[_slug(vs)] = vs

    for r in _rows("submittals"):
        v = (r.get("vendor") or "").strip()
        _reg(v)
        if r.get("submittal_id") and v:
            by_sub[r["submittal_id"].strip().upper()] = v
    for r in _rows("purchase_orders"):
        v = (r.get("vendor") or "").strip()
        _reg(v)
        if r.get("po_id") and v:
            by_po[r["po_id"].strip().upper()] = v
    for r in _rows("quotes"):
        v = (r.get("vendor") or "").strip()
        _reg(v)
        if r.get("quote_id") and v:
            by_quote[r["quote_id"].strip().upper()] = v
        if r.get("vendor_email") and v:
            by_email[r["vendor_email"].strip().lower()] = v
    return {"sub": by_sub, "po": by_po, "quote": by_quote, "email": by_email, "slug": by_slug}


def _vendor_display_name(to: str = "", sub_id: str = "", po_id: str = "", quote_id: str = "",
                         lookup: dict | None = None, default: str = "PM / team") -> str:
    lk = lookup or {}
    if sub_id and sub_id.upper() in (lk.get("sub") or {}):
        return lk["sub"][sub_id.upper()]
    if quote_id and quote_id.upper() in (lk.get("quote") or {}):
        return lk["quote"][quote_id.upper()]
    if po_id and po_id.upper() in (lk.get("po") or {}):
        return lk["po"][po_id.upper()]
    if not to:
        return default
    t_low = to.strip().lower()
    if t_low in (lk.get("email") or {}):
        return lk["email"][t_low]
    if "@" in t_low:
        dom = t_low.split("@")[-1].split(".")[0]
        if dom in (lk.get("slug") or {}):
            return lk["slug"][dom]
        return dom.replace("-", " ").title()
    return to.strip()


def _owner_from_email(to: str, work_dir: str | None = None) -> str:
    return _vendor_display_name(to=to, lookup=_build_vendor_lookup(work_dir))


def _float_left_days(r: dict):
    if r.get("float_left_days") is not None:
        return int(r["float_left_days"])
    slack = r.get("slack_days")
    flt = r.get("activity_baseline_float_days")
    if isinstance(slack, (int, float)) and isinstance(flt, (int, float)):
        s_int, f_int = int(slack), int(flt)
        return f_int if s_int >= 0 else (f_int + s_int)
    return None


def _build_do_today(rep: dict, limit: int = 5, work_dir: str | None = None) -> list[dict]:
    v_lookup = _build_vendor_lookup(work_dir)
    risk_by_sid = {r.get("submittal_id"): r for r in (rep.get("schedule_risks") or []) if r.get("submittal_id")}
    listed_ids = set()

    def _track_ids(*texts):
        for t in texts:
            if not t:
                continue
            for rx in (scope_mod.SUB_RE, scope_mod.QUOTE_RE, scope_mod.PO_RE, scope_mod.DELIV_RE):
                listed_ids.update(m.upper() for m in rx.findall(str(t)))

    def _sev_rank(level: str, slack) -> tuple[int, int]:
        lv = str(level or "").lower()
        tier = 0 if lv == "delays_activity" else (1 if lv == "consumes_float" else 2)
        sl = int(slack) if isinstance(slack, (int, float)) else 999
        return (tier, sl)

    candidates = []
    seen = set()
    pend = rep.get("pending_approvals") or []
    for p in pend:
        aid = p.get("action_id")
        args = p.get("args") or {}
        sid = args.get("submittal_id") or ""
        to = args.get("to") or ""
        item = sid or args.get("subject") or p.get("tool") or f"#{aid}"
        why = p.get("reason") or f"Approve {p.get('tool')}"
        sr = risk_by_sid.get(sid) or {}
        conf = sr.get("confidence") if sr.get("confidence") is not None else rep.get("confidence", "-")
        srcs = list(sr.get("sources") or [])
        subj = ascii_clean(args.get("subject") or p.get("tool") or "")
        body_snip = ascii_clean((args.get("body") or "").strip())
        draft_txt = f"{subj}: {body_snip}" if subj and body_snip else (subj or body_snip)
        candidates.append((
            _sev_rank(sr.get("level", ""), sr.get("slack_days")),
            {
                "item": item,
                "why": why,
                "owner": _vendor_display_name(to=to, sub_id=sid, lookup=v_lookup),
                "action_id": f"#{aid}",
                "confidence": conf,
                "lateness_status": None,
                "draft": draft_txt,
                "sources": ", ".join(srcs[:2]) or "-",
                "_pend_raw": p,
            },
        ))
        seen.add(item)
        _track_ids(item, sid, why)

    risks = sorted(
        [r for r in (rep.get("schedule_risks") or []) if r.get("level") in ("delays_activity", "consumes_float")],
        key=lambda r: _sev_rank(r.get("level", ""), r.get("slack_days")),
    )
    for r in risks:
        item = r.get("submittal_id") or r.get("package") or "RISK"
        if item in seen:
            continue
        owner_name = r.get("vendor") or _vendor_display_name(
            sub_id=str(r.get("submittal_id") or ""), lookup=v_lookup, default="PM / sched",
        )
        candidates.append((
            _sev_rank(r.get("level", ""), r.get("slack_days")),
            {
                "item": f"{item} {r.get('package', '')}".strip(),
                "why": f"{r.get('level')} ({r.get('slack_days')}d vs needed)",
                "owner": owner_name,
                "action_id": "review",
                "confidence": r.get("confidence", "-"),
                "draft": "",
                "sources": ", ".join((r.get("sources") or [])[:2]) or "-",
            },
        ))
        seen.add(item)
        _track_ids(item, r.get("submittal_id"))

    spec_qids = set()
    for f in _spec_non_compliance_findings(rep):
        raw_item = str(f.get("item") or f.get("quote_id") or "SPEC")
        det_raw = str(f.get("detail") or "")
        m_q = re.search(r"\b(Q-\d+)\b", " ".join((str(f.get("quote_id") or ""), raw_item, det_raw)), re.I)
        qid = m_q.group(1).upper() if m_q else ""
        key = ("spec", qid or raw_item)
        if key in seen:
            continue
        if qid:
            spec_qids.add(qid)
        m_sub = scope_mod.SUB_RE.search(" ".join((raw_item, det_raw)))
        vendor = (
            f.get("vendor")
            or _vendor_display_name(
                quote_id=qid,
                sub_id=m_sub.group(1).upper() if m_sub else "",
                lookup=v_lookup,
                default="",
            )
            or (re.sub(r"^(?:Q|SUB|PO)-\d+\s*", "", raw_item, flags=re.I).strip() or "Vendor")
        )
        st = str(f.get("status") or "non_compliant")
        det = det_raw or "spec non-compliance"
        st_words = st.replace("_", " ").lower()
        why = (
            det
            if (
                "spec" in det.lower()
                or "kAIC" in det
                or "NEMA" in det
                or "deviation" in det.lower()
                or det.lower().startswith((st.lower(), st_words))
            )
            else f"{st}: {det}"
        )
        candidates.append((
            (1, 420),
            {
                "item": qid or raw_item,
                "why": f"Spec {st}: {why}",
                "owner": vendor,
                "action_id": "spec",
                "confidence": f.get("confidence", "-"),
                "draft": "",
                "sources": ", ".join((f.get("sources") or [])[:2]) or "-",
            },
        ))
        seen.add(key)
        _track_ids(qid, raw_item, det_raw)

    for c in rep.get("conflicts") or []:
        qid = str(c.get("quote_id") or "")
        ctype = str(c.get("type") or "conflict")
        key = ("conflict", qid or ctype, ctype)
        if key in seen:
            continue
        item = f"{qid or ctype}"
        # Keep non-spec conflicts ahead of already-listed spec disagreements on the same quote.
        tie = 700 if (qid and qid.upper() in spec_qids and ctype == "commercial_vs_spec_disagreement") else 470
        candidates.append((
            (1, tie),
            {
                "item": item,
                "why": c.get("detail") or c.get("type") or "specialist conflict",
                "owner": c.get("vendor") or _vendor_display_name(quote_id=qid, lookup=v_lookup, default="PM award"),
                "action_id": "decide",
                "confidence": c.get("confidence", "-"),
                "draft": "",
                "sources": ", ".join((c.get("sources") or [])[:2]) or "-",
            },
        ))
        seen.add(key)
        _track_ids(qid, c.get("submittal_id"), c.get("po_id"), c.get("detail"))

    for s in rep.get("shortages") or []:
        item = f"{s.get('po_id', '')} L{s.get('line', '')}".strip()
        if item in seen:
            continue
        candidates.append((
            (1, 520),
            {
                "item": item,
                "why": f"short by {s.get('short_by')} ({s.get('item', '')})",
                "owner": s.get("vendor") or _vendor_display_name(po_id=str(s.get("po_id") or ""), lookup=v_lookup, default="Buyer"),
                "action_id": "chase",
                "confidence": s.get("confidence", "-"),
                "draft": "",
                "sources": ", ".join((s.get("sources") or [])[:2]) or "-",
            },
        ))
        seen.add(item)
        _track_ids(item, s.get("po_id"))

    unlisted_human = []
    for h in scope_mod.dedupe_needs_human(rep.get("needs_human") or []):
        hs = str(h or "").strip()
        if not hs:
            continue
        h_ids = set()
        for rx in (scope_mod.SUB_RE, scope_mod.QUOTE_RE, scope_mod.PO_RE, scope_mod.DELIV_RE):
            h_ids.update(m.upper() for m in rx.findall(hs))
        if h_ids and h_ids.issubset(listed_ids):
            continue
        unlisted_human.append(hs)

    if unlisted_human:
        human_why = unlisted_human[0] if len(unlisted_human) == 1 else f"{len(unlisted_human)} items: " + "; ".join(unlisted_human)
        candidates.append((
            (3, 999),
            {
                "item": "HUMAN",
                "why": human_why,
                "owner": "PM",
                "action_id": "manual",
                "confidence": "<0.7",
                "draft": "",
                "sources": "-",
            },
        ))

    candidates.sort(key=lambda pair: pair[0])
    out = []
    for idx, (_, row) in enumerate(candidates[:limit], 1):
        p_raw = row.pop("_pend_raw", None)
        if p_raw is not None:
            try:
                ctx = approvals.approval_context({
                    "id": p_raw.get("action_id"),
                    "job_id": rep.get("job_id", 0),
                    "tool": p_raw.get("tool", ""),
                    "args": p_raw.get("args") or {},
                    "reason": row["why"],
                })
                if ctx.get("confidence") is not None:
                    row["confidence"] = ctx["confidence"]
                if ctx.get("sources"):
                    row["sources"] = ", ".join((ctx.get("sources") or [])[:2]) or row["sources"]
                row["lateness_status"] = ctx.get("lateness_status")
            except Exception:
                pass
        row["rank"] = idx
        out.append(row)
    return out


def _severity_label(level: str) -> str:
    lv = str(level or "unknown").lower()
    if lv == "delays_activity":
        return "RED delays"
    if lv == "consumes_float":
        return "AMBER float"
    if lv == "ok":
        return "GREEN ok"
    return ascii_clean(lv)[:13]


def _build_decisions(rep: dict) -> list[dict]:
    items = []
    job_id = rep.get("job_id")
    cmd_base = f"python -m amber.cli approvals --job {job_id}" if job_id else "python -m amber.cli approvals"
    for p in rep.get("pending_approvals") or []:
        aid = p.get("action_id")
        args = p.get("args") or {}
        what = f"{p.get('tool')} -> {args.get('to') or args.get('subject') or 'vendor'}"
        why = p.get("reason") or args.get("subject") or "human sign-off required"
        items.append({"action_id": f"#{aid}", "what": what, "why": why, "cmd": cmd_base})
    for h in scope_mod.dedupe_needs_human(rep.get("needs_human") or []):
        items.append({"action_id": "manual", "what": "Human escalation", "why": str(h), "cmd": "Review and handle manually"})
    return items


def _build_security_trust(rep: dict) -> list[str]:
    out = []
    alerts = rep.get("security_alerts") or []
    if alerts:
        for al in alerts:
            matches = ", ".join(al.get("matches") or [])
            if al.get("email_id"):
                target = f"{al['email_id']} ({al.get('submittal_id', '')})"
            else:
                target = al.get("source") or al.get("document") or al.get("table") or "document"
            out.append(f"BLOCKED injection in {target}: {matches}")
    else:
        out.append("Injections blocked: 0")

    ver = rep.get("verification") or {}
    failed = ver.get("failed") or []
    if failed:
        for f in failed:
            out.append(f"VERIFIER FLAG [{f.get('item') or f.get('scope')}]: {f.get('reason')}")
    else:
        out.append(f"Verifier: {_verifier_badge(rep)}")

    for c in rep.get("conflicts") or []:
        out.append(f"CONFLICT [{c.get('type')}]: {c.get('detail')}")

    low = []
    seen_low = set()
    for cat in ("findings", "schedule_risks", "shortages", "conflicts"):
        for r in rep.get(cat) or []:
            if isinstance(r, dict) and isinstance(r.get("confidence"), (int, float)) and r["confidence"] < 0.7:
                lbl = ascii_clean(r.get("submittal_id") or r.get("quote_id") or r.get("po_id") or r.get("item") or r.get("package") or "item")
                tag = f"{lbl} ({r['confidence']})"
                if tag not in seen_low:
                    seen_low.add(tag)
                    low.append(tag)
    if low:
        out.append("Low-confidence (<0.7) items escalated: " + ", ".join(low[:6]))
    return out


def build_brief_data(rep: dict, title: str = "", work_dir: str | None = None,
                     emails_sent: int | None = None, duplicates: int | None = None,
                     elapsed_seconds: float | None = None) -> dict:
    """Assemble structured sections for rendering as terminal ASCII, Markdown, or HTML."""
    u = rep.get("llm_usage") or {}
    planner_str = str(rep.get("planner") or "offline")
    if u.get("model"):
        planner_str = f"{planner_str}/{u['model']}"
    s_cnt, d_cnt = _sent_stats(work_dir)
    if emails_sent is None:
        emails_sent = s_cnt
    if duplicates is None:
        duplicates = d_cnt
    emails_sent_job = rep.get("emails_sent_job")
    if emails_sent_job is None:
        emails_sent_job = 0
    chain = state.verify_action_chain(job_id=rep.get("job_id"), work_dir=work_dir or config.work())
    sec = elapsed_seconds if elapsed_seconds is not None else u.get("wall_seconds", 0.0)
    risks = sorted(
        list(rep.get("schedule_risks") or []),
        key=lambda r: (0 if r.get("level") == "delays_activity" else (1 if r.get("level") == "consumes_float" else 2), r.get("slack_days", 999)),
    )
    return {
        "job_id": rep.get("job_id", 0),
        "title": ascii_clean(title or rep.get("goal") or f"Job {rep.get('job_id', '')}"),
        "day": rep.get("as_of_day", 0),
        "date": rep.get("as_of_date", ""),
        "events_applied": bool(rep["events_applied"]) if "events_applied" in rep else bool(rep.get("as_of_day", 0) > 0),
        "planner": ascii_clean(planner_str),
        "confidence": rep.get("confidence"),
        "verifier": _verifier_badge(rep),
        "verdict": _plain_verdict(rep),
        "do_today": _build_do_today(rep, limit=5, work_dir=work_dir),
        "risks": risks,
        "scope": rep.get("scope"),
        "other_project_risks_out_of_scope": rep.get("other_project_risks_out_of_scope"),
        "decisions": _build_decisions(rep),
        "what_changed_lines": [ascii_clean(l) for l in diff.format_what_changed(rep.get("changes_since_last_run")).splitlines()[1:]]
        if rep.get("changes_since_last_run") else ["No prior run comparison available."],
        "what_changed_raw": rep.get("changes_since_last_run"),
        "trust": _build_security_trust(rep),
        "emails_sent": emails_sent,
        "emails_sent_job": int(emails_sent_job),
        "workspace_emails_sent": int(emails_sent),
        "duplicates": duplicates,
        "action_counts": rep.get("action_counts") or {},
        "audit_chain": chain,
        "audit_chain_text": chain.get("status_label", "Audit chain: intact"),
        "llm_usage": u,
        "elapsed_seconds": round(float(sec or 0.0), 2),
    }


def _colorize(text: str, level: str, use_color: bool) -> str:
    if not use_color:
        return text
    lv = str(level or "").lower()
    code = "31" if lv == "delays_activity" else ("33" if lv == "consumes_float" else ("32" if lv == "ok" else ""))
    return f"\033[{code}m{text}\033[0m" if code else text


def render_brief(rep: dict, title: str = "", work_dir: str | None = None,
                 emails_sent: int | None = None, duplicates: int | None = None,
                 elapsed_seconds: float | None = None, use_color: bool = False) -> str:
    """Render an 8-section ASCII brief using up to 100 columns per line."""
    d = build_brief_data(rep, title=title, work_dir=work_dir, emails_sent=emails_sent,
                         duplicates=duplicates, elapsed_seconds=elapsed_seconds)
    out = []
    bar = "=" * MAX_LINE
    sep = "-" * MAX_LINE
    out.append(bar)
    out.append(_trunc(f"AMBER BRIEF | Job #{d['job_id']}: {d['title']}", MAX_LINE))
    out.append(_trunc(
        f"Day {d['day']} ({d['date']}) | Planner: {d['planner']} | Conf: {d['confidence']} | {d['verifier']}",
        MAX_LINE,
    ))
    if not d["events_applied"]:
        out.append("Events: no events applied yet (day 0 baseline; pass --day N or advance)")
    out.append(sep)
    out.extend(_wrap_lines(d["verdict"], prefix="VERDICT: ", subsequent="         "))

    # 3. DO TODAY
    out.append("")
    out.append("DO TODAY (max 5):")
    out.append(f"{'#':<2} {'Item':<23} {'Why':<33} {'Owner':<22} {'ActID':<6} {'Risk conf':<9}")
    out.append(sep)
    if d["do_today"]:
        for r in d["do_today"]:
            short_why = _shorten_why(r["why"], item=r["item"], owner=r["owner"])
            line = (
                f"{str(r['rank']):<2} "
                f"{_trunc(r['item'], 23):<23} "
                f"{_trunc(short_why, 33):<33} "
                f"{_trunc(r['owner'], 22):<22} "
                f"{_trunc(r['action_id'], 6):<6} "
                f"{str(r['confidence']):<9}"
            )
            out.append(line[:MAX_LINE])
            if r.get("draft"):
                out.append(_trunc(f"      draft: {r['draft']}", MAX_LINE))
            if r.get("lateness_status"):
                fact = f"Late: {r['lateness_status']}"
                if r.get("sources") and r["sources"] != "-":
                    out.append(_trunc(f"      {fact} | src: {r['sources']}", MAX_LINE))
                else:
                    out.append(_trunc(f"      {fact}", MAX_LINE))
            elif r.get("sources") and r["sources"] != "-":
                out.append(_trunc(f"      src: {r['sources']}", MAX_LINE))
    else:
        out.append("(none)")

    # 4. RISKS
    out.append("")
    out.append("RISKS:")
    out.append(f"{'Severity':<11} {'Item':<30} {'Days vs needed':<14} {'Float left':<10} {'Source':<21} {'Risk conf':<9}")
    out.append(sep)
    if d["risks"]:
        for r in d["risks"][:MAX_RENDER_RISKS]:
            sev = _severity_label(r.get("level", ""))
            item = f"{r.get('submittal_id', '')} {r.get('package', '')}".strip()
            dvn = f"{r.get('slack_days')}d" if r.get("slack_days") is not None else "n/a"
            fl_val = _float_left_days(r)
            fl_str = f"{fl_val}d" if fl_val is not None else "n/a"
            src = ", ".join((r.get("sources") or [])[:1]) or "-"
            line = (
                f"{_trunc(sev, 11):<11} "
                f"{_trunc(item, 30):<30} "
                f"{_trunc(dvn, 14):<14} "
                f"{_trunc(fl_str, 10):<10} "
                f"{_trunc(src, 21):<21} "
                f"{str(r.get('confidence', '-')):<9}"
            )
            out.append(_colorize(line[:MAX_LINE], r.get("level", ""), use_color))
        if len(d["risks"]) > MAX_RENDER_RISKS:
            n_red = sum(1 for r in d["risks"] if r.get("level") == "delays_activity")
            n_amb = sum(1 for r in d["risks"] if r.get("level") == "consumes_float")
            out.append(_trunc(
                f"... showing top {MAX_RENDER_RISKS} of {len(d['risks'])} risks ({n_red} RED delays, {n_amb} AMBER float)",
                MAX_LINE,
            ))
    else:
        out.append("(no schedule risk items)")
    oos = d.get("other_project_risks_out_of_scope") or {}
    if oos.get("count", 0) > 0:
        out.extend(_wrap_comma_items(str(oos.get("summary") or oos["count"]), prefix="Other project risks (out of scope): "))

    # 5. NEEDS YOUR DECISION
    out.append("")
    out.append("NEEDS YOUR DECISION:")
    if d["decisions"]:
        for idx, dec in enumerate(d["decisions"][:MAX_RENDER_DECISIONS], 1):
            head = f"{idx}. [{dec['action_id']}] {dec['what']} -- {dec['why']}"
            out.extend(_wrap_lines(head, prefix="", subsequent="   "))
            out.append(_trunc(f"   Approve: {dec['cmd']}", MAX_LINE))
        if len(d["decisions"]) > MAX_RENDER_DECISIONS:
            n_pend = sum(1 for dec in d["decisions"] if str(dec.get("action_id", "")).startswith("#"))
            n_hum = len(d["decisions"]) - n_pend
            out.append(_trunc(
                f"... showing top {MAX_RENDER_DECISIONS} of {len(d['decisions'])} decisions ({n_pend} pending approvals, {n_hum} manual)",
                MAX_LINE,
            ))
    else:
        out.append("(none)")

    # 6. WHAT CHANGED
    out.append("")
    out.append("WHAT CHANGED:")
    for ln in d["what_changed_lines"]:
        out.extend(_wrap_lines(ln.lstrip("- ").strip(), prefix="- ", subsequent="  "))

    # 7. SECURITY / TRUST
    out.append("")
    out.append("SECURITY / TRUST:")
    for ln in d["trust"]:
        out.extend(_wrap_lines(ln, prefix="- ", subsequent="  "))

    # 8. FOOTER
    out.append("")
    out.append(sep)
    ac = d["action_counts"]
    act_str = f"done={ac.get('done', 0)} pending={ac.get('pending_approval', 0)} rejected={ac.get('rejected', 0)}"
    out.append(_trunc(
        f"Emails sent this job: {d['emails_sent_job']} | workspace total: {d['workspace_emails_sent']} | duplicates: {d['duplicates']}",
        MAX_LINE,
    ))
    out.append(_trunc(f"Actions: {act_str} | {d['audit_chain_text']}", MAX_LINE))
    u = d["llm_usage"]
    if u and u.get("calls"):
        out.append(_trunc(
            f"LLM: {u.get('calls', 0)} calls | tokens {u.get('input_tokens', 0)}/{u.get('output_tokens', 0)} | "
            f"cost ${u.get('estimated_cost_usd', 0.0):.4f} | {d['elapsed_seconds']:.2f}s",
            MAX_LINE,
        ))
    else:
        out.append(_trunc(f"LLM: 0 calls (offline) | cost $0.0000 | {d['elapsed_seconds']:.2f}s", MAX_LINE))
    out.append(bar)
    return "\n".join(out)


def print_brief(rep: dict, title: str = "", work_dir: str | None = None,
                emails_sent: int | None = None, duplicates: int | None = None,
                elapsed_seconds: float | None = None) -> None:
    """Print brief cleanly to stdout using UTF-8 safe IO, optional rich styling, or ANSI fallback."""
    ensure_utf8_stdio()
    is_tty = bool(hasattr(sys.stdout, "isatty") and sys.stdout.isatty() and not os.environ.get("NO_COLOR"))
    if _RichConsole is not None and is_tty:
        txt = render_brief(rep, title=title, work_dir=work_dir, emails_sent=emails_sent,
                           duplicates=duplicates, elapsed_seconds=elapsed_seconds, use_color=False)
        con = _RichConsole(highlight=False, width=MAX_LINE + 2)
        for line in txt.splitlines():
            if line.startswith("RED delays"):
                con.print(line, style="red")
            elif line.startswith("AMBER float"):
                con.print(line, style="yellow")
            elif line.startswith("GREEN ok"):
                con.print(line, style="green")
            elif line.startswith(("===", "AMBER BRIEF")):
                con.print(line, style="bold")
            else:
                con.print(line)
        return
    print(render_brief(rep, title=title, work_dir=work_dir, emails_sent=emails_sent,
                       duplicates=duplicates, elapsed_seconds=elapsed_seconds, use_color=is_tty))


def render_brief_markdown(rep: dict, title: str = "", work_dir: str | None = None,
                          emails_sent: int | None = None, duplicates: int | None = None,
                          elapsed_seconds: float | None = None) -> str:
    """Render the brief as clean GitHub-flavored Markdown (ASCII only)."""
    txt = render_brief(rep, title=title, work_dir=work_dir, emails_sent=emails_sent,
                       duplicates=duplicates, elapsed_seconds=elapsed_seconds, use_color=False)
    d = build_brief_data(rep, title=title, work_dir=work_dir, emails_sent=emails_sent,
                         duplicates=duplicates, elapsed_seconds=elapsed_seconds)
    evt_tag = "" if d["events_applied"] else " | *(no events applied yet)*"
    return (
        f"# Amber Brief -- Job #{d['job_id']}: {d['title']}\n\n"
        f"- **Day / Date:** Day {d['day']} ({d['date']}){evt_tag}\n"
        f"- **Planner:** `{d['planner']}` | **Confidence:** `{d['confidence']}` | **Verifier:** `{d['verifier']}`\n"
        f"- **Verdict:** {d['verdict']}\n\n"
        f"```text\n{txt}\n```\n"
    )


def render_brief_html(rep: dict, title: str = "", work_dir: str | None = None,
                      emails_sent: int | None = None, duplicates: int | None = None,
                      elapsed_seconds: float | None = None) -> str:
    """Render a self-contained HTML brief with zero external assets."""
    d = build_brief_data(rep, title=title, work_dir=work_dir, emails_sent=emails_sent,
                         duplicates=duplicates, elapsed_seconds=elapsed_seconds)
    e = html.escape

    do_rows = "".join(
        f"<tr><td>{r['rank']}</td><td>{e(ascii_clean(r['item']))}</td><td>{e(ascii_clean(r['why']))}"
        + (f"<br><small><b>Late:</b> {e(ascii_clean(r['lateness_status']))}</small>" if r.get("lateness_status") else "")
        + (f"<br><small><b>Draft:</b> {e(_trunc(r['draft'], 90))}</small>" if r.get("draft") else "")
        + f"</td><td>{e(ascii_clean(r['owner']))}</td><td>{e(ascii_clean(r['action_id']))}</td>"
        f"<td>{e(ascii_clean(r.get('sources', '-')))}</td><td>{e(str(r['confidence']))}</td></tr>"
        for r in d["do_today"]
    ) or "<tr><td colspan='7'>(none)</td></tr>"

    def _risk_cls(lv: str) -> str:
        if lv == "delays_activity":
            return "sev-red"
        if lv == "consumes_float":
            return "sev-amber"
        return "sev-green"

    risk_rows = "".join(
        f"<tr class='{_risk_cls(r.get('level', ''))}'><td><b>{e(_severity_label(r.get('level', '')))}</b></td>"
        f"<td>{e(ascii_clean(str(r.get('submittal_id', '')) + ' ' + str(r.get('package', ''))))}</td>"
        f"<td>{e(str(r.get('slack_days')) + 'd' if r.get('slack_days') is not None else 'n/a')}</td>"
        f"<td>{e(str(_float_left_days(r)) + 'd' if _float_left_days(r) is not None else 'n/a')}</td>"
        f"<td>{e(ascii_clean(', '.join((r.get('sources') or [])[:1]) or '-'))}</td>"
        f"<td>{e(str(r.get('confidence', '-')))}</td></tr>"
        for r in d["risks"][:MAX_RENDER_RISKS]
    ) or "<tr><td colspan='6'>(no schedule risk items)</td></tr>"
    risk_cap_note = ""
    if len(d["risks"]) > MAX_RENDER_RISKS:
        n_red = sum(1 for r in d["risks"] if r.get("level") == "delays_activity")
        n_amb = sum(1 for r in d["risks"] if r.get("level") == "consumes_float")
        risk_cap_note = f"<p class='meta'>Showing top {MAX_RENDER_RISKS} of {len(d['risks'])} risks ({n_red} RED delays, {n_amb} AMBER float).</p>"

    dec_items = "".join(
        f"<li><b>[{e(ascii_clean(dec['action_id']))}] {e(ascii_clean(dec['what']))}</b> -- "
        f"{e(ascii_clean(dec['why']))}<br><code>{e(ascii_clean(dec['cmd']))}</code></li>"
        for dec in d["decisions"][:MAX_RENDER_DECISIONS]
    ) or "<li>(none)</li>"
    dec_cap_note = ""
    if len(d["decisions"]) > MAX_RENDER_DECISIONS:
        dec_cap_note = f"<p class='meta'>Showing top {MAX_RENDER_DECISIONS} of {len(d['decisions'])} decisions.</p>"

    chg_items = "".join(f"<li>{e(ln.lstrip('- ').strip())}</li>" for ln in d["what_changed_lines"])
    trust_items = "".join(f"<li>{e(ln)}</li>" for ln in d["trust"])
    u = d["llm_usage"]
    llm_line = (
        f"LLM: {u.get('calls', 0)} calls | tokens {u.get('input_tokens', 0)}/{u.get('output_tokens', 0)} | "
        f"cost ${u.get('estimated_cost_usd', 0.0):.4f} | {d['elapsed_seconds']:.2f}s"
        if u and u.get("calls")
        else f"LLM: 0 calls (offline) | cost $0.0000 | {d['elapsed_seconds']:.2f}s"
    )
    ac = d["action_counts"]
    return (
        "<!doctype html><html><head><meta charset='utf-8'>"
        f"<title>Amber Brief -- Job #{d['job_id']}</title>"
        "<style>"
        "@page{size:letter;margin:11mm}"
        "body{font-family:'Helvetica Neue',Helvetica,Arial,sans-serif;max-width:920px;margin:20px auto;padding:0 16px;"
        "background:#fff;color:#0a0a0a;line-height:1.38}h1{margin:0 0 4px;font-size:20px;border-bottom:2px solid #0a0a0a;padding-bottom:6px}"
        ".meta{color:#404040;font-size:12px;margin:8px 0 12px}"
        ".verdict{background:#fafafa;border:1px solid #0a0a0a;border-left:5px solid #0a0a0a;padding:9px 12px;font-weight:700;margin-bottom:14px}"
        "h2{font-size:12px;text-transform:uppercase;letter-spacing:.08em;color:#0a0a0a;border-bottom:1px solid #d4d4d4;padding-bottom:3px;margin:14px 0 6px}"
        "table{width:100%;border-collapse:collapse;background:#fff;font-size:12px;page-break-inside:avoid}"
        "th,td{border:1px solid #d4d4d4;padding:5px 7px;text-align:left;vertical-align:top}"
        "th{background:#0a0a0a;color:#fff;font-size:11px;text-transform:uppercase;letter-spacing:.04em}"
        ".sev-red td:first-child{color:#b91c1c;font-weight:700}.sev-amber td:first-child{color:#92400e;font-weight:700}.sev-green td:first-child{color:#166534}"
        "ul,ol{background:#fff;border:1px solid #d4d4d4;padding:8px 24px;margin:0;font-size:12px;page-break-inside:avoid}"
        ".footer{margin-top:14px;padding:8px 12px;border:1px solid #0a0a0a;background:#fafafa;color:#0a0a0a;font-family:monospace;font-size:11px;page-break-inside:avoid}"
        "@media print{body{margin:0;padding:0;font-size:10pt}h1{font-size:15pt}table{font-size:9pt}ul,ol{font-size:9pt}.footer{font-size:8.5pt}}"
        "</style></head><body>"
        f"<h1>Amber Brief -- Job #{d['job_id']}: {e(d['title'])}</h1>"
        f"<div class='meta'>Day {d['day']} ({e(d['date'])})"
        + ("" if d["events_applied"] else " | <b>no events applied yet</b>")
        + f" | Planner: <code>{e(d['planner'])}</code> | "
        f"Confidence: <b>{e(str(d['confidence']))}</b> | <b>{e(d['verifier'])}</b></div>"
        f"<div class='verdict'>{e(d['verdict'])}</div>"
        "<h2>Do Today (Top 5)</h2>"
        "<table><thead><tr><th>Rank</th><th>Item</th><th>Why / Ready Draft</th><th>Owner</th><th>Action ID</th><th>Sources</th><th>Risk conf</th></tr></thead>"
        f"<tbody>{do_rows}</tbody></table>"
        "<h2>Risks</h2>"
        "<table><thead><tr><th>Severity</th><th>Item</th><th>Days vs needed</th><th>Float left</th><th>Source</th><th>Risk conf</th></tr></thead>"
        f"<tbody>{risk_rows}</tbody></table>"
        + risk_cap_note
        + (
            f"<p class='meta'><b>Other project risks (out of scope):</b> "
            f"{e(ascii_clean(str((d.get('other_project_risks_out_of_scope') or {}).get('summary') or '')))}</p>"
            if (d.get("other_project_risks_out_of_scope") or {}).get("count", 0) > 0 else ""
        )
        + f"<h2>Needs Your Decision</h2><ol>{dec_items}</ol>{dec_cap_note}"
        f"<h2>What Changed</h2><ul>{chg_items}</ul>"
        f"<h2>Security / Trust</h2><ul>{trust_items}</ul>"
        f"<div class='footer'>Emails sent this job: {d['emails_sent_job']} | workspace total: {d['workspace_emails_sent']} | duplicates: {d['duplicates']}<br>"
        f"Actions: done={ac.get('done', 0)} pending={ac.get('pending_approval', 0)} rejected={ac.get('rejected', 0)} | {e(d['audit_chain_text'])}<br>"
        f"{e(llm_line)}</div></body></html>"
    )


def write_brief_files(rep: dict, out_dir: str = "outputs", title: str = "", work_dir: str | None = None,
                      emails_sent: int | None = None, duplicates: int | None = None,
                      elapsed_seconds: float | None = None) -> tuple[str, str]:
    """Write Markdown and self-contained HTML brief files to out_dir/brief_job_N.{md,html}."""
    os.makedirs(out_dir, exist_ok=True)
    jid = rep.get("job_id") or 0
    md_path = os.path.join(out_dir, f"brief_job_{jid}.md")
    html_path = os.path.join(out_dir, f"brief_job_{jid}.html")
    with open(md_path, "w", encoding="utf-8") as f:
        f.write(render_brief_markdown(rep, title=title, work_dir=work_dir, emails_sent=emails_sent,
                                      duplicates=duplicates, elapsed_seconds=elapsed_seconds))
    with open(html_path, "w", encoding="utf-8") as f:
        f.write(render_brief_html(rep, title=title, work_dir=work_dir, emails_sent=emails_sent,
                                  duplicates=duplicates, elapsed_seconds=elapsed_seconds))
    return md_path, html_path


def render_brief_pdf(rep: dict, out_path: str, title: str = "", work_dir: str | None = None,
                     emails_sent: int | None = None, duplicates: int | None = None,
                     elapsed_seconds: float | None = None) -> str:
    """Write a clean print-friendly PDF executive brief using Amber's zero-dependency PDF writer."""
    txt = render_brief(rep, title=title, work_dir=work_dir, emails_sent=emails_sent,
                       duplicates=duplicates, elapsed_seconds=elapsed_seconds, use_color=False)
    lines = [ln for ln in txt.splitlines() if not set(ln) <= {"=", "-"}]
    max_lines_per_page = 52
    pages = [lines[i:i + max_lines_per_page] for i in range(0, max(1, len(lines)), max_lines_per_page)]
    jid = rep.get("job_id") or 0
    return documents.write_pdf(out_path, pages, title=f"AMBER EXECUTIVE BRIEF -- JOB #{jid}")


def export_brief(rep: dict, fmt: str = "html", out_path: str = "", out_dir: str = "outputs",
                 title: str = "", work_dir: str | None = None) -> str:
    """Export job brief in 'html', 'md', or 'pdf' format and return the written path."""
    fmt_l = str(fmt or "html").strip().lower()
    if fmt_l not in ("html", "md", "pdf"):
        raise ValueError(f"unsupported brief format {fmt!r}; expected html, md, or pdf")
    jid = rep.get("job_id") or 0
    target = out_path or os.path.join(out_dir, f"brief_job_{jid}.{fmt_l}")
    os.makedirs(os.path.dirname(os.path.abspath(target)), exist_ok=True)
    if fmt_l == "pdf":
        render_brief_pdf(rep, target, title=title, work_dir=work_dir)
    elif fmt_l == "md":
        with open(target, "w", encoding="utf-8") as f:
            f.write(render_brief_markdown(rep, title=title, work_dir=work_dir))
    else:
        with open(target, "w", encoding="utf-8") as f:
            f.write(render_brief_html(rep, title=title, work_dir=work_dir))
    return target


def render_approval_card(ctx: dict) -> str:
    """Format a pending irreversible action card in clean ASCII up to 100 cols per line."""
    sep = "-" * MAX_LINE
    srcs = ascii_clean(", ".join(ctx.get("sources") or []) or "(none)")
    tool_lbl = f"{ctx['tool']} (ack {ctx['reply_id']})" if ctx.get("reply_id") else ctx["tool"]
    lines = [
        sep,
        _trunc(f"Action #{ctx['action_id']} (Job #{ctx['job_id']}) | Tool: {tool_lbl}", MAX_LINE),
        _trunc(f"Recipient : {ctx.get('recipient', '')}", MAX_LINE),
        _trunc(f"Subject   : {ctx.get('subject', '')}", MAX_LINE),
        *_wrap_lines(ctx.get("reason", ""), prefix="Reason    : ", subsequent="            "),
        *([_trunc(f"Fact      : Late: {ctx['lateness_status']}", MAX_LINE)] if ctx.get("lateness_status") else []),
        *_wrap_lines(f"Risk conf {ctx.get('confidence')} | Sources: {srcs}", prefix="Confidence: ", subsequent="            "),
        "Draft Body:",
    ]
    for raw_ln in str(ctx.get("body", "")).splitlines() or [""]:
        lines.extend(_wrap_lines(raw_ln, prefix="  ", subsequent="  ") if raw_ln.strip() else [""])
    lines.append(sep)
    return "\n".join(lines)
