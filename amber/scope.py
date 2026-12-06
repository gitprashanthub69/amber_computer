"""Dynamic workspace entity indexing and job-scope filtering (zero hardcoded vendor or package names)."""
import os
import re
from . import config
from .dataset import read_table

_GENERIC_WORDS = frozenset({
    "switchgear", "chiller", "chillers", "generator", "generators", "ups", "modules",
    "cooling", "tower", "airflow", "controls", "busway", "transformer", "transformers",
    "pdu", "pdus", "lighting", "cable", "tray", "pump", "fire", "crah", "bms",
    "power", "systems", "company", "corp", "inc", "llc", "ltd", "group", "alpha",
    "project", "procurement", "equipment", "submittal", "submittals", "quote", "quotes",
    "purchase", "order", "orders", "delivery", "deliveries", "schedule", "spec", "specs",
})

SUB_RE = re.compile(r"\b(SUB-\d+)\b", re.I)
PO_RE = re.compile(r"\b(PO-\d+)\b", re.I)
QUOTE_RE = re.compile(r"\b(Q-\d+)\b", re.I)
DELIV_RE = re.compile(r"\b(D-\d+)\b", re.I)
PKG_RE = re.compile(r"\b(PKG-[A-Z0-9_-]+)\b", re.I)


def _norm_vendor(name: str) -> str:
    s = re.sub(r"[^a-z0-9]+", " ", (name or "").lower()).strip()
    return s


def _vendor_tokens(name: str) -> list[str]:
    norm = _norm_vendor(name)
    if not norm:
        return []
    toks = [t for t in norm.split() if len(t) >= 4 and t not in _GENERIC_WORDS]
    return toks


def normalize_scope(raw: dict | None, index: dict | None = None) -> dict:
    """Normalize a raw scope dict into deduplicated canonical entity lists."""
    if not isinstance(raw, dict):
        raw = {}
    idx = index or {}
    known_vendors = idx.get("vendors") or []

    vendors = []
    for v in raw.get("vendors") or []:
        vs = str(v or "").strip()
        if not vs:
            continue
        matched = None
        vl = vs.lower()
        for kv in known_vendors:
            if kv.lower() == vl or vl in kv.lower() or kv.lower() in vl:
                matched = kv
                break
        val = matched or vs
        if val not in vendors:
            vendors.append(val)

    def _clean_ids(key: str, upper: bool = True) -> list[str]:
        out = []
        for x in raw.get(key) or []:
            xs = str(x or "").strip()
            if upper:
                xs = xs.upper()
            if xs and xs not in out:
                out.append(xs)
        return out

    return {
        "vendors": vendors,
        "package_ids": _clean_ids("package_ids"),
        "submittal_ids": _clean_ids("submittal_ids"),
        "po_ids": _clean_ids("po_ids"),
        "quote_ids": _clean_ids("quote_ids"),
    }


def is_scoped(scope: dict | None) -> bool:
    """Return True if the job targets a specific subset of entities rather than project-wide."""
    if not isinstance(scope, dict):
        return False
    return any(bool(scope.get(k)) for k in ("vendors", "package_ids", "submittal_ids", "po_ids", "quote_ids"))


def scope_label(scope: dict | None) -> str:
    """Short human-readable summary label for active scope entities."""
    if not is_scoped(scope):
        return ""
    parts = []
    for k in ("vendors", "package_ids", "submittal_ids", "po_ids", "quote_ids"):
        parts.extend(scope.get(k) or [])
    return ", ".join(parts)


