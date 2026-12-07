"""Robust spreadsheet ingestion at read_table: CSV/XLSX loading, header mapping (deterministic +
optional LLM fallback), date normalization, fuzzy vendor matching, blank/duplicate cleanup, and logging."""
import csv
import datetime as dt
import difflib
import json
import logging
import os
import re
import xml.etree.ElementTree as ET
import zipfile
from . import config

logger = logging.getLogger(__name__)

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
    "schedule": [
        "activity_id", "activity", "needed_on_site", "float_days", "critical",
        "early_finish", "late_finish", "early_start", "late_start",
    ],
    "purchase_orders": ["po_id", "line", "item", "vendor", "qty_ordered", "uom", "needed_on_site", "po_date"],
    "deliveries": ["delivery_id", "po_id", "line", "qty_received", "uom", "date", "signed_by", "note"],
    "specs": ["spec_id", "package_id", "spec_section", "requirement", "required_value", "mandatory", "field", "rule"],
    "quotes": [
        "quote_id", "package_id", "submittal_id", "vendor", "vendor_email", "price_usd", "quoted_lead_days",
        "short_circuit_kaic", "enclosure", "main_bus", "trip_unit", "witness_test_docs", "spec_values", "exclusions",
    ],
    "history": ["order_id", "vendor", "category", "promised_days", "actual_days", "completed_date", "notes"],
}

DATE_FIELDS = frozenset({
    "due_date", "eta", "date_submitted", "date_returned", "needed_on_site", "po_date", "date", "completed_date",
    "early_finish", "late_finish", "early_start", "late_start",
})

PRIMARY_KEY_FIELDS = {
    "submittals": "submittal_id",
    "schedule": "activity_id",
    "purchase_orders": "po_id",
    "deliveries": "delivery_id",
    "specs": "spec_id",
    "quotes": "quote_id",
    "history": "order_id",
}

CLOSED_SUBMITTAL_STATUSES = frozenset({"received", "approved", "a", "closed"})

UOM_ALIASES = {
    "ea": "ea", "each": "ea", "pc": "ea", "pcs": "ea", "piece": "ea", "pieces": "ea", "unit": "ea", "units": "ea",
    "box": "box", "boxes": "box", "bx": "box",
    "lot": "lot", "lots": "lot",
    "set": "set", "sets": "set",
    "ft": "ft", "foot": "ft", "feet": "ft",
    "m": "m", "meter": "m", "meters": "m",
}

SHEET_SYNONYMS = {
    "submittals": {"submittals", "submittal", "submittal_log", "submittal_register"},
    "schedule": {"schedule", "master_schedule", "cpm", "activities"},
    "purchase_orders": {"purchase_orders", "po", "pos", "po_log", "purchase_order_log", "orders"},
    "deliveries": {"deliveries", "delivery", "site_deliveries", "receipts", "receiving", "grn"},
    "specs": {"specs", "specifications"},
    "quotes": {"quotes", "bids"},
    "history": {"history", "lead_history"},
}

TABLE_HEADER_SYNONYMS = {
    "submittals": {
        "sub_no": "submittal_id",
        "sub_num": "submittal_id",
        "description": "package",
        "date_req_d": "due_date",
        "date_reqd": "due_date",
        "date_required": "due_date",
        "req_date": "due_date",
        "date_rec_d": "date_returned",
        "date_recd": "date_returned",
        "received_date": "date_returned",
        "status_a_b_c_d": "status",
        "status_code": "status",
        "fab_lead": "lead_time_days",
        "lead_time": "lead_time_days",
        "lead_days": "lead_time_days",
    },
    "schedule": {
        "ef": "early_finish",
        "lf": "late_finish",
        "es": "early_start",
        "ls": "late_start",
        "activity_description": "activity",
    },
    "purchase_orders": {
        "qty": "qty_ordered",
        "ln": "line",
        "line_num": "line",
    },
    "deliveries": {
        "qty": "qty_received",
        "qty_rec_d": "qty_received",
        "qty_recd": "qty_received",
        "rec_date": "date",
        "ticket_id": "delivery_id",
        "remarks": "note",
        "ln": "line",
    },
}

