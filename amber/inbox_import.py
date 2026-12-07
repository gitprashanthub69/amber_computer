"""Real-mailbox importer (.eml and .mbox) into Amber workspace inbox.jsonl & documents/."""
import difflib
import email
import email.policy
import email.utils
import hashlib
import html
import json
import logging
import mailbox
import os
import re
from . import config, ingest, replies, state

logger = logging.getLogger(__name__)

_SUB_RE = re.compile(r"\b(SUB-\d+)\b", re.I)
_PO_RE = re.compile(r"\b(PO-\d+)\b", re.I)
_HTML_TAG_RE = re.compile(r"<[^>]+>")
_HTML_BLOCK_RE = re.compile(r"</?(?:p|div|br|tr|li|h[1-6])\b[^>]*>", re.I)

_QUOTE_SPLIT_RES = (
    re.compile(r"(?:^|\n)\s*On\s+.{5,120}wrote:\s*(?:\n|$)", re.I),
    re.compile(r"(?:^|\n)-{2,}\s*Original Message\s*-{2,}\s*(?:\n|$)", re.I),
    re.compile(r"(?:^|\n)From:\s+[^\n]+\n(?:Sent|Date):\s+[^\n]+\nTo:\s+[^\n]+", re.I),
)
_SIG_SPLIT_RE = re.compile(
    r"(?:^|\n)--\s*\n|(?:^|\n)Sent from my (?:iPhone|iPad|Android|Galaxy|Pixel|Mobile)\b",
    re.I,
)


def _safe_attachment_name(raw_name: str, fallback_idx: int) -> str:
    base = os.path.basename(str(raw_name or "").replace("\\", "/")).strip()
    cleaned = re.sub(r"[^A-Za-z0-9._-]+", "_", base).strip("._")
    if not cleaned:
        cleaned = f"attachment_{fallback_idx}.pdf"
    if not cleaned.lower().endswith(".pdf"):
        cleaned += ".pdf"
    return cleaned


def strip_threads_and_signatures(body: str) -> str:
    """Remove quoted reply history ('> ...', 'On ... wrote:', 'Original Message') and '-- ' signatures."""
    txt = str(body or "").replace("\r\n", "\n").replace("\r", "\n")
    for rx in _QUOTE_SPLIT_RES:
        m = rx.search(txt)
        if m:
            txt = txt[: m.start()]
    m_sig = _SIG_SPLIT_RE.search(txt)
    if m_sig:
        txt = txt[: m_sig.start()]
    lines = []
    for ln in txt.splitlines():
        if ln.lstrip().startswith(">"):
            continue
        lines.append(ln.rstrip())
    cleaned = "\n".join(lines).strip()
    cleaned = re.sub(r"\n{3,}", "\n\n", cleaned)
    return cleaned


def _html_to_text(raw_html: str) -> str:
    txt = re.sub(r"<(script|style)[^>]*>.*?</\1>", " ", raw_html, flags=re.I | re.S)
    txt = _HTML_BLOCK_RE.sub("\n", txt)
    txt = _HTML_TAG_RE.sub(" ", txt)
    txt = html.unescape(txt)
    lines = [re.sub(r"[ \t]+", " ", ln).strip() for ln in txt.splitlines()]
    return "\n".join(ln for ln in lines if ln)


