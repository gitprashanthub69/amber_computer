"""Robust spreadsheet ingestion at read_table: CSV/XLSX loading, header mapping (deterministic +
optional LLM fallback), date normalization, fuzzy vendor matching, blank/duplicate cleanup, and logging."""
import csv
import datetime as dt
import difflib
import json
import os
import re
import xml.etree.ElementTree as ET
import zipfile
from . import config

try:
    import openpyxl
except ImportError:
    openpyxl = None

CANONICAL_HEADERS = {
    "submittals": [
        "submittal_id", "package", "spec_section", "vendor", "vendor_email", "due_date", "status",
        "activity_id", "review_days", "lead_time_days", "eta", "notes",
        "revision", "date_submitted", "date_returned", "reviewer", "contact_name", "vendor_phone",
    ],
    "schedule": ["activity_id", "activity", "needed_on_site", "float_days", "critical"],
    "purchase_orders": ["po_id", "line", "item", "vendor", "qty_ordered", "uom", "needed_on_site", "po_date"],
    "deliveries": ["delivery_id", "po_id", "line", "qty_received", "date", "signed_by", "note"],
    "specs": ["spec_id", "package_id", "spec_section", "requirement", "required_value", "mandatory", "field", "rule"],
    "quotes": [
        "quote_id", "package_id", "submittal_id", "vendor", "vendor_email", "price_usd", "quoted_lead_days",
        "short_circuit_kaic", "enclosure", "main_bus", "trip_unit", "witness_test_docs", "spec_values", "exclusions",
    ],
    "history": ["order_id", "vendor", "category", "promised_days", "actual_days", "completed_date", "notes"],
}

DATE_FIELDS = frozenset({
    "due_date", "eta", "date_submitted", "date_returned", "needed_on_site", "po_date", "date", "completed_date",
})

CANONICAL_VENDORS = [
    "Voltera Switchgear Co.",
    "Northwind Cooling",
    "Ironpeak Power",
    "Halcyon Power Systems",
    "Calder Airflow",
    "Brightline Fire Systems",
    "Meridian Busway",
    "Kestrel Controls",
]

