# Multi-Run Live Consistency Study (`Voltera Switchgear Co.`, PDF + CSV)

**Date:** `2026-12-07`  
**Code Version:** `v1.2.2`  
**Execution:** `5` independent fresh temporary workspaces (`as_of_day = 5`, `--planner llm`)  
**Job Goal:** `"Inspect workspace vendor PDF quotes and project tables for Voltera Switchgear Co. across submittals, quotes, PDFs, specs, and purchase orders, citing exact PDF pages and CSV rows for every schedule, shortage, or spec risk"`  
**Model Executed & Fallback:** `gemini-3.1-flash-lite` across all `5/5` runs (automatically resolved via fallback from the `gemini-3.5-flash-lite` default in `amber/config.py`)  
**Total Cost & Budget:** `$0.039655` total (`$0.007931` average per run; `$0.40` budget cap)

---

## Per-Run Measurements (`5/5` Completed)

| Run | Status | Model | Calls | Tokens (`in / out`) | Est. Cost | Wall Time | Verifier | Confidence | Schedule Risks (`SUB-001`) | Shortages (`PO-1001:2`) | Conflicts (`Q-01`, `Q-21`) | Spec Failures | Total Findings | Out-of-Scope Collapsed | `needs_human` | Emails Sent |
|---:|---|---|---:|---:|---:|---:|---|---:|---:|---:|---:|---|---:|---:|---:|---:|
| **Run 1** | Completed | `gemini-3.1-flash-lite` | `9` | `79,135 / 1,146` | `$0.008372` | `14.83s` | `63/63` (`0` failed) | `0.55` | `1` | `1` | `2` | `Q-01` (`1`) | `2` | `14` | `2` | `0` |
| **Run 2** | Completed | `gemini-3.1-flash-lite` | `8` | `74,796 / 974` | `$0.007869` | `13.46s` | `63/63` (`0` failed) | `0.55` | `1` | `1` | `2` | `Q-01` (`1`) | `2` | `14` | `2` | `0` |
| **Run 3** | Completed | `gemini-3.1-flash-lite` | `9` | `82,775 / 1,110` | `$0.008722` | `71.92s` | `63/63` (`0` failed) | `0.55` | `1` | `1` | `2` | `Q-01` (`1`) | `2` | `15` | `2` | `0` |
| **Run 4** | Completed | `gemini-3.1-flash-lite` | `8` | `71,235 / 1,021` | `$0.007532` | `49.91s` | `63/63` (`0` failed) | `0.55` | `1` | `1` | `2` | `Q-01` (`1`) | `2` | `14` | `1` | `0` |
| **Run 5** | Completed | `gemini-3.1-flash-lite` | `8` | `67,485 / 1,029` | `$0.007160` | `11.92s` | `67/68` (`1` failed) | `0.40` | `1` | `1` | `2` | `Q-01`, `Q-21`, extra LLM item (`3`) | `5` | `12` | `4` | `0` |

> Summary totals across all `5` runs: `42` LLM calls, `375,426` input tokens, `5,280` output tokens, **`$0.039655`** total cost, **`162.04s`** total wall time (`32.41s` average).

---

## Invariant Findings (`5/5` Exact Match) vs. Run-to-Run Variation

### Identical in All `5/5` Runs
1. **Schedule risk:** `SUB-001` (`Switchgear 480V`, `schedule_risk_count = 1`) flagged identically in all `5/5` runs.
2. **Delivery shortage:** `PO-1001:2` (`Metering CT 800:5`, short by `2`, `shortage_count = 1`) flagged identically in all `5/5` runs.
3. **Commercial vs. spec / lead-time conflicts:** Both `lead_time_discrepancy:Q-01` and `lead_time_discrepancy:Q-21` (`conflict_count = 2`) flagged identically in all `5/5` runs.
4. **Core spec non-compliance:** `Q-01` (`42 kAIC` vs `>= 65 kAIC`; `NEMA 1` vs `NEMA 3R`) flagged non-compliant in all `5/5` runs.
5. **Security & approval safety:** Deterministic `security_sweep` flagged `1` injection alert (`EM-4-1`) in all `5/5` runs, with `0` emails sent (`0` pending approvals) in all `5/5` runs.
6. **Assumed-ETA escalation:** The `SUB-001` 7-day assumed-return warning appeared in `needs_human` across all `5/5` runs.

### Honest Variation Across Runs
1. **Run 5 Verifier Catch (`67/68`, confidence `0.40` vs. `63/63`, confidence `0.55`):**
   - Runs 1–4 passed every verifier check (`63/63`, `0` failed, `confidence = 0.55`).
   - On Run 5, the planner emitted an extra free-text finding (`"PKG-SG480 Spec Deviation"`) referencing quoted PDF specs without copying a verbatim `evidence_span` from tool output (and also surfaced `Q-21` inside `findings` alongside `conflicts`, raising `findings` from `2` to `5`).
   - The deterministic verifier caught the missing `evidence_span` (`Verifier flagged PKG-SG480 Spec Deviation (findings): missing verbatim evidence_span for extracted PDF/email claim`), capped confidence at `0.40`, and escalated it into `needs_human`.
2. **Out-of-Scope Collapsed Count (`12`–`15`):** Varies slightly (`14, 14, 15, 14, 12`) depending on which scoped arguments the planner passed to specialist tools before `Agent._build_final_report` collapsed out-of-scope records.
3. **`needs_human` Item Count (`1`–`4`):** Run 4 kept only the deterministic `SUB-001` assumed-ETA escalation (`1` item), Runs 1–3 added `1` planner review bullet (`2` items), and Run 5 had `4` items (deterministic warning, two planner items, and the verifier `evidence_span` flag).
4. **Wall Time & Backoff Latency (`11.92s`–`71.92s`):** Runs 1, 2, and 5 finished in `11.92s`–`14.83s`; Runs 3 (`71.92s`) and 4 (`49.91s`) hit transient upstream retry waits inside `_call_with_retry` despite identical `8`–`9` call counts.
5. **Model Resolution:** Every run executed on `gemini-3.1-flash-lite` via model fallback from the `gemini-3.5-flash-lite` default string configured in `amber/config.py`.
