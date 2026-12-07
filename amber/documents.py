"""Deterministic multi-page PDF reader, technical-spec signal extractor, and minimal PDF generator."""
import logging
import os
import re
import zlib
from . import config, ingest, security

logger = logging.getLogger(__name__)

try:
    from pypdf import PdfReader
    from pypdf.errors import PyPdfError
except ImportError:  # pragma: no cover - surfaced explicitly if pypdf missing
    PdfReader = None
    PyPdfError = None

PDF_PARSE_ERRORS = (
    *((PyPdfError,) if isinstance(PyPdfError, type) else ()),
    OSError,
    ValueError,
    TypeError,
    AttributeError,
    KeyError,
    IndexError,
    RuntimeError,
    zlib.error,
    UnicodeDecodeError,
)


_KAIC_RE = re.compile(r"\b(\d+(?:\.\d+)?)\s*kAIC\b", re.I)
_NEMA_RE = re.compile(r"\bNEMA\s+[A-Z0-9]+(?:\s+(?:indoor|outdoor|weatherproof))?\b", re.I)
_PRICE_RE = re.compile(r"\$\s*([0-9][0-9,]*(?:\.\d{1,2})?)\b")
_LEAD_RE = re.compile(r"\b(\d+)\s*(?:calendar\s+|business\s+|working\s+)?days?(?:\s+lead(?:\s+time)?)?\b", re.I)
_BUS_RE = re.compile(r"\b\d{3,5}\s*A\s+(?:copper|aluminum)\b", re.I)
_RATING_RE = re.compile(r"\b\d+(?:\.\d+)?\s*(?:kVA|kW|tons?|dBA|kW/ton|min)\b", re.I)
_ID_RE = re.compile(r"\b(?:Q-\d+|SUB-\d+|PO-\d+|SPEC-\d+|ACT-\d+|D-\d+)\b", re.I)
_DATE_RE = re.compile(r"\b\d{4}-\d{2}-\d{2}\b")
_EXCLUSION_LINE_RE = re.compile(
    r"\b(?:exclu\w+|clarif\w+|omitted|deviation|non[- ]?complian\w+|exception|pending|missing|note:|witness\s+test)\b",
    re.I,
)
_WITNESS_MISSING_RE = re.compile(
    r"\bwitness\s+test\b[^.\n]{0,40}\b(?:omitted|excluded|not\s+included|missing|pending)\b",
    re.I,
)
_WITNESS_INCLUDED_RE = re.compile(
    r"\bwitness\s+test\b[^.\n]{0,40}\b(?:included|provided|attached)\b",
    re.I,
)


def _pdf_escape(text: str) -> str:
    ascii_txt = "".join(ch if 32 <= ord(ch) <= 126 else " " for ch in str(text))
    return ascii_txt.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")