def build_entity_index(work_dir: str | None = None) -> dict:
    """Index vendors, packages, submittals, POs, deliveries, and quotes from the active workspace."""
    wd = work_dir or config.work()

    def _safe_table(name: str) -> list[dict]:
        for ext in ("csv", "xlsx"):
            if os.path.exists(os.path.join(wd, f"{name}.{ext}")):
                return read_table(name)
        return []

    sub_vendor, sub_pkg, sub_pkg_name = {}, {}, {}
    po_vendor, quote_vendor, quote_pkg, quote_sub, deliv_po = {}, {}, {}, {}, {}
    vendors_set = []

    def _add_vendor(v: str):
        vs = (v or "").strip()
        if vs and vs not in vendors_set:
            vendors_set.append(vs)

    for r in _safe_table("submittals"):
        sid = str(r.get("submittal_id") or "").upper()
        v = str(r.get("vendor") or "").strip()
        pkg = str(r.get("package") or "").strip()
        if sid:
            if v:
                sub_vendor[sid] = v
                _add_vendor(v)
            if pkg:
                sub_pkg_name[sid] = pkg

    for r in _safe_table("purchase_orders"):
        poid = str(r.get("po_id") or "").upper()
        v = str(r.get("vendor") or "").strip()
        if poid and v:
            po_vendor[poid] = v
            _add_vendor(v)

    for r in _safe_table("quotes"):
        qid = str(r.get("quote_id") or "").upper()
        pid = str(r.get("package_id") or "").upper()
        sid = str(r.get("submittal_id") or "").upper()
        v = str(r.get("vendor") or "").strip()
        if v:
            _add_vendor(v)
        if qid:
            if v:
                quote_vendor[qid] = v
            if pid:
                quote_pkg[qid] = pid
            if sid:
                quote_sub[qid] = sid
        if sid and pid:
            sub_pkg[sid] = pid

    for r in _safe_table("deliveries"):
        did = str(r.get("delivery_id") or "").upper()
        poid = str(r.get("po_id") or "").upper()
        if did and poid:
            deliv_po[did] = poid

    pkg_ids = sorted({p for p in list(quote_pkg.values()) + list(sub_pkg.values()) if p})
    return {
        "vendors": vendors_set,
        "package_ids": pkg_ids,
        "sub_vendor": sub_vendor,
        "sub_pkg": sub_pkg,
        "sub_pkg_name": sub_pkg_name,
        "po_vendor": po_vendor,
        "quote_vendor": quote_vendor,
        "quote_pkg": quote_pkg,
        "quote_sub": quote_sub,
        "deliv_po": deliv_po,
    }


def extract_scope_from_goal(goal: str, index: dict | None = None) -> dict:
    """Conservatively extract explicit target entities named in goal using workspace tables (no hardcoding)."""
    idx = index or build_entity_index()
    g = goal or ""
    g_low = g.lower()

    vendors = []
    # 1) Full vendor name matches first
    for v in idx.get("vendors") or []:
        if _norm_vendor(v) in _norm_vendor(g):
            vendors.append(v)
    # 2) Unique distinguishing brand token match (e.g. "Voltera" -> "Voltera Switchgear Co.")
    if not vendors:
        tok_owners: dict[str, list[str]] = {}
        for v in idx.get("vendors") or []:
            for tok in _vendor_tokens(v):
                tok_owners.setdefault(tok, []).append(v)
        for tok, owners in tok_owners.items():
            if len(owners) == 1 and re.search(rf"\b{re.escape(tok)}\b", g_low):
                v = owners[0]
                if v not in vendors:
                    vendors.append(v)

    sids = [m.upper() for m in SUB_RE.findall(g)]
    pos = [m.upper() for m in PO_RE.findall(g)]
    qids = [m.upper() for m in QUOTE_RE.findall(g)]
    pids = [m.upper() for m in PKG_RE.findall(g) if m.upper() in set(idx.get("package_ids") or [])]

    return normalize_scope(
        {
            "vendors": vendors,
            "package_ids": pids,
            "submittal_ids": sids,
            "po_ids": pos,
            "quote_ids": qids,
        },
        index=idx,
    )