def _extract_email_parts(msg: email.message.Message) -> tuple[str, list[tuple[str, bytes]]]:
    plain_parts: list[str] = []
    html_parts: list[str] = []
    pdfs: list[tuple[str, bytes]] = []
    att_idx = 0

    parts = msg.walk() if msg.is_multipart() else [msg]
    for part in parts:
        if part.is_multipart():
            continue
        ctype = (part.get_content_type() or "").lower()
        disp = (part.get_content_disposition() or "").lower()
        fname = part.get_filename() or ""
        if ctype == "application/pdf" or fname.lower().endswith(".pdf"):
            payload = part.get_payload(decode=True)
            if payload:
                att_idx += 1
                pdfs.append((_safe_attachment_name(fname, att_idx), payload))
            continue
        if disp == "attachment":
            continue
        if ctype in ("text/plain", "text/html") or not ctype:
            raw_bytes = part.get_payload(decode=True)
            if raw_bytes is None:
                val = part.get_payload()
                decoded = str(val or "")
            else:
                charset = part.get_content_charset() or "utf-8"
                try:
                    decoded = raw_bytes.decode(charset, errors="replace")
                except LookupError:
                    decoded = raw_bytes.decode("utf-8", errors="replace")
            if ctype == "text/html":
                html_parts.append(_html_to_text(decoded))
            else:
                plain_parts.append(decoded)

    raw_body = "\n".join(plain_parts).strip() if plain_parts else "\n".join(html_parts).strip()
    return raw_body, pdfs


def _is_auto_reply(msg: email.message.Message, subject: str, body: str) -> tuple[bool, str]:
    auto_sub = str(msg.get("Auto-Submitted") or "").strip().lower()
    if auto_sub and auto_sub != "no":
        return True, f"header Auto-Submitted={auto_sub}"
    if msg.get("X-Auto-Response-Suppress"):
        return True, "header X-Auto-Response-Suppress"
    prec = str(msg.get("Precedence") or "").strip().lower()
    if prec in ("auto_reply", "bulk", "junk"):
        return True, f"header Precedence={prec}"
    if str(msg.get("Return-Path") or "").strip() == "<>":
        return True, "empty Return-Path <>"
    if replies.OOO_RE.search(f"{subject}\n{body}"):
        return True, "out-of-office wording"
    return False, ""


def _parse_email_date(msg: email.message.Message, fallback_day: int) -> tuple[str, str]:
    raw = str(msg.get("Date") or "").strip()
    warn = ""
    if raw:
        try:
            dt_obj = email.utils.parsedate_to_datetime(raw)
            if dt_obj is not None:
                return dt_obj.date().isoformat(), ""
        except (TypeError, ValueError) as exc:
            logger.warning("Failed parsing Date header %r via parsedate_to_datetime: %s", raw, exc)
            warn = f"unparseable email Date header {raw!r}: {exc}"
        m = re.search(r"(\d{4}-\d{2}-\d{2})", raw)
        if m:
            return m.group(1), ""
        if not warn:
            warn = f"unrecognized email Date header {raw!r}; defaulted to simulated day {fallback_day}"
    return config.date_of(fallback_day).isoformat(), warn