def write_pdf(path: str, pages: list[list[str]], title: str = "", metadata: dict | None = None) -> str:
    """Write a minimal valid multi-page searchable PDF without external writer dependencies."""
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    if not pages:
        pages = [[title or "(empty document)"]]

    objects: list[bytes] = []

    def add_obj(body: str | bytes) -> int:
        raw = body.encode("latin-1", "replace") if isinstance(body, str) else body
        objects.append(raw)
        return len(objects)

    catalog_id = add_obj("")
    pages_id = add_obj("")
    font_reg_id = add_obj("<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>")
    font_bold_id = add_obj("<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica-Bold >>")

    page_ids = []
    total_pages = len(pages)
    for page_idx, lines in enumerate(pages, 1):
        stream_cmds = ["BT"]
        y = 750
        hdr = f"{title}  |  Page {page_idx} of {total_pages}" if title else f"Page {page_idx} of {total_pages}"
        stream_cmds.append(f"/F2 11 Tf 1 0 0 1 54 {y} Tm ({_pdf_escape(hdr)}) Tj")
        y -= 22
        for line in lines:
            if y < 54:
                break
            txt = str(line)
            if not txt.strip():
                y -= 10
                continue
            is_heading = txt.isupper() or txt.endswith(":")
            font = "/F2 10 Tf" if is_heading else "/F1 9.5 Tf"
            # Wrap long lines cleanly so PDF text extraction stays exact per line
            words = txt.split(" ")
            wrapped = []
            cur = ""
            for w in words:
                cand = f"{cur} {w}".strip() if cur else w
                if len(cand) <= 88:
                    cur = cand
                else:
                    if cur:
                        wrapped.append(cur)
                    cur = w
            if cur:
                wrapped.append(cur)
            for chunk in wrapped or [""]:
                if y < 54:
                    break
                stream_cmds.append(f"{font} 1 0 0 1 54 {y} Tm ({_pdf_escape(chunk)}) Tj")
                y -= 14
        stream_cmds.append("ET")
        stream_bytes = "\n".join(stream_cmds).encode("latin-1", "replace")
        content_id = add_obj(b"<< /Length " + str(len(stream_bytes)).encode() + b" >>\nstream\n" + stream_bytes + b"\nendstream")
        pid = add_obj(
            f"<< /Type /Page /Parent {pages_id} 0 R /MediaBox [0 0 612 792] "
            f"/Resources << /Font << /F1 {font_reg_id} 0 R /F2 {font_bold_id} 0 R >> >> "
            f"/Contents {content_id} 0 R >>"
        )
        page_ids.append(pid)

    info_id = None
    if metadata:
        info_entries = " ".join(f"/{k} ({_pdf_escape(v)})" for k, v in metadata.items() if v)
        if info_entries:
            info_id = add_obj(f"<< {info_entries} >>")

    kids = " ".join(f"{pid} 0 R" for pid in page_ids)
    objects[catalog_id - 1] = f"<< /Type /Catalog /Pages {pages_id} 0 R >>".encode("latin-1")
    objects[pages_id - 1] = f"<< /Type /Pages /Kids [{kids}] /Count {len(page_ids)} >>".encode("latin-1")

    chunks = [b"%PDF-1.4\n%\xe2\xe3\xcf\xd3\n"]
    offsets = [0]
    cur_pos = len(chunks[0])
    for idx, body in enumerate(objects, 1):
        entry = f"{idx} 0 obj\n".encode("latin-1") + body + b"\nendobj\n"
        offsets.append(cur_pos)
        chunks.append(entry)
        cur_pos += len(entry)
    xref_pos = cur_pos
    xref_lines = [f"xref\n0 {len(objects) + 1}\n0000000000 65535 f \n".encode("latin-1")]
    for off in offsets[1:]:
        xref_lines.append(f"{off:010d} 00000 n \n".encode("latin-1"))
    info_ref = f" /Info {info_id} 0 R" if info_id else ""
    trailer = (
        f"trailer\n<< /Size {len(objects) + 1} /Root {catalog_id} 0 R{info_ref} >>\n"
        f"startxref\n{xref_pos}\n%%EOF\n"
    ).encode("latin-1")
    with open(path, "wb") as f:
        f.writelines(chunks)
        f.writelines(xref_lines)
        f.write(trailer)
    return path


def _safe_abs_work(work_dir: str | None = None) -> str:
    from . import config
    return os.path.abspath(work_dir or config.work())


def resolve_document_path(filename: str, work_dir: str | None = None) -> str | None:
    """Resolve a workspace document cleanly without allowing path traversal outside work_dir."""
    if not filename or not isinstance(filename, str):
        return None
    raw = filename.strip().replace("\\", "/")
    if not raw or os.path.isabs(raw) or ".." in raw.split("/"):
        return None
    wd = _safe_abs_work(work_dir)
    candidates = [
        os.path.abspath(os.path.join(wd, raw)),
        os.path.abspath(os.path.join(wd, "documents", os.path.basename(raw))),
    ]
    for cand in candidates:
        if (cand == wd or cand.startswith(wd + os.sep)) and os.path.isfile(cand):
            return cand
    # Match basename anywhere under work_dir/documents or work_dir
    target_low = os.path.basename(raw).lower()
    for base_dir in (os.path.join(wd, "documents"), wd):
        if not os.path.isdir(base_dir):
            continue
        for entry in sorted(os.listdir(base_dir)):
            full = os.path.abspath(os.path.join(base_dir, entry))
            if os.path.isfile(full) and entry.lower() == target_low and full.startswith(wd + os.sep):
                return full
    return None


_HIDDEN_STREAM_RE = re.compile(
    r"(?:\b1(?:\.0+)?\s+1(?:\.0+)?\s+1(?:\.0+)?\s+rg\b|\b1(?:\.0+)?\s+g\b|\b3\s+Tr\b|/F\d+\s+[01](?:\.\d+)?\s+Tf)"
)


