# Dataset Provenance & Synthetic Data Specification

> **100% Synthetic Notice:** Every spreadsheet, PDF document, email thread, phone number, vendor, and delivery receipt in Amber Computer is synthetically generated (**Project Alpha**, a fictional data-center build) with fictional `.example` vendor addresses (`submittals@voltera-switchgear.example`, etc.) and fictional receiver IDs (`DEV-02`, `DEV-05`, `DEV-07`). No real customer, subcontractor, proprietary ERP export, or third-party confidential data exists anywhere in the repository.

---

## How Datasets Are Generated

All primary project fixtures are produced by [`amber/dataset.py`](../amber/dataset.py) (`python -m amber.dataset DEST [--seed N] [--size ...] [--messy]`) paired with [`amber/documents.py`](../amber/documents.py).

| Dataset Mode / Directory | How Produced | Scale & Contents | Purpose |
|---|---|---|---|
| **Fixed Baseline (`data/`, `seed=None, size="fixed"`)** | `_build_fixed()` in `amber/dataset.py` + `generate_project_documents()` | `18` submittals (`SUB-001..SUB-018`), `18` CPM schedule activities (`ACT-*`), `6` PO lines (`PO-1001..PO-1004`), `6` delivery receipts (`D-01..D-06` incl. partial `D-02` & orphan `D-06 -> PO-9999`), `17` mandatory spec rules (`PKG-SG480`, `PKG-CHILLER`, `PKG-GEN`, `PKG-UPS`), `12` quotes (`Q-01..Q-32`), `32` `history.csv` rows, `5` PDFs (`data/documents/`), and `scenario.json` (`Day 1..5` events + Day 4 injection `EM-4-1`). | Canonical reproducible demo (`amber demo`, Cockpit UI, Voltera audit). |
| **Parametric Seeded (`--seed N --size ...`)** | `_build_parametric()` driven by `random.Random(seed)` | `4` sizes: `small` (`18` submittals), `medium` (`60`), `large` (`200`), and `xlarge` (`1,000` submittals). Generates `max(5, n_subs // 4)` POs with parameterized partial deliveries, over-deliveries, damaged crates, duplicate PO lines, early-before-PO receipts, orphan deliveries (`PO-9999`), out-of-office/wrong-sender replies, and `3` unlabeled prompt-injection variants. | Dev (`Seeds 0..19`) and Held-Out (`Seeds 20..39`) evals ([EVAL.md](EVAL.md)) + `xlarge` scale benchmark. |
| **Synthetic PDFs (`documents/*.pdf`)** | `documents.generate_project_documents()` / `write_pdf()` | Pure-Python multi-page searchable PDFs (`Packing_Slip_PO-1001.pdf`, `Q-01_Voltera_Switchgear_Co_Quote.pdf`, `Q-02_Ironpeak_Power_Quote.pdf`, `Q-03_Meridian_Busway_Quote.pdf`, `SUB-001_Voltera_Switchgear_Co_Submittal.pdf`) containing ratings (`42 kAIC`, `NEMA 1`), prices, lead times, and exclusions. | Cross-document PDF extraction, page-level verification (`file.pdf:page N`), and hidden-text injection checks. |
| **Historical Lead Times (`history.csv`)** | `_generate_history()` in `amber/dataset.py` | Closed historical orders (`HIST-001..`, `32` rows in fixed baseline, `max(36, n_subs // 2)` in parametric runs) sampling promised vs. actual durations around category baselines (`base_lt + [-15..+15]`) plus slip distributions (`-8..28` or `5..42`). | Empirical `P50`/`P80` lead-time statistics in `historical_lead_time` (never hardcoded defaults; flags `< 3` samples as `insufficient_history`). |
| **Messy Spreadsheets (`--messy` & `data_alt/`)** | `_messify_dir()` in `amber/dataset.py` | Renames headers to synonyms (`Sub_ID`, `Target_Date`, `Order_Qty`), mixes ISO / `DD/MM/YY` / `D-Mon` / Excel serial dates, abbreviates vendor names (`VOLTERA SWGR Co.`, `IRONPEAK PWR`), adds unmapped columns (`cost_code`), blank rows, and exact duplicates. | Tests `amber/ingest.py` normalization and human-warning escalation. |
| **Foreign Registers & Mailboxes (`tests/foreign_data/`, `tests/foreign_inbox/`)** | Independent synthetic test fixtures written under `tests/` | Unseen register layout (`procurement_log.xlsx`, `schedule.csv`, `submittals.csv`) with `S-101..S-106`, `PO-9001..PO-9003`, derived `EF/LF` float, UTF-8 BOM, UOM mismatch (`box` vs `ea`), plus `.eml`/`.mbox` MIME threads, signatures, and PDF attachments. | Verifies generalization beyond Project Alpha schemas via `amber import-inbox` and `tests/`. |

---

## Ground-Truth Isolation (`.amber_eval/`)

When `dataset.build()` generates evaluation fixtures, `_write_ground_truth()` writes `ground_truth.json` **outside** the agent-readable workspace into a sibling `.amber_eval/<workspace-name>/ground_truth.json` folder (git-ignored in `.gitignore`) and removes any stale `ground_truth.json` inside the workspace:

- `Agent`, tool handlers (`read_table`, `search_records`, `read_document`, `list_documents`), `specialists`, and Cockpit file routes (`/api/source`) cannot list, resolve, or read `.amber_eval/` files (`tests/test_verifier_and_semantics.py::test_ground_truth_outside_workspace_and_unreadable_by_agent`).
- Only `scripts/eval.py` and the test suite read external ground truth when scoring recall/precision and calibration.

---

## What Synthetic Data Cannot Prove

- **Image-only scanned documents:** Does not validate OCR or vision extraction on rasterized engineering drawings or handwritten delivery ticket photos.
- **Unseen live email/ERP formats:** Does not test live OAuth/Graph/IMAP rate limits, proprietary ERP connectors beyond CSV/multi-sheet XLSX/`.eml`/`.mbox`, or non-English procurement specifications.
- **Real-world schedule distribution shifts:** Parametric slip distributions test algorithmic slack/conflict/abstain invariants, not statistical calibration on a customer's real historical ERP logs.