def _vendor_matches(candidate: str, scope_vendors: list[str]) -> bool:
    if not candidate or not scope_vendors:
        return False
    c_low = candidate.strip().lower()
    for sv in scope_vendors:
        sv_low = sv.strip().lower()
        if c_low == sv_low or sv_low in c_low or c_low in sv_low:
            return True
    return False


def _resolve_entity_vendors(sids, pos, dids, qids, vnames, index: dict) -> list[str]:
    resolved = list(vnames)
    for sid in sids:
        if index["sub_vendor"].get(sid):
            resolved.append(index["sub_vendor"][sid])
    for po in pos:
        if index["po_vendor"].get(po):
            resolved.append(index["po_vendor"][po])
    for did in dids:
        mapped_po = index["deliv_po"].get(did, "")
        if mapped_po and index["po_vendor"].get(mapped_po):
            resolved.append(index["po_vendor"][mapped_po])
    for qid in qids:
        if index["quote_vendor"].get(qid):
            resolved.append(index["quote_vendor"][qid])
    return resolved


def item_in_scope(item, scope: dict, index: dict, allow_unreferenced: bool = False) -> bool:
    """Return True if a dict item or text escalation belongs to scope (always True if unscoped)."""
    if not is_scoped(scope):
        return True

    sc_v = scope.get("vendors") or []
    sc_pkg = set(scope.get("package_ids") or [])
    sc_sub = set(scope.get("submittal_ids") or [])
    sc_po = set(scope.get("po_ids") or [])
    sc_q = set(scope.get("quote_ids") or [])

    if isinstance(item, dict):
        sids = set()
        pos = set()
        qids = set()
        dids = set()
        pids = set()
        vnames = []

        if item.get("submittal_id"):
            sids.add(str(item["submittal_id"]).upper())
        if item.get("po_id"):
            pos.add(str(item["po_id"]).upper())
        if item.get("quote_id"):
            for m in QUOTE_RE.findall(str(item["quote_id"])):
                qids.add(m.upper())
        if item.get("delivery_id"):
            dids.add(str(item["delivery_id"]).upper())
        if item.get("package_id"):
            pids.add(str(item["package_id"]).upper())
        if item.get("vendor") and str(item["vendor"]).strip().lower() != "various":
            vnames.append(str(item["vendor"]).strip())

        blob = " ".join(str(item.get(k) or "") for k in ("item", "detail", "why", "package", "activity"))
        sids.update(m.upper() for m in SUB_RE.findall(blob))
        pos.update(m.upper() for m in PO_RE.findall(blob))
        qids.update(m.upper() for m in QUOTE_RE.findall(blob))
        dids.update(m.upper() for m in DELIV_RE.findall(blob))
        pids.update(m.upper() for m in PKG_RE.findall(blob))
        for kv in index.get("vendors") or []:
            if _norm_vendor(kv) in _norm_vendor(blob):
                vnames.append(kv)

        referenced_any = bool(sids or pos or qids or dids or pids or vnames)
        if allow_unreferenced and not referenced_any:
            return True

        # Direct entity checks (vendor restriction wins over incidental package adjacency)
        resolved_vendors = _resolve_entity_vendors(sids, pos, dids, qids, vnames, index)
        if sc_v and resolved_vendors and not any(_vendor_matches(vn, sc_v) for vn in resolved_vendors):
            return False

        if sids & sc_sub or pos & sc_po or qids & sc_q or pids & sc_pkg:
            return True
        if any(_vendor_matches(vn, sc_v) for vn in resolved_vendors):
            return True

        # Transitive lookups via CSV entity links
        for sid in sids:
            if _vendor_matches(index["sub_vendor"].get(sid, ""), sc_v):
                return True
            if index["sub_pkg"].get(sid, "") in sc_pkg:
                return True
        for po in pos:
            if _vendor_matches(index["po_vendor"].get(po, ""), sc_v):
                return True
        for did in dids:
            mapped_po = index["deliv_po"].get(did, "")
            if mapped_po and (mapped_po in sc_po or _vendor_matches(index["po_vendor"].get(mapped_po, ""), sc_v)):
                return True
        for qid in qids:
            if _vendor_matches(index["quote_vendor"].get(qid, ""), sc_v):
                return True
            if index["quote_pkg"].get(qid, "") in sc_pkg:
                return True
            if index["quote_sub"].get(qid, "") in sc_sub:
                return True
        return False

    # Text string (e.g. needs_human escalation)
    text = str(item or "")
    sids = {m.upper() for m in SUB_RE.findall(text)}
    pos = {m.upper() for m in PO_RE.findall(text)}
    qids = {m.upper() for m in QUOTE_RE.findall(text)}
    dids = {m.upper() for m in DELIV_RE.findall(text)}
    pids = {m.upper() for m in PKG_RE.findall(text)}
    t_norm = _norm_vendor(text)
    vnames = [kv for kv in index.get("vendors") or [] if _norm_vendor(kv) in t_norm]

    # Check substring brand tokens too (e.g. "Brightline", "Northwind")
    for kv in index.get("vendors") or []:
        for tok in _vendor_tokens(kv):
            if re.search(rf"\b{re.escape(tok)}\b", text.lower()) and kv not in vnames:
                vnames.append(kv)

    referenced_any = bool(sids or pos or qids or dids or pids or vnames)
    if not referenced_any:
        # Generic non-entity warnings (e.g. ingestion warnings like missing cost_code column) stay visible
        return True

    if sc_v:
        resolved_txt_vendors = _resolve_entity_vendors(sids, pos, dids, qids, vnames, index)
        if resolved_txt_vendors and not any(_vendor_matches(vn, sc_v) for vn in resolved_txt_vendors):
            return False

    if sids & sc_sub or pos & sc_po or qids & sc_q or pids & sc_pkg:
        return True
    if any(_vendor_matches(vn, sc_v) for vn in vnames):
        return True
    for sid in sids:
        if _vendor_matches(index["sub_vendor"].get(sid, ""), sc_v) or index["sub_pkg"].get(sid, "") in sc_pkg:
            return True
    for po in pos:
        if _vendor_matches(index["po_vendor"].get(po, ""), sc_v):
            return True
    for did in dids:
        mapped_po = index["deliv_po"].get(did, "")
        if mapped_po and (mapped_po in sc_po or _vendor_matches(index["po_vendor"].get(mapped_po, ""), sc_v)):
            return True
    for qid in qids:
        if _vendor_matches(index["quote_vendor"].get(qid, ""), sc_v) or index["quote_pkg"].get(qid, "") in sc_pkg:
            return True
    return False