def _read_pdf_pages_and_info_detailed(path: str) -> tuple[list[str], dict[str, str], list[bool], dict[int, str]]:
    if PdfReader is None:
        raise RuntimeError("pypdf is required to parse PDF documents (pip install pypdf)")
    bname = os.path.basename(path)
    reader = PdfReader(path)
    pages = []
    hidden_flags = []
    page_errors: dict[int, str] = {}
    for pnum, p in enumerate(reader.pages, 1):
        try:
            pages.append(p.extract_text() or "")
        except PDF_PARSE_ERRORS as exc:
            logger.warning("Failed extracting text from %s page %d: %s", bname, pnum, exc)
            page_errors[pnum] = f"page extract error ({type(exc).__name__}): {exc}"
            pages.append("")
        is_hidden = False
        try:
            contents = p.get_contents()
            raw_stream = contents.get_data().decode("latin-1", "replace") if contents is not None else ""
            if raw_stream and _HIDDEN_STREAM_RE.search(raw_stream):
                is_hidden = True
        except PDF_PARSE_ERRORS as exc:
            logger.warning("Failed inspecting PDF content stream in %s page %d: %s", bname, pnum, exc)
            page_errors.setdefault(pnum, f"content stream error ({type(exc).__name__}): {exc}")
        hidden_flags.append(is_hidden)
    meta_out: dict[str, str] = {}
    try:
        meta = reader.metadata or {}
        for k, v in dict(meta).items():
            if v:
                meta_out[str(k).lstrip("/")] = str(v)
    except PDF_PARSE_ERRORS as exc:
        logger.warning("Failed reading PDF metadata in %s: %s", bname, exc)
        page_errors[0] = f"metadata error ({type(exc).__name__}): {exc}"
    return pages, meta_out, hidden_flags, page_errors


def _read_pdf_pages_and_info(path: str) -> tuple[list[str], dict[str, str], list[bool]]:
    pages, meta_out, hidden_flags, _ = _read_pdf_pages_and_info_detailed(path)
    return pages, meta_out, hidden_flags


def _read_pdf_pages(path: str) -> list[str]:
    pages, _, _ = _read_pdf_pages_and_info(path)
    return pages


def discover_documents(work_dir: str | None = None) -> list[dict]:
    """List readable documents (.pdf, .txt, .md) inside workspace and workspace/documents."""
    wd = _safe_abs_work(work_dir)
    if not os.path.isdir(wd):
        return []
    seen = set()
    docs = []
    search_roots = [os.path.join(wd, "documents"), wd]
    for root in search_roots:
        if not os.path.isdir(root):
            continue
        for fn in sorted(os.listdir(root)):
            full = os.path.abspath(os.path.join(root, fn))
            if not os.path.isfile(full) or full in seen:
                continue
            ext = os.path.splitext(fn)[1].lower()
            if ext not in (".pdf", ".txt", ".md"):
                continue
            seen.add(full)
            rel = os.path.relpath(full, wd).replace("\\", "/")
            page_count = 1
            doc_error = ""
            page_errors: list[str] = []
            if ext == ".pdf":
                try:
                    pages, _, _, perrs = _read_pdf_pages_and_info_detailed(full)
                    page_count = len(pages)
                    page_errors = [f"page {p}: {msg}" if p > 0 else msg for p, msg in sorted(perrs.items())]
                except PDF_PARSE_ERRORS as exc:
                    logger.warning("Failed parsing PDF %s during document discovery: %s", fn, exc)
                    page_count = 0
                    doc_error = f"{type(exc).__name__}: {exc}"
            entry = {
                "filename": fn,
                "rel_path": rel,
                "format": ext.lstrip("."),
                "pages": page_count,
                "bytes": os.path.getsize(full),
            }
            if doc_error:
                entry["error"] = doc_error
            if page_errors:
                entry["page_errors"] = page_errors
            docs.append(entry)
    docs.sort(key=lambda d: d["filename"].lower())
    return docs


_NEGATED_CLAUSE_RE = re.compile(
    r"\b(?:excluded|instead\s+of|required(?:\s+min(?:imum)?)?|mandatory(?:\s+min(?:imum)?)?|not\s+included|omitted)\b",
    re.I,
)


def _first_match_ignoring_negated(
    lines: list[str], rx: re.Pattern, labeled_prefixes: tuple[str, ...] = (), with_line: bool = False
) -> str | tuple[str, str]:
    """Find best match across labeled lines first, then non-negated prose lines."""
    for ln in lines:
        low = ln.lower().lstrip("-* ")
        if labeled_prefixes and any(low.startswith(p) for p in labeled_prefixes):
            after = ln.split(":", 1)[1] if ":" in ln else ln
            if not _NEGATED_CLAUSE_RE.search(after):
                m = rx.search(after)
                if m:
                    val = m.group(0).strip()
                    return (val, ln) if with_line else val
    for ln in lines:
        for m in rx.finditer(ln):
            # Look at the 35 chars preceding the match for negation ("excluded ...", "instead of ...")
            pre = ln[max(0, m.start() - 35):m.start()]
            if not _NEGATED_CLAUSE_RE.search(pre):
                val = m.group(0).strip()
                return (val, ln) if with_line else val
    return ("", "") if with_line else ""


