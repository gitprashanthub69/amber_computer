# Multi-Run Live Consistency Study (`Voltera Switchgear Co.`)

**Date:** `2026-12-05`  
**Job Goal:** `"Find everything across submittals, quotes, and purchase orders for Voltera Switchgear Co. and flag every schedule or spec risk"` (`--planner llm --day 5`)  
**Total Live Spend (3 runs):** `$0.014424` (vs `$0.10` cap)  
**Model Executed:** `gemini-3.1-flash-lite` (fallback from `gemini-3.5-flash-lite` default via `_call_with_retry`)

---

## Per-Run Measurements (All 3 Independent Runs)

| Run | Calls | Tokens (`in / out`) | Est. Cost | Wall Time | Verifier | `schedule_risks` | `shortages` | `conflicts` | `findings` | `needs_human` | Out-of-Scope Collapsed | Confidence | Coverage Check Ran | Selected |
|---:|---:|---:|---:|---:|---|---:|---:|---:|---:|---:|---:|---:|---|---|
| **Run 1** | 7 | `53,989 / 1,036` | `$0.005813` | `37.04s` | `58/58` (`0` failed) | `1` | `1` | `2` | `2` | `1` | `12` | `0.55` | `bid_and_lead_time` | — |
| **Run 2** | 6 | `42,400 / 876` | `$0.004590` | `39.13s` | `58/58` (`0` failed) | `1` | `1` | `2` | `2` | `3` | `14` | `0.55` | `bid_and_lead_time` | — |
| **Run 3** | 6 | `36,335 / 969` | `$0.004021` | `35.86s` | `40/40` (`0` failed) | `1` | `1` | `2` | `3` | `2` | `8` | `0.55` | `bid_and_lead_time` | **Best saved** (`outputs/examples/voltera_*`) |

### Verdict Across All 3 Runs
- **Run 1:** `Voltera Switchgear Co.: 1 schedule risk, 1 spec non-compliance (Q-01), 2 conflicts, 1 PO shortage.`
- **Run 2:** `Voltera Switchgear Co.: 1 schedule risk, 1 spec non-compliance (Q-01), 2 conflicts, 1 PO shortage.`
- **Run 3:** `Voltera Switchgear Co.: 1 schedule risk, 1 spec non-compliance (Q-01), 2 conflicts, 1 PO shortage.`

---

## Honest Observations & Variance Analysis

1. **Core Procurement & Safety Consistency (`3/3` exact match):**
   - Across every run, Amber detected **`1` schedule risk** (`SUB-001`, `-6d` vs needed, `Float left -1d`), **`1` PO shortage** (`PO-1001` line `2`, Metering CT 800:5 short by `2`), **`1` spec non-compliance** (`Q-01`: `42 kAIC` / `NEMA 1` vs `>= 65 kAIC` / `NEMA 3R`), **`2` lead-time conflicts** (`Q-01` `90d` vs `150d`; `Q-21` `180d` vs `240d`), **`0` emails sent (`0` duplicates)**, and **`0` verifier failures**.
   - Generic source coverage (`Agent._ensure_source_coverage`) triggered cleanly in all `3/3` runs whenever the LLM skipped `bid_and_lead_time`, guaranteeing lead-time conflict detection on `Q-01` and `Q-21`.
2. **Observed Run-to-Run Variance (Honest Differences):**
   - **`out_of_scope_count` (`12` vs `14` vs `8`):** In Runs 1–2, the LLM called `schedule_risk` with broader filters before scope collapsing, producing more raw project-wide risks to collapse (`12`/`14` vs `8`), whereas Run 3 passed Voltera's submittal IDs directly (and still collapsed out-of-scope POs/quotes).
   - **`findings` (`2`, `2`, `3`) & `needs_human` (`1`, `3`, `2`):** Structured specialist merges (`schedule_risks`, `shortages`, `conflicts`, `Q-01` spec failure) stayed invariant; variance came only from how many extra informational findings or human action bullets the LLM chose to emit in `finish_job`.
   - **Verifier check count (`58` vs `58` vs `40`):** Reflects total cited rows/findings emitted across actions and report (`0` failures on all `3` runs).