_SUMMARY_ROW_RE = re.compile(r"^(?:total|subtotal|grand\s+total|notes?|legend|summary|[-=*_]{2,}|\*+)", re.I)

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


def is_closed_submittal_status(val: str) -> bool:
    """Return True if a submittal status represents an approved/closed submittal (canonical or A/B)."""
    s = re.sub(r"\s+", " ", (val or "").strip().lower())
    return s in CLOSED_SUBMITTAL_STATUSES


def normalize_uom(val: str) -> str:
    """Normalize common unit-of-measure tokens (EA, ea., pcs -> ea) without inventing conversions."""
    s = re.sub(r"[^a-z0-9]+", "", (val or "").strip().lower())
    if not s:
        return ""
    return UOM_ALIASES.get(s, s)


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
    """Map raw column names to canonical table headers via exact match, table/global synonyms, then optional LLM fallback."""
    canon = set(CANONICAL_HEADERS.get(table_name, []))
    table_syn = TABLE_HEADER_SYNONYMS.get(table_name, {})
    mapping = {}
    logs = []
    unmapped = []
    used_canon = set()

    for raw in raw_headers:
        nr = _norm_header(raw)
        stripped_parens = _norm_header(re.sub(r"\([^)]*\)", "", raw or ""))
        if raw in canon and raw not in used_canon:
            mapping[raw] = raw
            used_canon.add(raw)
            logs.append({"raw": raw, "canonical": raw, "confidence": 1.0, "method": "exact"})
        elif nr in canon and nr not in used_canon:
            mapping[raw] = nr
            used_canon.add(nr)
            logs.append({"raw": raw, "canonical": nr, "confidence": 0.98, "method": "normalized_exact"})
        elif nr in table_syn and table_syn[nr] in canon and table_syn[nr] not in used_canon:
            target = table_syn[nr]
            mapping[raw] = target
            used_canon.add(target)
            logs.append({"raw": raw, "canonical": target, "confidence": 0.95, "method": "table_synonym"})
        elif nr in HEADER_SYNONYMS and HEADER_SYNONYMS[nr] in canon and HEADER_SYNONYMS[nr] not in used_canon:
            target = HEADER_SYNONYMS[nr]
            mapping[raw] = target
            used_canon.add(target)
            logs.append({"raw": raw, "canonical": target, "confidence": 0.95, "method": "synonym"})
        elif stripped_parens and stripped_parens in canon and stripped_parens not in used_canon:
            mapping[raw] = stripped_parens
            used_canon.add(stripped_parens)
            logs.append({"raw": raw, "canonical": stripped_parens, "confidence": 0.92, "method": "paren_stripped"})
        elif stripped_parens and (stripped_parens in table_syn or stripped_parens in HEADER_SYNONYMS):
            target = table_syn.get(stripped_parens) or HEADER_SYNONYMS.get(stripped_parens)
            if target in canon and target not in used_canon:
                mapping[raw] = target
                used_canon.add(target)
                logs.append({"raw": raw, "canonical": target, "confidence": 0.9, "method": "paren_synonym"})
            else:
                unmapped.append(raw)
        else:
            unmapped.append(raw)

    if unmapped and llm_mapper is not None:
        missing = [c for c in CANONICAL_HEADERS.get(table_name, []) if c not in used_canon]
        if missing:
            try:
                suggestions = llm_mapper(unmapped, missing, table_name) or {}
            except Exception as exc:
                logger.warning("Optional LLM header mapper failed for table %s: %s", table_name, exc)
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