HEADER_SYNONYMS = {
    "sub_id": "submittal_id", "submittal": "submittal_id", "submittal_no": "submittal_id", "submittal_number": "submittal_id",
    "equip": "package", "equipment": "package", "equipment_package": "package", "pkg_name": "package", "package_name": "package",
    "spec": "spec_section", "csi": "spec_section", "csi_section": "spec_section", "spec_sec": "spec_section",
    "supplier": "vendor", "vendor_name": "vendor", "manufacturer": "vendor", "subcontractor": "vendor", "company": "vendor",
    "email": "vendor_email", "supplier_email": "vendor_email", "contact_email": "vendor_email", "mail": "vendor_email",
    "due": "due_date", "submittal_due": "due_date", "due_on": "due_date", "target_date": "due_date",
    "submittal_status": "status", "review_status": "status", "state": "status", "current_status": "status",
    "act_id": "activity_id", "sched_id": "activity_id", "task_id": "activity_id", "schedule_activity": "activity_id",
    "review_time": "review_days", "review_dur": "review_days", "eng_review_days": "review_days",
    "lead_time": "lead_time_days", "lead_days": "lead_time_days", "fab_lead_days": "lead_time_days", "mfg_lead_days": "lead_time_days",
    "vendor_eta": "eta", "promised_date": "eta", "expected_date": "eta", "est_return": "eta",
    "remarks": "notes", "comments": "notes", "comment": "notes", "note_text": "notes",
    "rev": "revision", "rev_no": "revision",
    "submitted_date": "date_submitted", "returned_date": "date_returned", "phone": "vendor_phone",
    # schedule
    "activity_name": "activity", "task_name": "activity", "work_item": "activity",
    "need_date": "needed_on_site", "onsite_date": "needed_on_site", "required_on_site": "needed_on_site", "ros_date": "needed_on_site",
    "delivery_due": "needed_on_site", "due_on_site": "needed_on_site",
    "float": "float_days", "total_float": "float_days", "activity_float": "float_days", "baseline_float": "float_days",
    "crit": "critical", "is_critical": "critical", "critical_path": "critical",
    # POs & deliveries
    "po": "po_id", "po_no": "po_id", "po_number": "po_id", "order_no": "po_id", "po_ref": "po_id",
    "line_no": "line", "line_num": "line", "po_line": "line", "item_line": "line",
    "description": "item", "material": "item", "part": "item", "line_item": "item",
    "ordered": "qty_ordered", "order_qty": "qty_ordered", "qty_ord": "qty_ordered", "quantity_ordered": "qty_ordered",
    "unit": "uom", "unit_of_measure": "uom",
    "order_date": "po_date", "issued_date": "po_date",
    "del_id": "delivery_id", "receipt_id": "delivery_id", "grn": "delivery_id", "ticket_no": "delivery_id",
    "received": "qty_received", "rcvd_qty": "qty_received", "delivered_qty": "qty_received", "qty_rcvd": "qty_received",
    "delivery_date": "date", "rcvd_date": "date", "receipt_date": "date",
    "receiver": "signed_by", "device_id": "signed_by", "signed": "signed_by",
    "note": "note", "damage_note": "note", "condition": "note",
    # specs & quotes & history
    "spec_code": "spec_id", "pkg_id": "package_id", "pkg": "package_id",
    "req": "requirement", "req_value": "required_value", "target": "required_value", "is_mandatory": "mandatory",
    "quote_no": "quote_id", "bid_id": "quote_id", "price": "price_usd", "bid_usd": "price_usd", "total_usd": "price_usd",
    "quoted_lead": "quoted_lead_days", "lead_time_quoted": "quoted_lead_days",
    "kaic": "short_circuit_kaic", "withstand": "short_circuit_kaic",
    "witness": "witness_test_docs", "witness_test": "witness_test_docs", "exclusions_notes": "exclusions",
    "promised": "promised_days", "actual": "actual_days", "done_date": "completed_date",
}

ABBREV_MAP = {
    "swgr": "switchgear",
    "sys": "systems",
    "ctrl": "controls",
    "ctrls": "controls",
    "pwr": "power",
    "mfg": "manufacturing",
    "equip": "equipment",
    "co": "",
    "inc": "",
    "llc": "",
    "corp": "",
    "ltd": "",
}

BLANK_TOKENS = frozenset({"", "n/a", "na", "none", "null", "-", "--", "tbd"})


def _norm_header(h: str) -> str:
    return re.sub(r"[^a-z0-9]+", "_", (h or "").strip().lower()).strip("_")


def normalize_date(val, default_year: int | None = None) -> str:
    """Normalize ISO, DD/MM/YY, MM/DD/YYYY, '5-Dec', and Excel serial dates into YYYY-MM-DD."""
    s = str(val or "").strip()
    if s.lower() in BLANK_TOKENS:
        return ""
    year = default_year or config.START.year

    # Exact ISO
    if re.match(r"^\d{4}-\d{2}-\d{2}$", s):
        return dt.date.fromisoformat(s).isoformat()

    # Numeric Excel serial date (Windows 1900 epoch)
    if re.match(r"^\d{5}(?:\.0+)?$", s):
        days = int(float(s))
        if 30000 <= days <= 70000:
            return (dt.date(1899, 12, 30) + dt.timedelta(days=days)).isoformat()

    # YYYY/MM/DD
    m_ymd = re.match(r"^(\d{4})/(\d{1,2})/(\d{1,2})$", s)
    if m_ymd:
        return dt.date(int(m_ymd.group(1)), int(m_ymd.group(2)), int(m_ymd.group(3))).isoformat()

    # DD/MM/YY(YY) or DD-MM-YY(YY)
    m_dmy = re.match(r"^(\d{1,2})[/-](\d{1,2})[/-](\d{2,4})$", s)
    if m_dmy:
        a, b, y = int(m_dmy.group(1)), int(m_dmy.group(2)), int(m_dmy.group(3))
        if y < 100:
            y += 2000
        # Default DD/MM when ambiguous or a > 12; flip cleanly if b > 12
        day, mon = (b, a) if b > 12 and a <= 12 else (a, b)
        return dt.date(y, mon, day).isoformat()

    # "5-Dec", "05-Dec-2026", "5 Dec 26", "Dec 5, 2026"
    s_clean = s.replace(",", " ")
    for fmt in ("%d-%b-%Y", "%d-%b-%y", "%d %b %Y", "%d %b %y", "%b %d %Y", "%b %d %y"):
        try:
            parsed = dt.datetime.strptime(s_clean, fmt).date()
            return parsed.isoformat()
        except ValueError:
            pass
    for fmt in ("%d-%b", "%d %b", "%b %d"):
        try:
            parsed = dt.datetime.strptime(f"{s_clean} {year}", f"{fmt} %Y").date()
            return parsed.isoformat()
        except ValueError:
            pass

    return s