def extract_technical_signals(text: str, source: str = "") -> dict:
    """Deterministically extract procurement ratings, specs, prices, lead times, and verbatim evidence spans."""
    txt = str(text or "")
    lines = [ln.strip() for ln in txt.splitlines() if ln.strip()]
    kaics = [f"{m.group(1)} kAIC" for m in _KAIC_RE.finditer(txt)]
    nemas = list(dict.fromkeys(m.group(0).strip() for m in _NEMA_RE.finditer(txt)))
    prices = [int(m.group(1).replace(",", "").split(".")[0]) for m in _PRICE_RE.finditer(txt)]
    leads = [int(m.group(1)) for m in _LEAD_RE.finditer(txt)]
    buses = list(dict.fromkeys(m.group(0).strip() for m in _BUS_RE.finditer(txt)))
    ratings = list(dict.fromkeys(m.group(0).strip() for m in _RATING_RE.finditer(txt)))
    ids = list(dict.fromkeys(m.group(0).upper() for m in _ID_RE.finditer(txt)))
    dates = list(dict.fromkeys(_DATE_RE.findall(txt)))
    exclusions = [ln for ln in lines if _EXCLUSION_LINE_RE.search(ln)][:10]

    best_kaic, kaic_ln = _first_match_ignoring_negated(
        lines, _KAIC_RE, ("short-circuit", "short circuit", "kaic", "interrupting"), with_line=True
    )
    if best_kaic:
        m_k = _KAIC_RE.search(best_kaic)
        best_kaic = f"{m_k.group(1)} kAIC" if m_k else best_kaic
    best_nema, nema_ln = _first_match_ignoring_negated(lines, _NEMA_RE, ("enclosure", "nema"), with_line=True)
    best_bus, bus_ln = _first_match_ignoring_negated(lines, _BUS_RE, ("main bus", "bus"), with_line=True)

    witness_docs, witness_ln = "", ""
    for ln in lines:
        if _WITNESS_MISSING_RE.search(ln):
            witness_docs, witness_ln = "Missing", ln
            break
    if not witness_docs:
        for ln in lines:
            if _WITNESS_INCLUDED_RE.search(ln):
                witness_docs, witness_ln = "Included", ln
                break
    if not witness_docs:
        if _WITNESS_MISSING_RE.search(txt):
            witness_docs = "Missing"
        elif _WITNESS_INCLUDED_RE.search(txt):
            witness_docs = "Included"

    trip_unit, trip_ln = "", ""
    for ln in lines:
        if "trip unit" in ln.lower() and not re.search(r"\b(?:omitted|missing|none|not provided)\b", ln, re.I):
            after = ln.split(":", 1)[-1].strip() if ":" in ln else ln
            if after and len(after) <= 80:
                trip_unit, trip_ln = after, ln
                break

    best_lead, lead_ln = None, ""
    for ln in lines:
        if any(k in ln.lower() for k in ("lead time", "manufacturing lead", "quoted as", "delivery lead")):
            m_ld = _LEAD_RE.search(ln)
            if m_ld:
                best_lead, lead_ln = int(m_ld.group(1)), ln
                break
    if best_lead is None and leads:
        best_lead = leads[0]
        for ln in lines:
            if _LEAD_RE.search(ln):
                lead_ln = ln
                break

    price_ln = ""
    if prices:
        for ln in lines:
            if _PRICE_RE.search(ln):
                price_ln = ln
                break

    spans: dict[str, dict] = {}
    if best_kaic and kaic_ln:
        spans["short_circuit_kaic"] = {"field": "short_circuit_kaic", "value": best_kaic, "source": source, "text": kaic_ln}
    if best_nema and nema_ln:
        spans["enclosure"] = {"field": "enclosure", "value": best_nema, "source": source, "text": nema_ln}
    if best_bus and bus_ln:
        spans["main_bus"] = {"field": "main_bus", "value": best_bus, "source": source, "text": bus_ln}
    if trip_unit and trip_ln:
        spans["trip_unit"] = {"field": "trip_unit", "value": trip_unit, "source": source, "text": trip_ln}
    if witness_docs and witness_ln:
        spans["witness_test_docs"] = {"field": "witness_test_docs", "value": witness_docs, "source": source, "text": witness_ln}
    if prices and price_ln:
        spans["price_usd"] = {"field": "price_usd", "value": str(prices[0]), "source": source, "text": price_ln}
    if best_lead is not None and lead_ln:
        spans["quoted_lead_days"] = {"field": "quoted_lead_days", "value": str(best_lead), "source": source, "text": lead_ln}
    for idx_ex, ex_ln in enumerate(exclusions[:3], 1):
        spans[f"exclusion_{idx_ex}"] = {"field": f"exclusion_{idx_ex}", "value": ex_ln, "source": source, "text": ex_ln}

    return {
        "kaic_ratings": list(dict.fromkeys(([best_kaic] if best_kaic else []) + kaics)),
        "enclosures": list(dict.fromkeys(([best_nema] if best_nema else []) + nemas)),
        "prices_usd": list(dict.fromkeys(prices)),
        "lead_times_days": list(dict.fromkeys(([best_lead] if best_lead is not None else []) + leads)),
        "main_bus_ratings": list(dict.fromkeys(([best_bus] if best_bus else []) + buses)),
        "ratings": ratings,
        "referenced_ids": ids,
        "dates": dates,
        "witness_test_docs": witness_docs,
        "trip_unit": trip_unit,
        "exclusion_lines": exclusions,
        "evidence_spans": spans,
    }