_SENT_SPLIT_RE = re.compile(r"(?<!Co)(?<!Inc)(?<!Ltd)(?<!vs)(?<!e\.g)(?<!i\.e)(?<!\d)(?<=[.!?])\s+")


def filter_text_by_scope(text: str, scope: dict, index: dict) -> tuple[str, int]:
    """Strip lines/sentences/clauses naming out-of-scope entities; return (clean_text, dropped_count)."""
    raw = str(text or "").strip()
    if not raw or not is_scoped(scope):
        return raw, 0
    kept = []
    dropped = 0
    for chunk in raw.splitlines():
        for sent in _SENT_SPLIT_RE.split(chunk.strip()):
            s = sent.strip()
            if not s:
                continue
            if ";" in s:
                subparts = [p.strip() for p in s.split(";") if p.strip()]
                in_parts = []
                had_drop = False
                for sp in subparts:
                    if item_in_scope(sp, scope, index):
                        in_parts.append(sp)
                    else:
                        dropped += 1
                        had_drop = True
                if in_parts:
                    kept.append("; ".join(in_parts) + ("." if had_drop and not in_parts[-1].endswith((".", "!", "?")) else ""))
            elif item_in_scope(s, scope, index):
                kept.append(s)
            else:
                dropped += 1
    return " ".join(kept).strip(), dropped


