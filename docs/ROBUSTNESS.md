# Foreign-Data Robustness Study

**Fixture Directory:** [`tests/foreign_data/`](../tests/foreign_data/)  
**Date:** `2026-12-06`  
**Regression Test:** `tests/test_agent.py::test_foreign_data_registers_end_to_end` (`46` total tests passing after fixes)

To test Amber against spreadsheets that do **not** originate from `amber/dataset.py`, we authored three foreign construction registers by hand and ran unchanged jobs (`Chase overdue submittals & flag schedule risks` and `Check site deliveries against POs and flag shortages`):

1. **`tests/foreign_data/submittals.csv`** — Foreign columns (`Sub No.`, `Description`, `Supplier`, `Date Req'd`, `Status (A/B/C/D)`, `Rev`, `Date Rec'd`, `Task ID`, `Review Days`, `Lead Days`, `CSI Section`, `Ball-In-Court`), mixed date formats (`16-Nov-26`, `20/11/2026`, `11/19/2026`, `12/01/2026`, `05-Dec`, Excel serial `46345`, `TBD`), a blank spacer row, a merged-cell style continuation row with blank `Sub No.`, an exact duplicate row (`S-103`), and trailing `TOTAL` / `NOTES:` summary rows.
2. **`tests/foreign_data/procurement_log.xlsx`** — A single multi-sheet XLSX workbook containing `POs` and `Deliveries` sheets with mixed units (`EA`, `ea.`, `pcs`, and an incompatible `BOX` vs `EA` line).
3. **`tests/foreign_data/schedule.csv`** — Non-`ACT-xxx` activity codes (`MEP-SWGR-01`, `HVAC-CHLR-02`, `EL-GEN-03`, `FP-PUMP-04`, `EL-UPS-05`, `EL-ATS-06`) and **no `float_days` column** (`Early Finish` / `Late Finish` supplied on 5 activities; omitted on `EL-ATS-06`).

---

## Observed Baseline Failures (Before Fixes)

| Component | Exact Failure Before Fix | Root Cause |
|---|---|---|
| `submittals.csv` headers | `submittal_id`, `package`, `due_date`, `status`, `date_returned` all read empty `""` | `Sub No.`, `Date Req'd`, `Date Rec'd`, `Status (A/B/C/D)` unmapped; global `"description": "item"` conflicted with submittals `package` |
| `tools.list_late()` | `ValueError: Invalid isoformat string: ''` -> Agent `KeyError: 'items'` | Empty unmapped `due_date` plus trailing blank/note rows crashing `date.fromisoformat()` |
| `procurement_log.xlsx` | `FileNotFoundError: missing table purchase_orders.csv or purchase_orders.xlsx` -> Agent `KeyError: 'items'` | `ingest.load_table` only checked exact `<table_name>.csv/.xlsx` and read only active sheet |
| Mixed units (`EA`, `pcs`, `BOX`) | `deliveries` dropped `uom` (`CANONICAL_HEADERS` lacked `"uom"`) and `delivery_shortfall` ignored unit comparison (`4 BOX` ordered vs `4 EA` delivered silently scored `0` shortage!) | Missing UOM canonicalization and unit compatibility guard |
| `schedule.csv` (no `float_days`) | `ValueError` in `schedule_risk` when reading `float_days=''` | Specialist required literal `float_days` column; did not derive `(LF - EF)` or handle missing float cleanly |
| `update_submittal_log` | Shrinking rewritten CSV shifted physical row numbers, risking verifier bounds errors on earlier row citations | `write_table` rewrote only canonical subset instead of updating CSV cells in-place |

---

## Fixes Applied vs Honest Human Escalations