def _map_entities(
    subject: str,
    body: str,
    sender: str,
    attachment_names: list[str],
    subs: list[dict],
    pos: list[dict],
) -> dict:
    """Map imported message onto submittal_id, vendor, and po_id with confidence & ambiguity flags."""
    blob = " ".join([subject, body] + attachment_names)
    sub_ids_found = list(dict.fromkeys(m.upper() for m in _SUB_RE.findall(blob)))
    po_ids_found = list(dict.fromkeys(m.upper() for m in _PO_RE.findall(blob)))

    subs_by_id = {str(r.get("submittal_id") or "").upper(): r for r in subs if r.get("submittal_id")}
    pos_by_id = {str(r.get("po_id") or "").upper(): r for r in pos if r.get("po_id")}

    # Collect known vendors and sender domain/name clues
    _, sender_addr = email.utils.parseaddr(sender)
    sender_display, _ = email.utils.parseaddr(sender)
    sender_addr_l = (sender_addr or sender or "").strip().lower()
    sender_dom = sender_addr_l.split("@")[-1] if "@" in sender_addr_l else ""

    matched_sub_id = ""
    matched_po_id = po_ids_found[0] if len(po_ids_found) == 1 else ""
    matched_vendor = ""
    conf = 0.0
    reasons: list[str] = []
    ambiguous = False
    human_reason = ""

    valid_subs = [sid for sid in sub_ids_found if sid in subs_by_id]
    if len(valid_subs) == 1:
        matched_sub_id = valid_subs[0]
        matched_vendor = subs_by_id[matched_sub_id].get("vendor", "")
        conf = 0.98
        reasons.append(f"explicit {matched_sub_id}")
    elif len(valid_subs) > 1:
        matched_sub_id = valid_subs[0]
        matched_vendor = subs_by_id[matched_sub_id].get("vendor", "")
        conf = 0.6
        ambiguous = True
        human_reason = f"mentions multiple submittals ({', '.join(valid_subs)}); verify primary target"
        reasons.append("multiple submittals")

    if not matched_vendor and len(po_ids_found) == 1 and po_ids_found[0] in pos_by_id:
        matched_vendor = pos_by_id[po_ids_found[0]].get("vendor", "")
        conf = max(conf, 0.92)
        reasons.append(f"explicit {po_ids_found[0]}")
    elif len(po_ids_found) > 1:
        ambiguous = True
        conf = min(conf, 0.55) if conf else 0.55
        human_reason = human_reason or f"mentions multiple POs ({', '.join(po_ids_found)}); verify target"

    # Vendor match from sender email / domain / display / body when submittal wasn't explicitly named
    if not matched_sub_id:
        vendor_candidates: dict[str, float] = {}
        for r in subs + pos:
            v = str(r.get("vendor") or "").strip()
            ve = str(r.get("vendor_email") or "").strip().lower()
            if not v:
                continue
            score = vendor_candidates.get(v, 0.0)
            if ve and sender_addr_l and ve == sender_addr_l:
                score = max(score, 0.92)
            elif ve and "@" in ve and sender_dom and ve.split("@")[-1] == sender_dom:
                score = max(score, 0.88)
            elif ve and "@" in ve and sender_dom and re.sub(r"[^a-z0-9]+", "", ve.split("@")[-1]) == re.sub(r"[^a-z0-9]+", "", sender_dom):
                score = max(score, 0.86)
            elif v.lower() in blob.lower() or (sender_display and v.lower() in sender_display.lower()):
                score = max(score, 0.80)
            else:
                ratio = difflib.SequenceMatcher(None, re.sub(r"[^a-z0-9]+", "", v.lower()),
                                                re.sub(r"[^a-z0-9]+", "", (sender_display or sender_dom).lower())).ratio()
                if ratio >= 0.65:
                    score = max(score, round(ratio * 0.85, 2))
            if score > 0:
                vendor_candidates[v] = score

        if vendor_candidates:
            best_v, best_sc = max(vendor_candidates.items(), key=lambda kv: kv[1])
            matched_vendor = matched_vendor or best_v
            open_for_v = [
                r["submittal_id"] for r in subs
                if r.get("vendor") == best_v and not ingest.is_closed_submittal_status(r.get("status", ""))
            ]
            all_for_v = [r["submittal_id"] for r in subs if r.get("vendor") == best_v]
            pool = open_for_v or all_for_v
            if len(pool) == 1 and not matched_po_id:
                matched_sub_id = pool[0]
                conf = max(conf, best_sc)
                reasons.append(f"vendor {best_v!r} -> single open submittal {pool[0]}")
                if best_sc < 0.75:
                    ambiguous = True
                    human_reason = f"fuzzy vendor match {sender_addr_l or sender} -> {best_v!r} ({pool[0]}, conf {best_sc})"
            elif len(pool) > 1 and not matched_po_id:
                pkg_hits = [
                    r["submittal_id"] for r in subs
                    if r["submittal_id"] in pool and str(r.get("package") or "").strip().lower() in blob.lower()
                ]
                if len(pkg_hits) == 1:
                    matched_sub_id = pkg_hits[0]
                    conf = max(conf, round(min(best_sc, 0.88), 2))
                    reasons.append(f"vendor {best_v!r} + unique package match -> {pkg_hits[0]}")
                else:
                    conf = max(conf, min(best_sc, 0.55))
                    ambiguous = True
                    human_reason = f"vendor {best_v!r} has {len(pool)} candidate submittals ({', '.join(pool[:4])}); confirm target"
            elif matched_po_id:
                conf = max(conf, 0.90)
        elif not matched_po_id and not sub_ids_found:
            conf = 0.35
            ambiguous = True
            human_reason = f"could not map sender {sender or 'unknown'} or subject to any submittal, PO, or vendor"

    if sub_ids_found and not matched_sub_id and not matched_po_id:
        conf = max(conf, 0.45)
        ambiguous = True
        human_reason = f"references unknown ID(s) {', '.join(sub_ids_found)}"

    return {
        "submittal_id": matched_sub_id,
        "po_id": matched_po_id,
        "vendor": matched_vendor,
        "confidence": round(conf or 0.35, 2),
        "ambiguous": ambiguous,
        "reason": "; ".join(reasons) or "unmapped",
        "human_reason": human_reason,
    }