def _expand_vendor_tokens(name: str) -> list[str]:
    words = re.findall(r"[a-z0-9]+", (name or "").lower())
    out = []
    for w in words:
        repl = ABBREV_MAP.get(w, w)
        if repl:
            out.append(repl)
    return out


def normalize_vendor(raw_name: str, candidates: list[str] | None = None) -> tuple[str, float, str]:
    """Fuzzy-match vendor strings ('VOLTERA SWGR Co.' -> 'Voltera Switchgear Co.') with confidence."""
    s = " ".join((raw_name or "").strip().split())
    if s.lower() in BLANK_TOKENS:
        return "", 1.0, "blank"
    pool = candidates or CANONICAL_VENDORS
    for c in pool:
        if s.lower() == c.lower():
            return c, 1.0, "exact"

    raw_toks = _expand_vendor_tokens(s)
    raw_joined = " ".join(raw_toks)
    best_name, best_score = s, 0.0
    for c in pool:
        c_toks = _expand_vendor_tokens(c)
        c_joined = " ".join(c_toks)
        if raw_joined == c_joined and raw_joined:
            return c, 0.96, "abbrev_exact"
        jacc = (len(set(raw_toks) & set(c_toks)) / max(1, len(set(raw_toks) | set(c_toks))))
        seq = difflib.SequenceMatcher(None, raw_joined, c_joined).ratio()
        prefix = 0.92 if (raw_toks and c_toks and all(any(ct.startswith(rt) for ct in c_toks) for rt in raw_toks)) else 0.0
        score = max(prefix, 0.55 * seq + 0.45 * jacc)
        if score > best_score:
            best_score, best_name = score, c
    if best_score >= 0.72:
        return best_name, round(best_score, 2), "fuzzy"
    return s, round(best_score, 2), "unmatched"


def map_headers(raw_headers: list[str], table_name: str, llm_mapper=None) -> tuple[dict[str, str], list[dict], list[str]]:
    """Map raw column names to canonical table headers via exact match, synonyms, then optional LLM fallback."""
    canon = set(CANONICAL_HEADERS.get(table_name, []))
    mapping = {}
    logs = []
    unmapped = []
    used_canon = set()

    for raw in raw_headers:
        nr = _norm_header(raw)
        if raw in canon and raw not in used_canon:
            mapping[raw] = raw
            used_canon.add(raw)
            logs.append({"raw": raw, "canonical": raw, "confidence": 1.0, "method": "exact"})
        elif nr in canon and nr not in used_canon:
            mapping[raw] = nr
            used_canon.add(nr)
            logs.append({"raw": raw, "canonical": nr, "confidence": 0.98, "method": "normalized_exact"})
        elif nr in HEADER_SYNONYMS and HEADER_SYNONYMS[nr] in canon and HEADER_SYNONYMS[nr] not in used_canon:
            target = HEADER_SYNONYMS[nr]
            mapping[raw] = target
            used_canon.add(target)
            logs.append({"raw": raw, "canonical": target, "confidence": 0.95, "method": "synonym"})
        else:
            unmapped.append(raw)

    if unmapped and llm_mapper is not None:
        missing = [c for c in CANONICAL_HEADERS.get(table_name, []) if c not in used_canon]
        if missing:
            try:
                suggestions = llm_mapper(unmapped, missing, table_name) or {}
            except Exception:
                suggestions = {}
            still = []
            for raw in unmapped:
                cand = suggestions.get(raw)
                if cand in missing and cand not in used_canon:
                    mapping[raw] = cand
                    used_canon.add(cand)
                    logs.append({"raw": raw, "canonical": cand, "confidence": 0.75, "method": "llm_fallback"})
                else:
                    still.append(raw)
            unmapped = still

    for raw in unmapped:
        logs.append({"raw": raw, "canonical": None, "confidence": 0.0, "method": "unmapped"})
    return mapping, logs, unmapped