def _list_xlsx_sheets(path: str) -> list[str]:
    if openpyxl is not None:
        try:
            wb = openpyxl.load_workbook(path, read_only=True, data_only=True)
            names = list(wb.sheetnames)
            wb.close()
            return names
        except (OSError, ValueError, KeyError, TypeError, AttributeError, zipfile.BadZipFile) as exc:
            logger.warning("openpyxl failed listing sheets in %s (%s); trying stdlib XML fallback", path, exc)
    try:
        with zipfile.ZipFile(path) as zf:
            if "xl/workbook.xml" in zf.namelist():
                root = ET.fromstring(zf.read("xl/workbook.xml"))
                names = [el.attrib.get("name", "") for el in root.iter()
                         if (el.tag.endswith("}sheet") or el.tag == "sheet") and el.attrib.get("name")]
                if names:
                    return names
    except (OSError, zipfile.BadZipFile, ET.ParseError, KeyError, ValueError) as exc:
        logger.error("Failed listing XLSX sheets from %s: %s", path, exc)
        wd = os.path.dirname(os.path.abspath(path))
        if os.path.isdir(wd):
            record_human_warning(
                wd,
                f"xlsx:{os.path.basename(path)}",
                f"Ingestion: failed reading workbook sheets from {os.path.basename(path)} ({type(exc).__name__}: {exc})",
            )
    return []


def _resolve_xlsx_sheet_xml(zf: zipfile.ZipFile, sheet_name: str | None) -> str | None:
    sheet_paths = sorted(n for n in zf.namelist() if n.startswith("xl/worksheets/sheet") and n.endswith(".xml"))
    if not sheet_paths:
        return None
    if not sheet_name or "xl/workbook.xml" not in zf.namelist():
        return sheet_paths[0]
    try:
        wb_root = ET.fromstring(zf.read("xl/workbook.xml"))
        rel_map = {}
        if "xl/_rels/workbook.xml.rels" in zf.namelist():
            rels_root = ET.fromstring(zf.read("xl/_rels/workbook.xml.rels"))
            for rel in rels_root.iter():
                rid = rel.attrib.get("Id")
                tgt = rel.attrib.get("Target", "")
                if rid and tgt:
                    tgt = tgt.lstrip("/")
                    if not tgt.startswith("xl/"):
                        tgt = f"xl/{tgt}"
                    rel_map[rid] = tgt
        for el in wb_root.iter():
            if (el.tag.endswith("}sheet") or el.tag == "sheet") and el.attrib.get("name") == sheet_name:
                rid = next((v for k, v in el.attrib.items() if k == "r:id" or k.endswith("}id")), "")
                if rid in rel_map and rel_map[rid] in zf.namelist():
                    return rel_map[rid]
    except (zipfile.BadZipFile, ET.ParseError, KeyError, OSError) as exc:
        logger.warning("Failed resolving worksheet XML for %r (%s); using first sheet", sheet_name, exc)
    return sheet_paths[0]


def _cell_str(v) -> str:
    if v is None:
        return ""
    if isinstance(v, dt.datetime):
        return v.date().isoformat()
    if isinstance(v, dt.date):
        return v.isoformat()
    return str(v)


def _read_xlsx_rows(path: str, sheet_name: str | None = None) -> tuple[list[str], list[list[str]]]:
    if openpyxl is not None:
        try:
            wb = openpyxl.load_workbook(path, read_only=True, data_only=True)
            ws = wb[sheet_name] if (sheet_name and sheet_name in wb.sheetnames) else wb.active
            all_rows = [[_cell_str(v) for v in row] for row in ws.iter_rows(values_only=True)]
            wb.close()
            return (all_rows[0], all_rows[1:]) if all_rows else ([], [])
        except (OSError, ValueError, KeyError, TypeError, AttributeError, zipfile.BadZipFile) as exc:
            logger.warning("openpyxl failed reading %s (%s); trying stdlib XML fallback", path, exc)

    # Pure-stdlib XLSX XML reader fallback (zero extra package dependencies)
    with zipfile.ZipFile(path) as zf:
        shared = []
        if "xl/sharedStrings.xml" in zf.namelist():
            root = ET.fromstring(zf.read("xl/sharedStrings.xml"))
            for si in root.iter():
                if si.tag.endswith("}si") or si.tag == "si":
                    shared.append("".join(t.text or "" for t in si.iter() if t.tag.endswith("}t") or t.tag == "t"))
        target_xml = _resolve_xlsx_sheet_xml(zf, sheet_name)
        if not target_xml:
            return [], []
        sroot = ET.fromstring(zf.read(target_xml))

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


