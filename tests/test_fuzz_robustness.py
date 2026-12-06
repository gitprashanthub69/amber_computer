"""Seeded 50-scenario property / fuzz mutator suite over CSV/XLSX ingestion, specialists, and Agent."""
import datetime as dt
import os
import random
import openpyxl
import pytest
from amber import dataset, ingest, specialists, state, verifier
from amber.agent import Agent
from amber.planner import OfflinePlanner

HEADER_POOL = {
    "submittals": {
        "submittal_id": ["submittal_id", "Sub No.", "Submittal #", "Doc ID"],
        "package": ["package", "Description", "Package Title", "Equipment"],
        "spec_section": ["spec_section", "CSI Section", "Spec"],
        "vendor": ["vendor", "Supplier", "Vendor Name", "Manufacturer"],
        "vendor_email": ["vendor_email", "Email", "Contact Email"],
        "due_date": ["due_date", "Date Req'd", "Due Dt", "Required Date"],
        "status": ["status", "Status (A/B/C/D)", "Rev Status"],
        "activity_id": ["activity_id", "Task ID", "Sched ID"],
        "review_days": ["review_days", "Review Days"],
        "lead_time_days": ["lead_time_days", "Lead Days", "Fab Lead"],
        "eta": ["eta", "ETA", "Promised Date"],
        "notes": ["notes", "Remarks", "Comments"],
    },
    "schedule": {
        "activity_id": ["activity_id", "Task ID", "Act ID"],
        "activity": ["activity", "Activity Name", "Description"],
        "needed_on_site": ["needed_on_site", "ROS Date", "Needed Date"],
        "float_days": ["float_days", "Total Float", "Float"],
        "critical": ["critical", "Critical Path"],
    },
    "purchase_orders": {
        "po_id": ["po_id", "PO #", "Order No."],
        "line": ["line", "Line #", "Ln"],
        "item": ["item", "Description", "Material"],
        "vendor": ["vendor", "Supplier", "Vendor Name"],
        "qty_ordered": ["qty_ordered", "Qty", "Order Qty"],
        "uom": ["uom", "Unit", "UOM"],
        "needed_on_site": ["needed_on_site", "ROS Date", "Due Date"],
        "po_date": ["po_date", "Order Date"],
    },
    "deliveries": {
        "delivery_id": ["delivery_id", "GRN #", "Ticket ID"],
        "po_id": ["po_id", "PO #", "Order No."],
        "line": ["line", "Line #", "Ln"],
        "qty_received": ["qty_received", "Qty Rec'd", "Received Qty"],
        "uom": ["uom", "Unit", "UOM"],
        "date": ["date", "Rec Date", "Delivery Date"],
        "signed_by": ["signed_by", "Receiver", "Signed By"],
        "note": ["note", "Note", "Remarks"],
    },
}


def _mutate_date(iso_str: str, rng: random.Random, force_ambiguous: bool = False) -> str:
    if not iso_str:
        return ""
    try:
        d = dt.date.fromisoformat(iso_str[:10])
    except ValueError:
        return iso_str
    fmt = rng.choice(["iso", "dmy", "mdy", "dmon", "mon_dd", "excel"])
    if force_ambiguous and d.day <= 12:
        fmt = rng.choice(["dmy", "mdy"])
    if fmt == "iso":
        return d.isoformat()
    if fmt == "dmy":
        return f"{d.day:02d}/{d.month:02d}/{d.year}"
    if fmt == "mdy":
        return f"{d.month:02d}/{d.day:02d}/{d.year}"
    if fmt == "dmon":
        return d.strftime("%d-%b-%y")
    if fmt == "mon_dd":
        return d.strftime("%b %d, %Y")
    # Excel serial date (epoch 1899-12-30)
    return str((d - dt.date(1899, 12, 30)).days)


def _typo_vendor(name: str, rng: random.Random) -> str:
    if len(name) < 5:
        return name
    mode = rng.choice(["swap", "drop_suffix", "case"])
    if mode == "drop_suffix":
        return name.replace(" Co.", "").replace(" Systems", "").strip()
    if mode == "case":
        return name.lower()
    idx = rng.randint(1, len(name) - 3)
    chars = list(name)
    chars[idx], chars[idx + 1] = chars[idx + 1], chars[idx]
    return "".join(chars)