### Fixed Generically in Code (`amber/ingest.py`, `specialists.py`, `tools.py`, `verifier.py`, `agent.py`, `planner.py`)
- **Table-scoped & parenthetical header mapping:** `TABLE_HEADER_SYNONYMS` maps `"Description"` -> `package` for `submittals` (while keeping `item` for POs), adds `Sub No.`, `Date Req'd`, `Date Rec'd`, `EF`/`LF`/`ES`/`LS`, and strips parenthetical annotations (`"Status (A/B/C/D)"` -> `status`).
- **A/B/C/D closed-status semantics:** `Status = A` (`Approved`), `Received`, and `Closed` are treated as closed; `C` (`Revise & Resubmit`), `D` (`Rejected`), and `B` (`Approved as Noted` — comments still active in Amber's risk model) remain tracked for risk.
- **Spacer, continuation & trailing-note cleanup:** Blank rows, `TOTAL`/`NOTES:` trailing rows, exact duplicates, and merged-cell continuation rows (blank primary key following an entity row) are cleaned/merged without creating empty-ID rows.
- **Multi-sheet XLSX discovery & verification:** `ingest.find_table_source` scans `.xlsx` workbooks by normalized sheet synonyms (`POs`, `Deliveries`), `verifier.verify_citation` validates `.xlsx` row bounds across sheets, and `update_submittal_log` edits CSV cells in-place so physical `_row` citations stay valid.
- **Unit normalization (`EA`/`ea.`/`pcs` -> `ea`):** Reconciles equivalent count units (`PO-9001 line 2`: `12 pcs` vs `8 EA` = `4` short).
- **CPM float derivation when `float_days` is absent:** Computes `(Late Finish - Early Finish).days` (or `(LS - ES)`) deterministically when finish/start pairs exist (`MEP-SWGR-01`: `3d`, `HVAC-CHLR-02`: `10d`, etc.).
- **Post-fix run results on `tests/foreign_data/`:** Job A (`5` chased/queued, `4` schedule risks, `14/14` verifier checks passed, `0` failed) and Job B (`1` shortage `PO-9001 line 2 short by 4`, `2/2` verifier checks passed, `0` failed).

### Intentionally Not Guessed -> Escalated to `needs_human`
1. **Unmapped foreign column (`Ball-In-Court`):** Logged as `unmapped_columns` and escalated (`Ingestion: unmapped column 'Ball-In-Court' in submittals; verify manually`) rather than guessing a meaning.
2. **Mixed slash date ambiguity (`12/01/2026` in file mixing `20/11/2026` and `11/19/2026`):** Logged and flagged (`Ingestion: ambiguous slash date '12/01/2026' in submittals row 10 (mixed DD/MM and MM/DD formats); confirm month/day order`).
3. **Incompatible UOM (`PO-9003 line 1`: `4 box` vs `GRN-504` `4 ea`):** Refuses to invent a box-to-each multiplier; skips shortage arithmetic and emits `uom_mismatch` (`confidence: 0.45`, `needs_human: true`).
4. **Missing float without Early/Late dates (`EL-ATS-06` / `S-106`):** Computes exact `slack_days = -7` vs `ROS Date`, refuses to assume `float_days = 0`, marks `level: "float_unknown"` (`confidence: 0.45`), and asks PM to supply baseline float.

---

## 50-Seed Property / Fuzz Mutator Suite (`tests/test_fuzz_robustness.py`)

- **Date:** `2026-12-06`
- **Command:** `python -m pytest -q tests/test_fuzz_robustness.py`
- **Result:** **`50 / 50` seeded scenarios passed** (`25` randomized multi-file CSV suites + `25` randomized multi-sheet `.xlsx` workbooks; `0` crashes, `0` verifier failures, `0` fabricated citations).

### Mutator Transformations Applied Per Seed (`seed = 0..49`)
- Shuffled column ordering across `submittals`, `schedule`, `purchase_orders`, and `deliveries`.
- Randomized header synonyms (`Sub No.`, `Description`, `Supplier`, `Date Req'd`, `Status (A/B/C/D)`, `ROS Date`, `Qty`, `Qty Rec'd`, `Rec Date`, etc.) and optional unmapped `Ball-In-Court-Notes` columns.
- Mixed date encodings (`YYYY-MM-DD`, `DD/MM/YYYY`, `MM/DD/YYYY`, `DD-Mon-YY`, `Mon DD, YYYY`, Excel serial numbers, and `"TBD"`).
- Random blank spacer rows, exact duplicate rows, section-divider markers (`--- SECTION DIVIDER ... ---`), trailing `TOTAL` rows, vendor name typos/case/suffix mutations, and missing `lead_time_days` / `float_days` / incompatible `BOX` vs `EA` UOM rows (`seed % 3 == 0`).

### Additional Generic Bugs Discovered & Fixed During Fuzzing
1. **`Qty` Header Synonym & Shuffled-Column Section Dividers (`amber/ingest.py`):** Seed `0` surfaced an unmapped `"Qty"` header on `purchase_orders` (`qty_ordered` left blank) plus unskipped `--- SECTION DIVIDER ---` markers after column shuffling. Added `TABLE_HEADER_SYNONYMS` entries for `Qty`, `Qty Rec'd`, `Rec Date`, `Ticket ID`, `Ln`, and generalized `_SUMMARY_ROW_RE` + sparse-row divider checks regardless of column position.
2. **Non-Numeric Quantity Crash Guard (`amber/specialists.py`):** Guarded `qty_ordered` and `qty_received` parsing in `delivery_shortfall` with `_safe_int()`, routing blank/non-numeric quantities into structured `invalid_quantity` anomalies (`confidence: 0.45`, `needs_human: True`) instead of raising `ValueError`.
