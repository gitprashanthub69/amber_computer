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

---

# 5x Full 3-Job Live Demo Consistency Study (`PARTIAL — 1/5 Completed, Quota Exhausted`)

**Date:** `2026-12-06`  
**Command:** `amber.demo.run_demo(planner="llm")` (Job A Day 0/3/5 crash+restart chase & risk, Job B delivery reconciliation, Job C Voltera cross-table audit)  
**Model Executed:** `gemini-3.1-flash-lite` (`$0.030876` spent on completed Run 1; `$0.50` cap not reached)  
**Status:** **PARTIAL (`1/5` completed before API daily quota limit).** During the subsequent run after adding `504`/`404` retry handling (`ca54158`), the configured Gemini Free Tier API key hit `429 RESOURCE_EXHAUSTED` (`GenerateRequestsPerDayPerProjectPerModel-FreeTier`, `limit: 500`, `retryDelay: 46787s` / `~13h`). Subsequent probes confirmed daily free-tier quotas were exhausted across `gemini-3.5-flash-lite`, `gemini-3.1-flash-lite`, `gemini-flash-latest`, `gemini-flash-lite-latest`, `gemini-3.6-flash` (`limit: 20`), and `gemini-3.8-flash` (`limit: 20`).

| Run | Status | Model | Calls | Tokens (`in / out`) | Est. Cost | Wall Time | Emails Sent | Dupes | Job A Risks | Job B Shortages | Job C Risks | Job C Conflicts | Verifier Failures |
|---:|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| **Run 1** | Completed | `gemini-3.1-flash-lite` | `41` | `276,168 / 8,145` | `$0.030876` | `284.76s` | `8` (`Job A=8, B=0, C=0`) | `0` | `5` | `2` | `1` | `4` | `0` |
| **Runs 2–5** | Blocked (`429`) | — | — | — | — | — | — | — | — | — | — | — | — |

### Honest Assessment
- **Single completed live 3-job run (`Run 1`):** Matched deterministic safety expectations (`8` emails sent with `0` duplicates, `0` sent on read-only Jobs B and C, `5` Job A schedule risks, `2` Job B shortages, `1` Job C risk, `4` Job C conflicts, and `0` verifier failures).
- **Multi-run spread across all 5 full-demo runs:** **Unmeasured for Runs 2–5** due to Gemini Free Tier `500` RPD exhaustion; variance claims must NOT be extrapolated beyond the measured `3/3` Voltera live runs above and `1/5` full 3-job demo run here unless re-run once daily quota resets or under a higher-tier API key.