def _iter_source_messages(inbox_path: str) -> list[tuple[str, email.message.Message]]:
    """Collect (source_tag, Message) tuples deterministically from .eml files or .mbox archives."""
    msgs: list[tuple[str, email.message.Message]] = []
    if os.path.isfile(inbox_path):
        targets = [inbox_path]
    elif os.path.isdir(inbox_path):
        targets = [
            os.path.join(inbox_path, fn)
            for fn in sorted(os.listdir(inbox_path))
            if os.path.isfile(os.path.join(inbox_path, fn)) and fn.lower().endswith((".eml", ".mbox"))
        ]
    else:
        raise FileNotFoundError(f"inbox path not found: {inbox_path}")

    for path in targets:
        bname = os.path.basename(path)
        if bname.lower().endswith(".eml"):
            with open(path, "rb") as f:
                msg = email.message_from_binary_file(f, policy=email.policy.default)
            msgs.append((bname, msg))
        elif bname.lower().endswith(".mbox"):
            mb = mailbox.mbox(path)
            try:
                for idx, m in enumerate(mb, 1):
                    raw = m.as_bytes()
                    parsed = email.message_from_bytes(raw, policy=email.policy.default)
                    msgs.append((f"{bname}#{idx}", parsed))
            finally:
                mb.close()
    return msgs