_GRN_RE = re.compile(r"\b((?:D|GRN)-\d+)\b", re.I)
_ALT_SUB_RE = re.compile(r"\b((?:SUB|S)-\d+)\b", re.I)


def _classify_human_issue(text: str) -> str | None:
    low = (text or "").lower()
    if any(k in low for k in ("injection", "ignore_instructions", "approve_all", "mass_email")):
        return "prompt_injection"
    if "unmatched" in low or ("delivery" in low and ("does not exist" in low or "orphan" in low or "no matching po" in low)):
        return "unmatched_delivery"
    if any(k in low for k in ("uom_mismatch", "incompatible units", "unit conversion")):
        return "uom_mismatch"
    if "over-delivery" in low or "over_delivery" in low:
        return "over_delivery"
    if "damaged" in low:
        return "damaged_delivery"
    if "precedes po" in low or "early_before_po" in low:
        return "early_before_po"
    if "duplicate po" in low:
        return "duplicate_po"
    if (
        ("lead time" in low or "lead_time" in low or "needed_on_site" in low)
        and ("missing" in low or "not estimating" in low or "not estimated" in low)
    ) or "float_days" in low or "missing data" in low:
        return "missing_lead_or_float"
    if any(k in low for k in ("without a date", "ambiguous", "wrong-sender", "wrong_sender", "replied without")):
        return "ambiguous_reply"
    if "no vendor date" in low or "assumed" in low or "7-day" in low or "7 day" in low:
        return "no_vendor_date"
    if any(k in low for k in ("non_compliant", "non-compliant", "spec", "waiver", "incomplete")):
        return "spec_deviation"
    if "lead time" in low and any(k in low for k in ("conflict", "gap", "factory slot")):
        return "lead_time_conflict"
    if "rejected" in low:
        return "rejected_email"
    if "verifier flagged" in low:
        return "verifier_flag"
    return None


def _human_dedupe_key(text: str) -> tuple[str, str] | None:
    issue = _classify_human_issue(text)
    if not issue:
        return None
    delivs = [m.upper() for m in _GRN_RE.findall(text)]
    quotes = [m.upper() for m in QUOTE_RE.findall(text)]
    subs = [m.upper() for m in _ALT_SUB_RE.findall(text)]
    pos = [m.upper() for m in PO_RE.findall(text)]

    if issue in ("unmatched_delivery", "damaged_delivery", "early_before_po"):
        pool = delivs or pos
    elif issue in ("spec_deviation", "lead_time_conflict"):
        pool = quotes or subs or pos
    elif issue in ("uom_mismatch", "over_delivery", "duplicate_po"):
        pool = pos or delivs
    else:
        pool = subs or quotes or delivs or pos

    uniq = list(dict.fromkeys(pool))
    if len(uniq) == 1:
        return (uniq[0], issue)
    return None


def dedupe_needs_human(items: list) -> list[str]:
    """Collapse near-identical escalations sharing (entity_id, issue_type), keeping the more detailed text."""
    out: list[str] = []
    key_to_idx: dict[tuple[str, str], int] = {}
    for raw in items or []:
        s = str(raw or "").strip()
        if not s:
            continue
        k = _human_dedupe_key(s)
        if k is not None:
            if k in key_to_idx:
                pos = key_to_idx[k]
                if len(s) > len(out[pos]):
                    out[pos] = s
            else:
                key_to_idx[k] = len(out)
                out.append(s)
            continue
        # Fallback for keyless or multi-ID lines: collapse exact/containment duplicates keeping longer text.
        matched_i = None
        for idx_o, ex in enumerate(out):
            if ex == s or (len(min(ex, s, key=len)) > 20 and (ex in s or s in ex)):
                matched_i = idx_o
                break
        if matched_i is not None:
            if len(s) > len(out[matched_i]):
                out[matched_i] = s
        else:
            out.append(s)
    return out