def _read_xlsx_rows(path: str) -> tuple[list[str], list[list[str]]]:
    if openpyxl is not None:
        try:
            wb = openpyxl.load_workbook(path, read_only=True, data_only=True)
            ws = wb.active
            all_rows = [["" if v is None else str(v) for v in row] for row in ws.iter_rows(values_only=True)]
            wb.close()
            return (all_rows[0], all_rows[1:]) if all_rows else ([], [])
        except Exception:
            pass

    # Pure-stdlib XLSX XML reader fallback (zero extra package dependencies)
    with zipfile.ZipFile(path) as zf:
        shared = []
        if "xl/sharedStrings.xml" in zf.namelist():
            root = ET.fromstring(zf.read("xl/sharedStrings.xml"))
            for si in root.iter():
                if si.tag.endswith("}si") or si.tag == "si":
                    shared.append("".join(t.text or "" for t in si.iter() if t.tag.endswith("}t") or t.tag == "t"))
        sheet_names = sorted(n for n in zf.namelist() if n.startswith("xl/worksheets/sheet") and n.endswith(".xml"))
        if not sheet_names:
            return [], []
        sroot = ET.fromstring(zf.read(sheet_names[0]))

        def _col_idx(ref: str) -> int:
            letters = "".join(ch for ch in ref if ch.isalpha()).upper()
            n = 0
            for ch in letters:
                n = n * 26 + (ord(ch) - 64)
            return max(0, n - 1)

        parsed_rows = []
        for row_el in sroot.iter():
            if not (row_el.tag.endswith("}row") or row_el.tag == "row"):
                continue
            vals = {}
            for c_el in row_el:
                if not (c_el.tag.endswith("}c") or c_el.tag == "c"):
                    continue
                idx = _col_idx(c_el.attrib.get("r", "A"))
                ctype = c_el.attrib.get("t", "")
                val = ""
                for child in c_el:
                    if child.tag.endswith("}v") or child.tag == "v":
                        raw = child.text or ""
                        val = shared[int(raw)] if ctype == "s" and raw.isdigit() else raw
                    elif child.tag.endswith("}is") or child.tag == "is":
                        val = "".join(t.text or "" for t in child.iter() if t.tag.endswith("}t") or t.tag == "t")
                vals[idx] = val
            if vals:
                width = max(vals) + 1
                parsed_rows.append([vals.get(i, "") for i in range(width)])
        return (parsed_rows[0], parsed_rows[1:]) if parsed_rows else ([], [])


def count_table_rows(name: str, work_dir: str) -> int | None:
    """Count total data rows in CSV or XLSX file for verifier bounds checking."""
    csv_p = os.path.join(work_dir, f"{name}.csv")
    if os.path.exists(csv_p):
        with open(csv_p, encoding="utf-8", errors="replace") as f:
            return sum(1 for _ in csv.DictReader(f))
    xlsx_p = os.path.join(work_dir, f"{name}.xlsx")
    if os.path.exists(xlsx_p):
        _, body = _read_xlsx_rows(xlsx_p)
        return len(body)
    return None