def get_pdf_page_text(filename: str, page: int, work_dir: str | None = None) -> tuple[bool, str, int]:
    """Return (exists_and_in_bounds, page_text, total_pages) for a PDF citation."""
    path = resolve_document_path(filename, work_dir)
    if not path:
        return False, f"cited PDF file does not exist: {filename}", 0
    if not path.lower().endswith(".pdf"):
        return False, f"cited file is not a PDF: {filename}", 0
    try:
        pages, _, _, page_errors = _read_pdf_pages_and_info_detailed(path)
    except PDF_PARSE_ERRORS as exc:
        logger.warning("Failed parsing PDF %s: %s", filename, exc)
        return False, f"failed to parse PDF {filename}: {exc}", 0
    total = len(pages)
    if page < 1 or page > total:
        return False, f"cited page {page} out of bounds for {os.path.basename(path)} (valid 1..{total})", total
    if page in page_errors:
        return False, f"corrupt PDF page {page} in {os.path.basename(path)}: {page_errors[page]}", total
    return True, pages[page - 1], total


def _scan_document_pages_and_meta(
    bname: str,
    ext: str,
    raw_pages: list[str],
    pdf_meta: dict[str, str],
    hidden_flags: list[bool],
    page_nums: list[int] | None = None,
) -> tuple[list[dict], list[str], dict[int, list[str]]]:
    """Run prompt-injection detection over PDF metadata, hidden streams, and selected pages."""
    alerts: list[dict] = []
    meta_hits = security.detect_prompt_injection("\n".join(f"{k}: {v}" for k, v in pdf_meta.items())) if pdf_meta else []
    if meta_hits:
        alerts.append({"document": bname, "page": 0, "source": f"{bname}:metadata", "matches": meta_hits})
    selected = list(page_nums) if page_nums is not None else list(range(1, len(raw_pages) + 1))
    per_page_hits: dict[int, list[str]] = {}
    for pnum in selected:
        txt = raw_pages[pnum - 1]
        cite = f"{bname}:page {pnum}" if ext == ".pdf" else bname
        hits = security.detect_prompt_injection(txt)
        if hidden_flags[pnum - 1] and hits and "pdf_hidden_text" not in hits:
            hits.append("pdf_hidden_text")
        if hits:
            per_page_hits[pnum] = hits
            alerts.append({"document": bname, "page": pnum, "source": cite, "matches": hits})
    return alerts, meta_hits, per_page_hits


def scan_document_for_injections(filename: str, work_dir: str | None = None) -> dict:
    """Scan all pages and metadata of a PDF or text document for prompt-injection payloads."""
    path = resolve_document_path(filename, work_dir)
    if not path:
        return {"alerts": [], "sources": [], "errors": []}
    bname = os.path.basename(path)
    ext = os.path.splitext(bname)[1].lower()
    pdf_meta: dict[str, str] = {}
    page_errors: dict[int, str] = {}
    if ext == ".pdf":
        raw_pages, pdf_meta, hidden_flags, page_errors = _read_pdf_pages_and_info_detailed(path)
    else:
        with open(path, encoding="utf-8", errors="replace") as f:
            raw_pages = [f.read()]
        hidden_flags = [False]
    alerts, _, _ = _scan_document_pages_and_meta(bname, ext, raw_pages, pdf_meta, hidden_flags)
    valid_sources = [a["source"] for a in alerts if ext == ".pdf" and a.get("page", 0) > 0]
    errors = [
        f"{bname}:page {p}: {msg}" if p > 0 else f"{bname}:metadata: {msg}"
        for p, msg in sorted(page_errors.items())
    ]
    return {"alerts": alerts, "sources": list(dict.fromkeys(valid_sources)), "errors": errors}


