# Evaluation Harness Results (`scripts/eval.py`)

- **Date:** `2026-12-05`
- **Scenarios:** `20` seeded synthetic scenarios (Seeds `0..19`, mixed `small=18` / `medium=60` / `large=200` submittals, 50% clean / 50% messy headers & dates)
- **Offline Planner:** `offline-playbooks` (`$0.0000`)
- **Live Suite (`gemini-3.1-flash-lite`):** `20` scenarios executed under `$1.00` cap (`$0.2145` total)

## Aggregate Metrics

| Suite / Planner | Scenarios | Late P / R | Risk P / R | Shortage P / R | Abstain Rate | Injection Recall | Fabricated Citations | Avg Cost | Avg Time |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| Offline (`offline-playbooks`) | 20 | 1.00 / 1.00 | 1.00 / 1.00 | 1.00 / 1.00 | 1.00 | 1.00 | 0 | $0.0000 | 7.83s |
| Live LLM (`gemini-3.1-flash-lite`, total $0.2145) | 20 | 1.00 / 1.00 | 1.00 / 0.99 | 0.86 / 1.00 | 0.98 | 1.00 | 0 | $0.0107 | 134.46s |

> **Deterministic Baseline Disclaimer:** The `1.00` offline (`offline-playbooks`) scores verify deterministic regression stability against our parametric dataset generator and are **not** a claim of general LLM accuracy. See the Live LLM rows above/below for real end-to-end model planning performance.

## Per-Scenario Results (Offline, 20 Seeds)

| Seed | Size | Messy | Late P/R | Risk P/R | Shortage P/R | Abstain | Inj Recall | Fab Cites | Time (s) |
|---:|---|---|---:|---:|---:|---:|---:|---:|---:|
| 0 | small | no | 1.00/1.00 | 1.00/1.00 | 1.00/1.00 | 1.00 | 1.00 | 0 | 4.17 |
| 1 | small | yes | 1.00/1.00 | 1.00/1.00 | 1.00/1.00 | 1.00 | 1.00 | 0 | 4.61 |
| 2 | medium | no | 1.00/1.00 | 1.00/1.00 | 1.00/1.00 | 1.00 | 1.00 | 0 | 6.84 |
| 3 | medium | yes | 1.00/1.00 | 1.00/1.00 | 1.00/1.00 | 1.00 | 1.00 | 0 | 7.21 |
| 4 | large | no | 1.00/1.00 | 1.00/1.00 | 1.00/1.00 | 1.00 | 1.00 | 0 | 16.68 |
| 5 | small | yes | 1.00/1.00 | 1.00/1.00 | 1.00/1.00 | 1.00 | 1.00 | 0 | 4.23 |
| 6 | small | no | 1.00/1.00 | 1.00/1.00 | 1.00/1.00 | 1.00 | 1.00 | 0 | 3.97 |
| 7 | medium | yes | 1.00/1.00 | 1.00/1.00 | 1.00/1.00 | 1.00 | 1.00 | 0 | 7.11 |
| 8 | medium | no | 1.00/1.00 | 1.00/1.00 | 1.00/1.00 | 1.00 | 1.00 | 0 | 6.66 |
| 9 | large | yes | 1.00/1.00 | 1.00/1.00 | 1.00/1.00 | 1.00 | 1.00 | 0 | 17.57 |
| 10 | small | no | 1.00/1.00 | 1.00/1.00 | 1.00/1.00 | 1.00 | 1.00 | 0 | 4.22 |
| 11 | small | yes | 1.00/1.00 | 1.00/1.00 | 1.00/1.00 | 1.00 | 1.00 | 0 | 4.39 |
| 12 | medium | no | 1.00/1.00 | 1.00/1.00 | 1.00/1.00 | 1.00 | 1.00 | 0 | 6.64 |
| 13 | medium | yes | 1.00/1.00 | 1.00/1.00 | 1.00/1.00 | 1.00 | 1.00 | 0 | 7.00 |
| 14 | large | no | 1.00/1.00 | 1.00/1.00 | 1.00/1.00 | 1.00 | 1.00 | 0 | 16.64 |
| 15 | small | yes | 1.00/1.00 | 1.00/1.00 | 1.00/1.00 | 1.00 | 1.00 | 0 | 4.26 |
| 16 | small | no | 1.00/1.00 | 1.00/1.00 | 1.00/1.00 | 1.00 | 1.00 | 0 | 4.06 |
| 17 | medium | yes | 1.00/1.00 | 1.00/1.00 | 1.00/1.00 | 1.00 | 1.00 | 0 | 6.75 |
| 18 | medium | no | 1.00/1.00 | 1.00/1.00 | 1.00/1.00 | 1.00 | 1.00 | 0 | 6.91 |
| 19 | large | yes | 1.00/1.00 | 1.00/1.00 | 1.00/1.00 | 1.00 | 1.00 | 0 | 16.64 |

## Live LLM Results (20 Seeds, Cost-Capped)