def find_table_source(name: str, work_dir: str | None = None) -> tuple[str, str, str | None] | None:
    """Resolve CSV, single-sheet XLSX, or matching sheet inside any multi-sheet XLSX in work_dir."""
    wd = work_dir or config.work()
    if not os.path.isdir(wd):
        return None
    csv_p = os.path.join(wd, f"{name}.csv")
    if os.path.exists(csv_p):
        return ("csv", csv_p, None)
    aliases = SHEET_SYNONYMS.get(name, {_norm_header(name)})
    xlsx_p = os.path.join(wd, f"{name}.xlsx")
    if os.path.exists(xlsx_p):
        sheets = _list_xlsx_sheets(xlsx_p)
        matched = next((s for s in sheets if _norm_header(s) in aliases), None)
        return ("xlsx", xlsx_p, matched)
    for fname in sorted(os.listdir(wd)):
        if fname.lower().endswith(".xlsx"):
            fpath = os.path.join(wd, fname)
            for s in _list_xlsx_sheets(fpath):
                if _norm_header(s) in aliases:
                    return ("xlsx", fpath, s)
    return None


def has_table(name: str, work_dir: str | None = None) -> bool:
    """Return True if a logical table exists as CSV or XLSX (including multi-sheet workbooks)."""
    return find_table_source(name, work_dir) is not None


def table_filename(name: str, work_dir: str | None = None) -> str:
    """Return actual workspace filename backing a logical table (e.g. 'submittals.csv' or 'procurement_log.xlsx')."""
    src = find_table_source(name, work_dir)
    return os.path.basename(src[1]) if src else f"{name}.csv"


def count_table_rows(name: str, work_dir: str) -> int | None:
    """Count total data rows in CSV or XLSX file/sheet for verifier bounds checking."""
    stem, ext = os.path.splitext(name)
    if ext.lower() == ".csv":
        name = stem
    elif ext.lower() == ".xlsx":
        xlsx_direct = os.path.join(work_dir, name)
        if os.path.exists(xlsx_direct):
            sheets = _list_xlsx_sheets(xlsx_direct) or [None]
            return max((len(_read_xlsx_rows(xlsx_direct, s)[1]) for s in sheets), default=0)
        name = stem

    csv_p = os.path.join(work_dir, f"{name}.csv")
    if os.path.exists(csv_p):
        with open(csv_p, encoding="utf-8", errors="replace", newline="") as f:
            total = sum(1 for _ in csv.reader(f))
        return max(0, total - 1)
    xlsx_p = os.path.join(work_dir, f"{name}.xlsx")
    if os.path.exists(xlsx_p):
        sheets = _list_xlsx_sheets(xlsx_p) or [None]
        return max((len(_read_xlsx_rows(xlsx_p, s)[1]) for s in sheets), default=0)
    src = find_table_source(name, work_dir)
    if src and src[0] == "xlsx":
        _, body = _read_xlsx_rows(src[1], src[2])
        return len(body)
    return None


_SLASH_DATE_RE = re.compile(r"^(\d{1,2})[/-](\d{1,2})[/-](\d{2,4})$")