def read_document(filename: str, page: int = 0, query: str = "", work_dir: str | None = None) -> dict:
    """Read a workspace PDF or text document page-by-page with injection checks and technical extraction."""
    path = resolve_document_path(filename, work_dir)
    if not path:
        avail = [d["filename"] for d in discover_documents(work_dir)]
        raise FileNotFoundError(f"document {filename!r} not found in workspace (available: {avail})")

    bname = os.path.basename(path)
    ext = os.path.splitext(bname)[1].lower()
    pdf_meta: dict[str, str] = {}
    hidden_flags: list[bool] = []
    page_errors: dict[int, str] = {}
    if ext == ".pdf":
        raw_pages, pdf_meta, hidden_flags, page_errors = _read_pdf_pages_and_info_detailed(path)
    else:
        with open(path, encoding="utf-8", errors="replace") as f:
            raw_pages = [f.read()]
        hidden_flags = [False]
    total_pages = len(raw_pages)

    if page and (page < 1 or page > total_pages):
        raise ValueError(f"page {page} out of range for {bname} (valid 1..{total_pages})")

    q_low = (query or "").strip().lower()
    if page:
        selected = [page]
    elif q_low:
        matched = [i for i, txt in enumerate(raw_pages, 1) if q_low in txt.lower()]
        selected = matched or list(range(1, min(total_pages, 5) + 1))
    else:
        selected = list(range(1, min(total_pages, 10) + 1))

    alerts, meta_hits, per_page_hits = _scan_document_pages_and_meta(
        bname, ext, raw_pages, pdf_meta, hidden_flags, page_nums=selected,
    )
    page_records = []
    sources = []
    for pnum in selected:
        txt = raw_pages[pnum - 1]
        cite = f"{bname}:page {pnum}" if ext == ".pdf" else bname
        sources.append(cite)
        rec = {
            "page": pnum,
            "source": cite,
            "text": txt,
            "extracted": extract_technical_signals(txt, source=cite),
            "injection_warnings": per_page_hits.get(pnum, []),
        }
        if pnum in page_errors:
            rec["error"] = page_errors[pnum]
        page_records.append(rec)

    err_list = [
        f"{bname}:page {p}: {msg}" if p > 0 else f"{bname}:metadata: {msg}"
        for p, msg in sorted(page_errors.items())
    ]
    return {
        "filename": bname,
        "total_pages": total_pages,
        "returned_pages": selected,
        "pages": page_records,
        "metadata_injection_warnings": meta_hits,
        "injection_alerts": alerts,
        "page_errors": err_list,
        "sources": sources,
    }