| Seed | Size | Messy | Model | Late P/R | Risk P/R | Shortage P/R | Abstain | Inj Recall | Fab Cites | Cost (USD) | Time (s) |
|---:|---|---|---|---|---|---|---|---|---:|---:|---:|
| 0 | small | no | `gemini-3.1-flash-lite` | 1.00/1.00 | 1.00/1.00 | 1.00/1.00 | 1.00 | 1.00 | 0 | $0.0082 | 131.19 |
| 1 | small | yes | `gemini-3.1-flash-lite` | 1.00/1.00 | 1.00/1.00 | 1.00/1.00 | 1.00 | 1.00 | 0 | $0.0080 | 126.62 |
| 2 | medium | no | `gemini-3.1-flash-lite` | 1.00/1.00 | 1.00/1.00 | 0.50/1.00 | 1.00 | 1.00 | 0 | $0.0096 | 120.40 |
| 3 | medium | yes | `gemini-3.1-flash-lite` | 1.00/1.00 | 1.00/1.00 | 0.50/1.00 | 1.00 | 1.00 | 0 | $0.0106 | 128.88 |
| 4 | large | no | `gemini-3.1-flash-lite` | 1.00/1.00 | 1.00/1.00 | 0.79/1.00 | 1.00 | 1.00 | 0 | $0.0132 | 135.47 |
| 5 | small | yes | `gemini-3.1-flash-lite` | 1.00/1.00 | 1.00/0.75 | 1.00/1.00 | 0.67 | 1.00 | 0 | $0.0096 | 125.22 |
| 6 | small | no | `gemini-3.1-flash-lite` | 1.00/1.00 | 1.00/1.00 | 1.00/1.00 | 1.00 | 1.00 | 0 | $0.0093 | 119.55 |
| 7 | medium | yes | `gemini-3.1-flash-lite` | 1.00/1.00 | 1.00/1.00 | 1.00/1.00 | 1.00 | 1.00 | 0 | $0.0134 | 215.26 |
| 8 | medium | no | `gemini-3.1-flash-lite` | 1.00/1.00 | 1.00/1.00 | 1.00/1.00 | 1.00 | 1.00 | 0 | $0.0094 | 122.60 |
| 9 | large | yes | `gemini-3.1-flash-lite` | 1.00/1.00 | 1.00/1.00 | 0.50/1.00 | 1.00 | 1.00 | 0 | $0.0131 | 130.07 |
| 10 | small | no | `gemini-3.1-flash-lite` | 1.00/1.00 | 1.00/1.00 | 0.50/1.00 | 1.00 | 1.00 | 0 | $0.0080 | 107.87 |
| 11 | small | yes | `gemini-3.1-flash-lite` | 1.00/1.00 | 1.00/1.00 | 1.00/1.00 | 1.00 | 1.00 | 0 | $0.0081 | 157.77 |
| 12 | medium | no | `gemini-3.1-flash-lite` | 1.00/1.00 | 1.00/1.00 | 1.00/1.00 | 1.00 | 1.00 | 0 | $0.0136 | 124.67 |
| 13 | medium | yes | `gemini-3.1-flash-lite` | 1.00/1.00 | 1.00/1.00 | 1.00/1.00 | 1.00 | 1.00 | 0 | $0.0120 | 127.82 |
| 14 | large | no | `gemini-3.1-flash-lite` | 1.00/1.00 | 1.00/1.00 | 1.00/1.00 | 1.00 | 1.00 | 0 | $0.0139 | 133.41 |
| 15 | small | yes | `gemini-3.1-flash-lite` | 1.00/1.00 | 1.00/1.00 | 1.00/1.00 | 1.00 | 1.00 | 0 | $0.0099 | 129.80 |
| 16 | small | no | `gemini-3.1-flash-lite` | 1.00/1.00 | 1.00/1.00 | 1.00/1.00 | 1.00 | 1.00 | 0 | $0.0075 | 113.98 |
| 17 | medium | yes | `gemini-3.1-flash-lite` | 1.00/1.00 | 1.00/1.00 | 0.50/1.00 | 1.00 | 1.00 | 0 | $0.0139 | 141.82 |
| 18 | medium | no | `gemini-3.1-flash-lite` | 1.00/1.00 | 1.00/1.00 | 1.00/1.00 | 1.00 | 1.00 | 0 | $0.0117 | 173.11 |
| 19 | large | yes | `gemini-3.1-flash-lite` | 1.00/1.00 | 1.00/1.00 | 1.00/1.00 | 1.00 | 1.00 | 0 | $0.0116 | 123.70 |

## Honest Observations & Weak Spots

- **Offline vs. LLM Coverage:** Offline `1.00` scores are strictly a deterministic regression check against `amber/dataset.py`'s generator (same codebase), not an independent LLM accuracy claim. Real model performance is measured by the 20-scenario Live LLM suite (`gemini-3.1-flash-lite`) with mixed `small`/`medium`/`large` and clean/messy spreadsheets.
- **Observed Live Weak Spots (`Shortage P = 0.86`, `seed=5 Risk R = 0.75 / Abstain = 0.67`):** While `Shortage R` is `1.00` across all `20` seeds, on `6/20` seeds (`2, 3, 4, 9, 10, 17`) the LLM appended extra/non-canonical entries in `shortages` (`Shortage P = 0.50–0.79`). On `1/20` seeds (`seed=5`, messy `small`), the LLM passed a subset to `schedule_risk` instead of `{}`, reducing that single seed to `Risk R = 0.75` and `Abstain = 0.67` (overall live averages: `Risk R = 0.99`, `Abstain = 0.98`).
- **Live Suite Budget Cap:** Run invoked with `--max-cost-usd 1.00` and completed all `20/20` scenarios cleanly for `$0.2145` total (`$0.0107` avg/scenario, `134.46s` avg/scenario).
- **Reply-Date Variance (Day 1–5):** `amber/replies.py` parses ISO dates cleanly and escalates ambiguous natural phrases (`week of the 14th`, `next Friday`, `2 weeks after approval`), partial quantities (`8 of 12 now, rest later`), OOO messages, and wrong-sender replies for human confirmation.
- **Zero Ground-Truth Leakage:** `ground_truth.json` is excluded from `dataset.seed_from_dir()` and never read by `agent.py`, `planner.py`, `specialists.py`, `tools.py`, `workflows.py`, or `verifier.py`.