def _mutate_table(table: str, rows: list[dict], cols: list[str], rng: random.Random, inject_invalid: bool):
    mut_rows = []
    for r in rows:
        mr = dict(r)
        for df in ("due_date", "eta", "needed_on_site", "po_date", "date"):
            if df in mr and mr[df]:
                mr[df] = _mutate_date(mr[df], rng)
        if "vendor" in mr and mr["vendor"] and rng.random() < 0.25:
            mr["vendor"] = _typo_vendor(mr["vendor"], rng)
        mut_rows.append(mr)

    # Optionally inject invalid cell on first row to verify clean escalation without crash
    if inject_invalid and mut_rows:
        if table == "submittals":
            mut_rows[0]["lead_time_days"] = ""
            mut_rows[0]["due_date"] = "TBD" if rng.random() < 0.5 else mut_rows[0].get("due_date", "")
        elif table == "schedule":
            mut_rows[0]["float_days"] = ""
        elif table == "deliveries":
            mut_rows[0]["uom"] = "BOX" if str(mut_rows[0].get("uom", "")).lower() != "box" else "EA"

    # Shuffle columns and rename headers to randomized synonyms
    shuf = list(cols)
    rng.shuffle(shuf)
    synonyms = {c: rng.choice(HEADER_POOL[table].get(c, [c])) for c in shuf}
    out_headers = [synonyms[c] for c in shuf]
    has_extra_col = rng.random() < 0.4
    if has_extra_col:
        out_headers.append("Ball-In-Court-Notes")

    out_rows = []
    for i, mr in enumerate(mut_rows):
        row_vals = [mr.get(c, "") for c in shuf] + ([f"rev-{i}"] if has_extra_col else [])
        out_rows.append(row_vals)
        if rng.random() < 0.15:
            out_rows.append([""] * len(out_headers))  # blank spacer
        if i == 1 and rng.random() < 0.35:
            out_rows.append(list(row_vals))  # exact duplicate
    if rng.random() < 0.5:
        out_rows.append(["--- SECTION DIVIDER: END OF REGISTER ---"] + [""] * (len(out_headers) - 1))
    if rng.random() < 0.5:
        out_rows.append(["TOTAL", str(len(mut_rows))] + [""] * max(0, len(out_headers) - 2))
    return out_headers, out_rows


def test_fuzz_50_randomized_messy_csv_and_xlsx_invariants(tmp_path, monkeypatch):
    import csv
    base_dir = tmp_path / "seed_base"
    dataset.build(str(base_dir), seed=0, size="small", messy=False)
    base_tables = {}
    for tbl in ("submittals", "schedule", "purchase_orders", "deliveries"):
        with open(base_dir / f"{tbl}.csv", encoding="utf-8") as f:
            rdr = csv.DictReader(f)
            base_tables[tbl] = (list(rdr.fieldnames or []), list(rdr))

    for seed in range(50):
        rng = random.Random(1000 + seed)
        ws = tmp_path / f"fuzz_{seed:02d}"
        dataset.seed_from_dir(str(base_dir), str(ws))
        use_xlsx = (seed % 2 == 1)
        inject_invalid = (seed % 3 == 0)

        if use_xlsx:
            for tbl in ("submittals", "schedule", "purchase_orders", "deliveries"):
                p_csv = ws / f"{tbl}.csv"
                if p_csv.exists():
                    p_csv.unlink()
            wb = openpyxl.Workbook()
            wb.remove(wb.active)
            sheet_names = {
                "submittals": rng.choice(["Submittals", "Submittal_Register"]),
                "schedule": rng.choice(["Schedule", "Master_Schedule"]),
                "purchase_orders": rng.choice(["Purchase_Orders", "POs"]),
                "deliveries": rng.choice(["Deliveries", "Receiving"]),
            }
            for tbl, (cols, rows) in base_tables.items():
                hdrs, data_rows = _mutate_table(tbl, rows, cols, rng, inject_invalid)
                sh = wb.create_sheet(sheet_names[tbl])
                sh.append(hdrs)
                for row_vals in data_rows:
                    sh.append(row_vals)
            wb.save(ws / "project_registers.xlsx")
        else:
            for tbl, (cols, rows) in base_tables.items():
                hdrs, data_rows = _mutate_table(tbl, rows, cols, rng, inject_invalid)
                with open(ws / f"{tbl}.csv", "w", newline="", encoding="utf-8") as f:
                    w = csv.writer(f)
                    w.writerow(hdrs)
                    w.writerows(data_rows)

        monkeypatch.setenv("AMBER_WORK", str(ws))
        state.init()

        # Specialists and load_table must never crash
        for tbl in ("submittals", "schedule", "purchase_orders", "deliveries"):
            loaded = ingest.load_table(tbl, str(ws))
            assert isinstance(loaded, list)
        sr = specialists.schedule_risk({})
        ds = specialists.delivery_shortfall({})
        assert isinstance(sr["items"], list) and isinstance(ds["items"], list)

        # Agent offline execution on both jobs must pass verifier cleanly with 0 fabricated citations
        ag = Agent(OfflinePlanner)
        ja = ag.start_job("Chase every submittal more than a week late and flag schedule risks")
        rep_a = ag.run_until_settled(ja, lambda p: (True, "ok"))
        assert rep_a["verification"]["failed"] == [], f"seed {seed} Job A failed: {rep_a['verification']['failed']}"

        jb = ag.start_job("Check deliveries against purchase orders and flag shortages")
        rep_b = ag.run(jb)
        assert rep_b["verification"]["failed"] == [], f"seed {seed} Job B failed: {rep_b['verification']['failed']}"

        if inject_invalid:
            all_human = " | ".join(rep_a["needs_human"] + rep_b["needs_human"])
            assert all_human, f"seed {seed} with invalid rows failed to escalate to needs_human"