def extract_quote_specs_from_pdfs(work_dir: str | None = None) -> dict[str, dict]:
    """Scan workspace quote PDFs and index deterministic spec values + citations by quote_id / vendor."""
    wd = work_dir or config.work()
    by_qid: dict[str, dict] = {}
    for doc in discover_documents(work_dir):
        if doc["format"] != "pdf":
            continue
        bname = doc["filename"]
        if doc.get("error"):
            ingest.record_human_warning(wd, "pdf_extract", f"PDF extract error in {bname}: {doc['error']}")
            continue
        try:
            res = read_document(bname, work_dir=work_dir)
        except PDF_PARSE_ERRORS as exc:
            logger.warning("Failed extracting quote PDF %s: %s", bname, exc)
            ingest.record_human_warning(wd, "pdf_extract", f"PDF extract error in {bname}: {type(exc).__name__}: {exc}")
            continue
        for perr in res.get("page_errors") or []:
            ingest.record_human_warning(wd, "pdf_extract", f"PDF page extract error: {perr}")
        doc_ids = set()
        agg = {
            "short_circuit_kaic": "",
            "enclosure": "",
            "main_bus": "",
            "trip_unit": "",
            "witness_test_docs": "",
            "price_usd": None,
            "quoted_lead_days": None,
            "exclusions": [],
            "sources": [],
            "source_by_field": {},
            "evidence_spans": {},
        }
        for pg in res["pages"]:
            ext = pg["extracted"]
            cite = pg["source"]
            pg_spans = ext.get("evidence_spans") or {}
            doc_ids.update(ext["referenced_ids"])
            if ext["kaic_ratings"] and not agg["short_circuit_kaic"]:
                agg["short_circuit_kaic"] = ext["kaic_ratings"][0]
                agg["source_by_field"]["short_circuit_kaic"] = cite
                if "short_circuit_kaic" in pg_spans:
                    agg["evidence_spans"]["short_circuit_kaic"] = pg_spans["short_circuit_kaic"]
            if ext["enclosures"] and not agg["enclosure"]:
                agg["enclosure"] = ext["enclosures"][0]
                agg["source_by_field"]["enclosure"] = cite
                if "enclosure" in pg_spans:
                    agg["evidence_spans"]["enclosure"] = pg_spans["enclosure"]
            if ext["main_bus_ratings"] and not agg["main_bus"]:
                agg["main_bus"] = ext["main_bus_ratings"][0]
                agg["source_by_field"]["main_bus"] = cite
                if "main_bus" in pg_spans:
                    agg["evidence_spans"]["main_bus"] = pg_spans["main_bus"]
            if ext["trip_unit"] and not agg["trip_unit"]:
                agg["trip_unit"] = ext["trip_unit"]
                agg["source_by_field"]["trip_unit"] = cite
                if "trip_unit" in pg_spans:
                    agg["evidence_spans"]["trip_unit"] = pg_spans["trip_unit"]
            if ext["witness_test_docs"] and not agg["witness_test_docs"]:
                agg["witness_test_docs"] = ext["witness_test_docs"]
                agg["source_by_field"]["witness_test_docs"] = cite
                if "witness_test_docs" in pg_spans:
                    agg["evidence_spans"]["witness_test_docs"] = pg_spans["witness_test_docs"]
            if ext["prices_usd"] and agg["price_usd"] is None:
                agg["price_usd"] = ext["prices_usd"][0]
                agg["source_by_field"]["price_usd"] = cite
                if "price_usd" in pg_spans:
                    agg["evidence_spans"]["price_usd"] = pg_spans["price_usd"]
            if ext["lead_times_days"] and agg["quoted_lead_days"] is None:
                agg["quoted_lead_days"] = ext["lead_times_days"][0]
                agg["source_by_field"]["quoted_lead_days"] = cite
                if "quoted_lead_days" in pg_spans:
                    agg["evidence_spans"]["quoted_lead_days"] = pg_spans["quoted_lead_days"]
            agg["exclusions"].extend(ext["exclusion_lines"])
            for k, sp in pg_spans.items():
                if k.startswith("exclusion_") and k not in agg["evidence_spans"]:
                    agg["evidence_spans"][k] = sp
            if cite not in agg["sources"]:
                agg["sources"].append(cite)

        qids = [i for i in doc_ids if i.startswith("Q-")]
        fn_q = re.search(r"\b(Q-\d+)\b", bname, re.I)
        if fn_q and fn_q.group(1).upper() not in qids:
            qids.insert(0, fn_q.group(1).upper())
        for qid in qids:
            by_qid[qid] = agg
    return by_qid


def _unpack_quote(q):
    if isinstance(q, dict):
        return (
            q.get("quote_id", ""), q.get("package_id", ""), q.get("submittal_id", ""),
            q.get("vendor", ""), q.get("vendor_email", ""), q.get("price_usd", 0),
            q.get("quoted_lead_days", 0), q.get("short_circuit_kaic", ""),
            q.get("enclosure", ""), q.get("main_bus", ""), q.get("trip_unit", ""),
            q.get("witness_test_docs", ""), q.get("exclusions", ""),
        )
    if len(q) >= 14:
        qid, pkg_id, sid, vendor, vemail, price, lead_d, kaic, enc, bus, trip, wt, _sv, excl = q[:14]
        return qid, pkg_id, sid, vendor, vemail, price, lead_d, kaic, enc, bus, trip, wt, excl
    return tuple(list(q) + [""] * (13 - len(q)))[:13]


def _unpack_sub(s):
    if isinstance(s, dict):
        return (
            s.get("submittal_id", ""), s.get("package", ""), s.get("spec_section", ""),
            s.get("vendor", ""), s.get("vendor_email", ""), s.get("due_date", ""),
            s.get("status", ""), s.get("activity_id", ""), s.get("review_days", ""),
            s.get("lead_time_days", ""),
        )
    return s[:10]


def _unpack_po(p):
    if isinstance(p, dict):
        return (
            p.get("po_id", ""), p.get("line", ""), p.get("item", ""),
            p.get("vendor", ""), p.get("qty_ordered", 0), p.get("uom", "ea"),
            p.get("needed_on_site", ""), p.get("po_date", ""),
        )
    return p[:8]


