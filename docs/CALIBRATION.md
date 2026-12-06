# Confidence Calibration & Score Semantics (`scripts/eval.py`)

- **Date:** `2026-12-06`
- **Offline Suite (`offline-playbooks`):** `20` scenarios, `465` item predictions (`schedule_risks` + `shortages`), **Brier score = `0.0688`**
- **Live LLM Suite (`gemini-3.5-flash-lite`, total `$0.1113`):** `5` scenarios, `109` item predictions, **Brier score = `0.0653`**

## Reliability Buckets -- Offline Deterministic Suite

| Confidence Bucket | Count | Avg Predicted Conf | Observed Correctness | Abs Calibration Gap |
|---|---:|---:|---:|---:|
| `[0.00, 0.50)` | 0 | n/a | n/a | n/a |
| `[0.50, 0.70)` | 257 | 0.6500 | 1.0000 | 0.3500 |
| `[0.70, 0.90)` | 0 | n/a | n/a | n/a |
| `[0.90, 1.00]` | 208 | 0.9500 | 1.0000 | 0.0500 |

- **Brier Score (`mean((p - y)^2)`):** `0.0688` over `465` predictions (`0.0` is ideal under true probabilistic calibration).

## Reliability Buckets -- Live LLM (`gemini-3.5-flash-lite`)

| Confidence Bucket | Count | Avg Predicted Conf | Observed Correctness | Abs Calibration Gap |
|---|---:|---:|---:|---:|
| `[0.00, 0.50)` | 0 | n/a | n/a | n/a |
| `[0.50, 0.70)` | 57 | 0.6500 | 1.0000 | 0.3500 |
| `[0.70, 0.90)` | 0 | n/a | n/a | n/a |
| `[0.90, 1.00]` | 52 | 0.9500 | 1.0000 | 0.0500 |

- **Brier Score (`mean((p - y)^2)`):** `0.0653` over `109` predictions (`0.0` is ideal under true probabilistic calibration).

## What Amber's Confidence Scores Actually Mean (Honest Distinction)

Amber Computer's numeric `confidence` values are **deterministic decision-gating heuristics**, **not** empirically trained posterior probabilities (`P(correct)`):

1. **Code-Defined Tiers (Not Learned Probabilities):**
   - `0.95` (`delivery_shortfall`, complete `spec_compliance`): PO/delivery rows or all mandatory spec fields matched cleanly (`amber/specialists.py`).
   - `0.90` (`schedule_risk`): Vendor-confirmed `eta` present in `submittals` and valid baseline float (`amber/specialists.py`).
   - `0.65` (`schedule_risk`): Vendor `eta` missing -- slack is computed from an unconfirmed `today + 7d` assumed return placeholder, explicitly marked `< HUMAN_BELOW (0.7)` to route to human review (`amber/specialists.py`).
   - `0.50`–`0.55` (`spec_compliance` incomplete, `bid_and_lead_time` lead-time gap `> 14d`, duplicate PO lines, orphan deliveries): Missing fields, conflicting lead times, or unmapped references (`amber/specialists.py`).
   - `<= 0.40` (`schedule_risk` missing activity/lead time, `amber/verifier.py` failure cap): Refuses to guess on missing inputs, or verifier detected failed citations / recomputation / evidence-span checks (`amber/verifier.py`).
2. **Why `0.65` Often Shows `1.00` Agreement on Synthetic Eval (Why Brier > `0.0`):**
   - In synthetic Day-0 scenarios, both `ground_truth.json` and `schedule_risk` apply the exact same `+7d` assumed-return formula when a vendor has not yet replied, so `0.65` predictions match Day-0 synthetic labels `100%` of the time (`|0.65 - 1.00| = 0.35`, raising Brier score).
   - In live deployment, an unconfirmed `+7d` return assumption carries genuine real-world schedule uncertainty (vendors frequently reply later), which is why Amber intentionally scores assumed-ETA risks below `HUMAN_BELOW = 0.7` rather than inflating them to `1.0` just to minimize synthetic Brier score.
   - Top-level `report['confidence']` uses the **conservative minimum** across items (`amber/agent.py`) rather than an average, guaranteeing one unconfirmed or verifier-flagged item drops the whole report below `0.7`.

See [`docs/CONFIDENCE.md`](CONFIDENCE.md) for full line-by-line score assignments and routing rules.