def load_table(name: str, work_dir: str | None = None, llm_mapper=None) -> list[dict]:
    """Load CSV or XLSX table with header mapping, date/unit normalization, continuation cleanup, and audit logging."""
    wd = work_dir or config.work()
    src = find_table_source(name, wd)
    if src is None:
        raise FileNotFoundError(f"missing table {name}.csv or {name}.xlsx in {wd}")
    kind, src_path, sheet_name = src
    if kind == "csv":
        with open(src_path, encoding="utf-8", errors="replace", newline="") as f:
            raw_rows_list = list(csv.reader(f))
        raw_headers = raw_rows_list[0] if raw_rows_list else []
        body_rows = raw_rows_list[1:] if len(raw_rows_list) > 1 else []
    else:
        raw_headers, body_rows = _read_xlsx_rows(src_path, sheet_name=sheet_name)

    h_map, h_logs, unmapped = map_headers(raw_headers, name, llm_mapper=llm_mapper)
    canon_defaults = CANONICAL_HEADERS.get(name, [])
    pk_field = PRIMARY_KEY_FIELDS.get(name, "")

    out = []
    seen_exact = set()
    vendor_logs = []
    dup_count = 0
    skipped_notes = 0
    merged_continuations = 0
    invalid_dates = []
    ambig_slash_cells = []
    saw_dmy = False
    saw_mdy = False
    derived_float_rows = []
    missing_key_rows = []

    for row_idx, raw_vals in enumerate(body_rows, start=2):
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

        # Filter divider/notes/totals rows cleanly (even when columns are shuffled)
        pk_val = rec.get(pk_field, "") if pk_field else ""
        first_txt = next((str(v or "").strip() for v in raw_vals if str(v or "").strip()), "")
        non_empty_cnt = sum(1 for v in raw_vals if str(v or "").strip())
        if (pk_val and _SUMMARY_ROW_RE.match(pk_val)) or (not pk_val and _SUMMARY_ROW_RE.match(first_txt)) or (_SUMMARY_ROW_RE.match(first_txt) and non_empty_cnt <= 2):
            skipped_notes += 1
            continue

        # Handle merged-cell style continuation rows (blank PK following an entity row)
        if pk_field and not pk_val:
            cont_text = " ".join(
                str(rec.get(k) or "").strip()
                for k in ("package", "item", "activity", "notes", "note")
                if str(rec.get(k) or "").strip()
            )
            has_struct_vals = any(
                str(rec.get(k) or "").strip()
                for k in ("due_date", "status", "needed_on_site", "qty_ordered", "qty_received", "line")
            )
            if out and cont_text and not has_struct_vals:
                target_field = "notes" if "notes" in out[-1] else ("note" if "note" in out[-1] else None)
                if target_field:
                    prev_txt = out[-1].get(target_field, "")
                    out[-1][target_field] = (f"{prev_txt} | {cont_text}" if prev_txt else cont_text)
                merged_continuations += 1
                continue
            missing_key_rows.append(row_idx)
            continue

        for df in DATE_FIELDS:
            if df in rec and rec[df]:
                raw_d = rec[df]
                msl = _SLASH_DATE_RE.match(raw_d)
                if msl:
                    a, b = int(msl.group(1)), int(msl.group(2))
                    if a > 12 and b <= 12:
                        saw_dmy = True
                    elif b > 12 and a <= 12:
                        saw_mdy = True
                    elif 1 <= a <= 12 and 1 <= b <= 12:
                        ambig_slash_cells.append({"row": row_idx, "field": df, "raw": raw_d})
                norm_d = normalize_date(raw_d)
                if not re.match(r"^\d{4}-\d{2}-\d{2}$", norm_d):
                    invalid_dates.append({"row": row_idx, "field": df, "raw": raw_d})
                    rec[df] = ""
                else:
                    rec[df] = norm_d

        if "uom" in rec and rec["uom"]:
            rec["uom"] = normalize_uom(rec["uom"])

        if name == "schedule" and not str(rec.get("float_days") or "").strip():
            ef, lf = rec.get("early_finish", ""), rec.get("late_finish", "")
            es, ls = rec.get("early_start", ""), rec.get("late_start", "")
            if ef and lf:
                rec["float_days"] = str((dt.date.fromisoformat(lf) - dt.date.fromisoformat(ef)).days)
                derived_float_rows.append(row_idx)
            elif es and ls:
                rec["float_days"] = str((dt.date.fromisoformat(ls) - dt.date.fromisoformat(es)).days)
                derived_float_rows.append(row_idx)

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

    ambiguous_dates = ambig_slash_cells if (saw_mdy and ambig_slash_cells) else []

    non_exact = [l for l in h_logs if l["method"] not in ("exact", "normalized_exact")]
    if (non_exact or vendor_logs or dup_count or skipped_notes or merged_continuations
            or invalid_dates or ambiguous_dates or derived_float_rows or missing_key_rows or sheet_name):
        _record_ingest_event(
            wd, name, h_logs=non_exact, unmapped=unmapped, vendor_logs=vendor_logs, dup_count=dup_count,
            extra={
                "source_file": os.path.basename(src_path),
                "sheet_name": sheet_name,
                "skipped_note_rows": skipped_notes,
                "merged_continuation_rows": merged_continuations,
                "invalid_dates": invalid_dates[:20],
                "ambiguous_dates": ambiguous_dates[:20],
                "mixed_slash_date_formats": bool(saw_dmy and saw_mdy),
                "derived_float_rows": derived_float_rows[:50],
                "missing_key_rows": missing_key_rows[:20],
            },
        )

    return out