def load_table(name: str, work_dir: str | None = None, llm_mapper=None) -> list[dict]:
    """Load CSV or XLSX table with header mapping, date normalization, fuzzy vendor cleanup, and dedup."""
    wd = work_dir or config.work()
    csv_p = os.path.join(wd, f"{name}.csv")
    xlsx_p = os.path.join(wd, f"{name}.xlsx")

    if os.path.exists(csv_p):
        with open(csv_p, encoding="utf-8", errors="replace", newline="") as f:
            raw_rows_list = list(csv.reader(f))
        raw_headers = raw_rows_list[0] if raw_rows_list else []
        body_rows = raw_rows_list[1:] if len(raw_rows_list) > 1 else []
    elif os.path.exists(xlsx_p):
        raw_headers, body_rows = _read_xlsx_rows(xlsx_p)
    else:
        raise FileNotFoundError(f"missing table {name}.csv or {name}.xlsx in {wd}")

    h_map, h_logs, unmapped = map_headers(raw_headers, name, llm_mapper=llm_mapper)
    canon_defaults = CANONICAL_HEADERS.get(name, [])

    out = []
    seen_exact = set()
    vendor_logs = []
    dup_count = 0

    for row_idx, raw_vals in enumerate(body_rows, start=2):
        # Pad/align row values safely
        if not any(str(v or "").strip() for v in raw_vals):
            continue
        rec = {c: "" for c in canon_defaults}
        for col_i, rh in enumerate(raw_headers):
            val = str(raw_vals[col_i] if col_i < len(raw_vals) else "").strip()
            if val.lower() in BLANK_TOKENS:
                val = ""
            canon_col = h_map.get(rh)
            if canon_col:
                rec[canon_col] = val

        for df in DATE_FIELDS:
            if df in rec and rec[df]:
                rec[df] = normalize_date(rec[df])

        if "vendor" in rec and rec["vendor"]:
            raw_v = rec["vendor"]
            v_norm, v_conf, v_meth = normalize_vendor(raw_v)
            if v_meth not in ("exact", "blank"):
                vendor_logs.append({"row": row_idx, "raw": raw_v, "matched": v_norm, "confidence": v_conf, "method": v_meth})
            if v_conf >= 0.72:
                rec["vendor"] = v_norm

        sig = tuple((k, rec[k]) for k in sorted(rec))
        if sig in seen_exact:
            dup_count += 1
            continue
        seen_exact.add(sig)
        rec["_row"] = row_idx
        out.append(rec)

    # Persist non-trivial mapping/fuzzy/unmapped events cleanly for audit & needs_human
    non_exact = [l for l in h_logs if l["method"] not in ("exact", "normalized_exact")]
    if non_exact or vendor_logs or dup_count:
        _record_ingest_event(wd, name, h_logs=non_exact, unmapped=unmapped, vendor_logs=vendor_logs, dup_count=dup_count)

    return out


def _record_ingest_event(work_dir: str, table: str, h_logs: list, unmapped: list, vendor_logs: list, dup_count: int):
    path = os.path.join(work_dir, "ingestion_log.json")
    data = {}
    if os.path.exists(path):
        try:
            with open(path, encoding="utf-8") as f:
                data = json.load(f)
        except Exception:
            data = {}
    data[table] = {
        "header_mappings": h_logs,
        "unmapped_columns": unmapped,
        "vendor_matches": vendor_logs[:30],
        "duplicates_removed": dup_count,
    }
    with open(path, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=1)


def get_human_warnings(work_dir: str | None = None) -> list[str]:
    """Return human-attention alerts for unmapped columns or low-confidence vendor/header matches."""
    wd = work_dir or config.work()
    path = os.path.join(wd, "ingestion_log.json")
    if not os.path.exists(path):
        return []
    try:
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
    except Exception:
        return []
    alerts = []
    for table, info in sorted(data.items()):
        for col in info.get("unmapped_columns") or []:
            alerts.append(f"Ingestion: unmapped column {col!r} in {table}; verify manually")
        for vm in info.get("vendor_matches") or []:
            if vm.get("confidence", 1.0) < 0.75:
                alerts.append(
                    f"Ingestion: low-confidence vendor match {vm.get('raw')!r} -> {vm.get('matched')!r} "
                    f"in {table} row {vm.get('row')} (conf {vm.get('confidence')})"
                )
    return alerts