def generate_project_documents(
    dest: str,
    sub_rows: list | None = None,
    quote_rows: list | None = None,
    po_rows: list | None = None,
) -> list[str]:
    """Generate clean, deterministic multi-page synthetic PDF documents inside dest/documents/."""
    doc_dir = os.path.join(dest, "documents")
    os.makedirs(doc_dir, exist_ok=True)
    written = []

    for q in (quote_rows or [])[:3]:
        qid, pkg_id, sid, vendor, vemail, price, lead_d, kaic, enc, bus, trip, wt, excl = _unpack_quote(q)
        slug = re.sub(r"[^A-Za-z0-9]+", "_", vendor).strip("_")
        fname = f"{qid}_{slug}_Quote.pdf"
        fpath = os.path.join(doc_dir, fname)
        p1 = [
            f"VENDOR COMMERCIAL PROPOSAL  --  {vendor}",
            f"Quote Reference: {qid}  |  Package: {pkg_id}  |  Linked Submittal: {sid}",
            f"Vendor Contact: {vemail}",
            "",
            "1. COMMERCIAL SUMMARY",
            f"Total Lump-Sum Bid Price: ${int(price):,}",
            f"Quoted Manufacturing Lead Time: {int(lead_d)} calendar days after approved submittal",
            "Bid Validity: 45 days from proposal issue date",
            "Commercial Terms: Ex-Works Factory; freight coordinated with Project Alpha receiving",
            "",
            "2. SCOPE SUMMARY",
            f"Proposal covers {pkg_id} engineered equipment package for Project Alpha data-center build.",
            "Please review Page 2 for mandatory technical ratings, clarifications, and exclusions.",
        ]
        p2 = [
            f"TECHNICAL COMPLIANCE & CLARIFICATIONS  --  {qid} ({vendor})",
            f"Package Reference: {pkg_id}  |  Quote ID: {qid}",
            "",
            "3. QUOTED TECHNICAL RATINGS",
            f"- Short-Circuit Withstand Rating: {kaic or 'Not stated in bid package'}",
            f"- Enclosure Rating: {enc or 'Not stated in bid package'}",
            f"- Main Bus Rating: {bus or 'Not stated in bid package'}",
            f"- Breaker Trip Unit: {trip or 'Omitted from submission'}",
            f"- Factory Witness Test & Curves: {wt or 'Missing'}",
            "",
            "4. CLARIFICATIONS & EXCLUSIONS",
            f"Note: {excl or 'None'}",
            f"Standard warranty 24 months from startup. Lead time quoted as {int(lead_d)} days.",
        ]
        write_pdf(fpath, [p1, p2], title=f"{qid} Commercial & Technical Quote")
        written.append(fpath)

    # Submittal package PDF for primary switchgear package
    if sub_rows:
        sid, pkg, spec, vendor, vemail, due, st, aid, rv, ld = _unpack_sub(sub_rows[0])
        slug = re.sub(r"[^A-Za-z0-9]+", "_", vendor).strip("_")
        fpath = os.path.join(doc_dir, f"{sid}_{slug}_Submittal.pdf")
        p1 = [
            f"ENGINEERING SUBMITTAL COVER SHEET  --  {sid}",
            f"Equipment Package: {pkg}  |  CSI Spec Section: {spec}",
            f"Supplier: {vendor} ({vemail})",
            f"Contract Due Date: {due}  |  Current Status: {st}  |  Schedule Activity: {aid}",
            "",
            "REVIEW PARAMETERS",
            f"Engineer Review Window: {rv} calendar days",
            f"Baseline Fabrication Lead Time: {ld or 'Pending'} calendar days",
        ]
        p2 = [
            f"SUBMITTAL CUT-SHEET REQUIREMENTS  --  {sid} ({spec})",
            "Applicable Project Specification Reference: PKG-SG480 Section 26 13 00",
            "- Mandatory Minimum Short-Circuit Withstand: >= 65 kAIC",
            "- Mandatory Enclosure Type: NEMA 3R outdoor",
            "- Mandatory Main Bus: 4000 A copper",
            "- Mandatory Factory Witness Test & Time-Current Curves: Included",
        ]
        write_pdf(fpath, [p1, p2], title=f"{sid} Engineering Submittal Package")
        written.append(fpath)

    # Delivery packing slip PDF for first shortage PO
    if po_rows:
        unpacked_pos = [_unpack_po(p) for p in po_rows]
        po0 = unpacked_pos[0]
        po_id = po0[0]
        fpath = os.path.join(doc_dir, f"Packing_Slip_{po_id}.pdf")
        rel_lines = [p for p in unpacked_pos if p[0] == po_id]
        p1 = [
            f"JOBSITE RECEIVING & PACKING SLIP  --  {po_id}",
            f"Vendor: {po0[3]}  |  PO Issue Date: {po0[7]}",
            "",
            "LINE ITEMS AUTHORIZED ON PURCHASE ORDER",
        ] + [
            f"- {p[0]} line {p[1]}: {p[2]} | Ordered {p[4]} {p[5]} | Needed {p[6]}"
            for p in rel_lines
        ] + [
            "",
            "Field Note: Refer to receiving log for signed unit counts and backorder exceptions.",
        ]
        write_pdf(fpath, [p1], title=f"Packing Slip {po_id}")
        written.append(fpath)

    return written
