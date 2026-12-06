# Confidence Calibration and Human-Handoff Thresholds

Amber Computer assigns deterministic **decision-gating heuristic scores** (`0.0` to `1.0`) from the data quality of underlying records and enforces conservative rollups and verification caps before returning any report. See [CALIBRATION.md](CALIBRATION.md) for empirical bucket reliability vs. Brier score diagnostics and why these scores intentionally remain heuristic rather than learned posterior probabilities.

## 1. Human-Handoff Threshold (`HUMAN_BELOW = 0.7`)

- Defined in `amber/specialists.py` line 7: `HUMAN_BELOW = 0.7`.
- Any specialist item with `confidence < 0.7` sets `"needs_human": True` (`amber/specialists.py` lines 63, 142, 187) and is escalated into the report's `needs_human` list.

## 2. Specialist Confidence Values (Derived From Code)

### `schedule_risk` (`amber/specialists.py` lines 23–69)
| Condition | Confidence | `needs_human` | Code Reference |
|---|---:|---|---|
| Submittal ID not found in `submittals.csv` | `0.0` | `True` | `amber/specialists.py` lines 39–41 |
| Missing `schedule.csv` activity or blank `lead_time_days` (not estimated) | `0.4` | `True` | `amber/specialists.py` lines 45–48 |
| Activity & lead time present, but no vendor `eta` (uses assumed `today + 7` days return) | `0.65` | `True` | `amber/specialists.py` lines 50–63 |
| Vendor-confirmed `eta` present in `submittals.csv` | `0.9` | `False` | `amber/specialists.py` lines 50–63 |

### `delivery_shortfall` (`amber/specialists.py` lines 72–95)
| Condition | Confidence | `needs_human` | Code Reference |
|---|---:|---|---|
| Shortage matched against `purchase_orders.csv` & `deliveries.csv` | `0.95` | `False` | `amber/specialists.py` lines 84–89 |
| Orphan delivery referencing a non-existent `(po_id, line)` (not matched/guessed) | `0.5` | `True` | `amber/specialists.py` lines 90–94 |

### `spec_compliance` (`amber/specialists.py` lines 111–145)
| Condition | Confidence | `needs_human` | Code Reference |
|---|---:|---|---|
| All mandatory spec fields present in quote (`compliant` or explicit `non_compliant`) | `0.95` | `False` | `amber/specialists.py` lines 137–142 |
| Any mandatory spec field missing/blank/`"Missing"` (`incomplete`) | `0.5` | `True` | `amber/specialists.py` lines 137–142 |

### `bid_and_lead_time` (`amber/specialists.py` lines 148–191)
| Condition | Confidence | `needs_human` | Code Reference |
|---|---:|---|---|
| Quoted lead time within 14 days of `submittals.csv` baseline (`abs(baseline - quoted) <= 14`) | `0.88` | `False` | `amber/specialists.py` lines 168–173, 187 |
| Lead-time conflict (`abs(baseline - quoted) > 14` days) | `0.55` | `True` | `amber/specialists.py` lines 169–173, 187 |

### Conductor Synthesis (`amber/planner.py` lines 581–680)
- `commercial_vs_spec_disagreement` conflict: `0.92` (`amber/planner.py` line 610).
- `lead_time_discrepancy` conflict: `0.55` (`amber/planner.py` line 623).
- Per-quote combined finding confidence: `min(bid_confidence, spec_confidence)` (`amber/planner.py` line 633).

## 3. Top-Level Report Conservative Rollup (`amber/agent.py` lines 196–205)

1. `Agent._build_final_report` collects every numeric `confidence` across `findings`, `schedule_risks`, `shortages`, and `conflicts` (`amber/agent.py` lines 196–200).
2. If the planner omitted top-level `confidence`:
   - Uses `round(min(confs), 2)` when item confidences exist, else `0.65` if `needs_human` is non-empty, else `0.9` (`amber/agent.py` line 203).
3. If the planner supplied top-level `confidence`:
   - Caps it with `round(min(float(conf), min(confs)), 2)` (`amber/agent.py` line 205) so overall confidence never exceeds the lowest-confidence item.

## 4. Verifier Confidence Cap (`amber/verifier.py` lines 237–250)

- Any finding, risk, shortage, or conflict that fails citation existence/row-bounds checks, deterministic numeric recomputation, or confidence/source completeness is capped at `0.4` (`round(min(cur_c, 0.4), 2)`, `amber/verifier.py` line 239) and added to `needs_human` (`amber/verifier.py` line 242).
- If any check in `verification["failed"]` is non-empty, top-level report `confidence` is also capped at `0.4` (`amber/verifier.py` line 249).

## 5. Pending-Approval Context & Lateness vs Risk Confidence (`amber/approvals.py`, `amber/render.py`)

Amber separates **deterministic facts** from **schedule risk forecasts**:

- **`Late: certain (date-based)`**: When a pending email chases an open submittal whose `due_date < as_of_date`, lateness itself is a deterministic calendar fact from `submittals.csv` and is explicitly shown as `Late: certain (date-based)` in `DO TODAY` and approval cards rather than being given an uncertain score.
- **`Risk conf` (Schedule Risk Forecast Confidence)**: Indicates certainty in the projected downstream impact (`0.9` with a vendor-confirmed ETA, `0.65` when using the 7-day assumed-return placeholder, `0.4` when baseline activity/lead-time data is missing).
- Pending clarification email for a quote vendor uses `Risk conf` `0.5` if `witness_test_docs == "Missing"`, else `0.55` (`amber/approvals.py`).
- Pending shortage email for a matched PO uses `0.95`, falling back to `0.65` if no specific record matches.

## 6. Historical Lead-Time P50/P80, Working-Days Slack & Escalation Policy

- **Historical Lead-Time P50/P80 (`amber/specialists.py` `historical_lead_time`):**
  - Aggregates `actual_days` per `(vendor, category)` from synthetic `history.csv` (see `amber/dataset.py` docstring).
  - If `sample_size >= 3` (`MIN_HISTORY_SAMPLES = 3`): computes median (`P50`), 80th percentile (`P80`), and confidence `min(0.92, 0.70 + 0.04 * min(n, 5))` (`0.82`–`0.92`).
  - If `sample_size < 3`: returns `p50_days = None`, `p80_days = None`, marks `"insufficient_history": True`, sets `confidence = 0.45`, and sets `needs_human = True` rather than guessing.
- **Working-Days Slack & Holiday Calendar (`amber/config.py` `working_days_between`, `HOLIDAYS`):**
  - `schedule_risk` reports both calendar `slack_days` (`need - arrive`) and business-day `working_slack_days` (skipping Saturdays, Sundays, and `config.HOLIDAYS`), plus `holidays_skipped` in the window. Passing `use_working_days=True` evaluates risk level directly against `working_slack_days`.
- **Escalation Ladder & Reply Cooldown (`amber/workflows.py` `build_chase_message`, `REPLY_COOLDOWN_DAYS = 3`):**
  - **Round 1:** polite submittal status reminder. **Round 2:** firm schedule-impact follow-up. **Round 3+:** PM & account-lead escalation + `needs_human`.
  - Vendors with an existing `eta` are never chased; vendors with any non-OOO inbox reply within the last `3` simulated days are skipped during cooldown.