def import_inbox(
    inbox_path: str,
    work_dir: str | None = None,
    day: int | None = None,
    replace: bool = False,
) -> dict:
    """Import .eml / .mbox files into workspace/inbox.jsonl and extract PDF attachments to documents/."""
    wd = work_dir or config.work()
    os.makedirs(wd, exist_ok=True)
    docs_dir = os.path.join(wd, "documents")
    os.makedirs(docs_dir, exist_ok=True)
    inbox_jsonl = os.path.join(wd, "inbox.jsonl")

    sim_day = int(day) if day is not None else (state.day() if os.path.exists(os.path.join(wd, "amber_state.db")) else 0)
    subs = ingest.load_table("submittals", wd) if ingest.has_table("submittals", wd) else []
    pos = ingest.load_table("purchase_orders", wd) if ingest.has_table("purchase_orders", wd) else []

    existing: list[dict] = []
    seen_fps: set[str] = set()
    if os.path.exists(inbox_jsonl) and not replace:
        with open(inbox_jsonl, encoding="utf-8", errors="replace") as f:
            for ln in f:
                if ln.strip():
                    rec = json.loads(ln)
                    existing.append(rec)
                    if rec.get("message_fingerprint"):
                        seen_fps.add(rec["message_fingerprint"])

    imported: list[dict] = []
    warnings: list[str] = []
    extracted_pdfs: list[str] = []
    skipped_dupes = 0
    next_idx = len(existing) + 1

    for src_tag, msg in _iter_source_messages(inbox_path):
        subject = str(msg.get("Subject") or "").strip()
        sender = str(msg.get("From") or "").strip()
        msg_id_hdr = str(msg.get("Message-ID") or "").strip()
        iso_date, date_warn = _parse_email_date(msg, sim_day)
        raw_body, pdf_atts = _extract_email_parts(msg)
        cleaned_body = strip_threads_and_signatures(raw_body)
        if not cleaned_body and raw_body:
            cleaned_body = raw_body.strip()

        fp_src = msg_id_hdr or f"{sender}|{iso_date}|{subject}|{cleaned_body}"
        fp = hashlib.sha256(fp_src.encode("utf-8")).hexdigest()[:20]
        if fp in seen_fps:
            skipped_dupes += 1
            continue
        seen_fps.add(fp)

        saved_atts: list[str] = []
        for att_name, att_bytes in pdf_atts:
            out_name = att_name
            out_path = os.path.join(docs_dir, out_name)
            if os.path.exists(out_path):
                with open(out_path, "rb") as curf:
                    if curf.read() != att_bytes:
                        stem, ext = os.path.splitext(att_name)
                        out_name = f"{stem}_{fp[:6]}{ext}"
                        out_path = os.path.join(docs_dir, out_name)
            with open(out_path, "wb") as outf:
                outf.write(att_bytes)
            saved_atts.append(out_name)
            if out_name not in extracted_pdfs:
                extracted_pdfs.append(out_name)

        is_auto, auto_why = _is_auto_reply(msg, subject, cleaned_body)
        mapping = _map_entities(subject, cleaned_body, sender, saved_atts, subs, pos)
        eid = f"EM-IMP-{next_idx}"
        next_idx += 1

        rec = {
            "id": eid,
            "day": sim_day,
            "date": iso_date,
            "from": sender,
            "submittal_id": mapping["submittal_id"],
            "po_id": mapping["po_id"],
            "vendor": mapping["vendor"],
            "subject": subject,
            "body": cleaned_body,
            "attachments": saved_atts,
            "auto_reply": is_auto,
            "auto_reply_reason": auto_why,
            "mapping": mapping,
            "imported_from": src_tag,
            "message_fingerprint": fp,
        }
        if is_auto:
            rec["kind_hint"] = "auto_reply"
        imported.append(rec)

        if date_warn:
            warnings.append(f"Inbox import ({eid}, {src_tag}): {date_warn}")
        if mapping["ambiguous"] or mapping["confidence"] < 0.7:
            msg_w = f"Inbox import ({eid}, {src_tag}): {mapping['human_reason'] or 'ambiguous entity mapping'}"
            warnings.append(msg_w)

    mode = "w" if replace else "a"
    with open(inbox_jsonl, mode, encoding="utf-8") as f:
        for rec in imported:
            f.write(json.dumps(rec) + "\n")

    if warnings:
        log_path = os.path.join(wd, "ingestion_log.json")
        log_data = {}
        if os.path.exists(log_path):
            try:
                with open(log_path, encoding="utf-8") as lf:
                    log_data = json.load(lf)
            except (OSError, json.JSONDecodeError) as exc:
                logger.warning("Failed reading %s during inbox import: %s", log_path, exc)
                warnings.append(f"Previous ingestion_log.json unreadable ({exc}); rebuilt inbox_import entry")
                log_data = {}
        log_data["inbox_import"] = {
            "source_path": os.path.abspath(inbox_path),
            "imported_count": len(imported),
            "extracted_pdfs": extracted_pdfs,
            "human_warnings": warnings,
        }
        with open(log_path, "w", encoding="utf-8") as f:
            json.dump(log_data, f, indent=1)

    return {
        "imported": len(imported),
        "skipped_duplicates": skipped_dupes,
        "extracted_pdfs": extracted_pdfs,
        "warnings": warnings,
        "records": imported,
    }