def record_human_warning(work_dir: str, section: str, message: str) -> None:
    """Persist a human-attention ingestion/document/runtime warning into ingestion_log.json."""
    if not work_dir or not message or not os.path.isdir(work_dir):
        return
    path = os.path.join(work_dir, "ingestion_log.json")
    data = {}
    extra_warn = None
    if os.path.exists(path):
        try:
            with open(path, encoding="utf-8") as f:
                data = json.load(f)
        except (OSError, json.JSONDecodeError) as exc:
            logger.warning("Failed reading %s while recording warning: %s", path, exc)
            extra_warn = f"Previous ingestion_log.json unreadable ({exc}); inspect workspace files"
            data = {}
    sec = data.setdefault(section, {})
    hw = sec.setdefault("human_warnings", [])
    if extra_warn and extra_warn not in hw:
        hw.append(extra_warn)
    if message not in hw:
        hw.append(message)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=1)


def _record_ingest_event(work_dir: str, table: str, h_logs: list, unmapped: list, vendor_logs: list, dup_count: int, extra: dict | None = None):
    path = os.path.join(work_dir, "ingestion_log.json")
    data = {}
    corrupt_warn = None
    if os.path.exists(path):
        try:
            with open(path, encoding="utf-8") as f:
                data = json.load(f)
        except (OSError, json.JSONDecodeError) as exc:
            logger.warning("Failed reading %s during ingest log update: %s", path, exc)
            corrupt_warn = f"Previous ingestion_log.json unreadable ({exc}); rebuilt entry for {table}"
            data = {}
    entry = {
        "header_mappings": h_logs,
        "unmapped_columns": unmapped,
        "vendor_matches": vendor_logs[:30],
        "duplicates_removed": dup_count,
    }
    if corrupt_warn:
        entry["human_warnings"] = [corrupt_warn]
    if extra:
        entry.update({k: v for k, v in extra.items() if v})
    data[table] = entry
    with open(path, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=1)


def get_human_warnings(work_dir: str | None = None) -> list[str]:
    """Return human-attention alerts for unmapped columns, ambiguous dates, or low-confidence matches."""
    wd = work_dir or config.work()
    path = os.path.join(wd, "ingestion_log.json")
    if not os.path.exists(path):
        return []
    try:
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
    except (OSError, json.JSONDecodeError) as exc:
        logger.warning("Failed reading %s in get_human_warnings: %s", path, exc)
        return [f"Ingestion log unreadable ({type(exc).__name__}: {exc}); verify workspace files manually"]
    alerts = []
    for table, info in sorted(data.items()):
        for hmsg in info.get("human_warnings") or []:
            if hmsg not in alerts:
                alerts.append(hmsg)
        for col in info.get("unmapped_columns") or []:
            alerts.append(f"Ingestion: unmapped column {col!r} in {table}; verify manually")
        for ad in info.get("ambiguous_dates") or []:
            kind = "mixed DD/MM and MM/DD formats" if info.get("mixed_slash_date_formats") else "MM/DD present in sheet"
            alerts.append(
                f"Ingestion: ambiguous slash date {ad.get('raw')!r} in {table} row {ad.get('row')} ({kind}); confirm month/day order"
            )
        for iv in info.get("invalid_dates") or []:
            alerts.append(
                f"Ingestion: unparseable date {iv.get('raw')!r} in {table} row {iv.get('row')} ({iv.get('field')}); left blank"
            )
        for mr in info.get("missing_key_rows") or []:
            alerts.append(f"Ingestion: row {mr} in {table} missing primary identifier; skipped")
        for vm in info.get("vendor_matches") or []:
            if vm.get("confidence", 1.0) < 0.75:
                alerts.append(
                    f"Ingestion: low-confidence vendor match {vm.get('raw')!r} -> {vm.get('matched')!r} "
                    f"in {table} row {vm.get('row')} (conf {vm.get('confidence')})"
                )
    return alerts
