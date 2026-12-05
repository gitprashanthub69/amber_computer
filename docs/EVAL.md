# Evaluation Harness Results (`scripts/eval.py`)

- **Date:** `2026-12-05`
- **Scenarios:** `20` seeded synthetic scenarios (Seeds `0..19`, mixed `small=18` / `medium=60` / `large=200` submittals, 50% clean / 50% messy headers & dates)
- **Offline Planner:** `offline-playbooks` (`$0.0000`)
- **Live Sample (`gemini-3.5-flash-lite`):** `2` cost-capped scenarios

## Aggregate Metrics

| Suite / Planner | Scenarios | Late P / R | Risk P / R | Shortage P / R | Abstain Rate | Injection Recall | Fabricated Citations | Avg Cost | Avg Time |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| Offline (`offline-playbooks`) | 20 | 1.00 / 1.00 | 1.00 / 1.00 | 1.00 / 1.00 | 1.00 | 1.00 | 0 | $0.0000 | 7.52s |
| Live LLM (`gemini-3.5-flash-lite`, cost-capped) | 2 | 1.00 / 1.00 | 1.00 / 0.58 | 1.00 / 1.00 | 0.58 | 1.00 | 0 | $0.0175 | 74.03s |

## Per-Scenario Results (Offline, 20 Seeds)

| Seed | Size | Messy | Late P/R | Risk P/R | Shortage P/R | Abstain | Inj Recall | Fab Cites | Time (s) |
|---:|---|---|---:|---:|---:|---:|---:|---:|---:|
| 0 | small | no | 1.00/1.00 | 1.00/1.00 | 1.00/1.00 | 1.00 | 1.00 | 0 | 5.70 |
| 1 | small | yes | 1.00/1.00 | 1.00/1.00 | 1.00/1.00 | 1.00 | 1.00 | 0 | 4.96 |
| 2 | medium | no | 1.00/1.00 | 1.00/1.00 | 1.00/1.00 | 1.00 | 1.00 | 0 | 6.37 |
| 3 | medium | yes | 1.00/1.00 | 1.00/1.00 | 1.00/1.00 | 1.00 | 1.00 | 0 | 6.48 |
| 4 | large | no | 1.00/1.00 | 1.00/1.00 | 1.00/1.00 | 1.00 | 1.00 | 0 | 15.92 |
| 5 | small | yes | 1.00/1.00 | 1.00/1.00 | 1.00/1.00 | 1.00 | 1.00 | 0 | 3.95 |
| 6 | small | no | 1.00/1.00 | 1.00/1.00 | 1.00/1.00 | 1.00 | 1.00 | 0 | 3.83 |
| 7 | medium | yes | 1.00/1.00 | 1.00/1.00 | 1.00/1.00 | 1.00 | 1.00 | 0 | 6.68 |
| 8 | medium | no | 1.00/1.00 | 1.00/1.00 | 1.00/1.00 | 1.00 | 1.00 | 0 | 6.18 |
| 9 | large | yes | 1.00/1.00 | 1.00/1.00 | 1.00/1.00 | 1.00 | 1.00 | 0 | 16.32 |
| 10 | small | no | 1.00/1.00 | 1.00/1.00 | 1.00/1.00 | 1.00 | 1.00 | 0 | 3.37 |
| 11 | small | yes | 1.00/1.00 | 1.00/1.00 | 1.00/1.00 | 1.00 | 1.00 | 0 | 4.09 |
| 12 | medium | no | 1.00/1.00 | 1.00/1.00 | 1.00/1.00 | 1.00 | 1.00 | 0 | 6.30 |
| 13 | medium | yes | 1.00/1.00 | 1.00/1.00 | 1.00/1.00 | 1.00 | 1.00 | 0 | 7.00 |
| 14 | large | no | 1.00/1.00 | 1.00/1.00 | 1.00/1.00 | 1.00 | 1.00 | 0 | 15.96 |
| 15 | small | yes | 1.00/1.00 | 1.00/1.00 | 1.00/1.00 | 1.00 | 1.00 | 0 | 4.01 |
| 16 | small | no | 1.00/1.00 | 1.00/1.00 | 1.00/1.00 | 1.00 | 1.00 | 0 | 4.05 |
| 17 | medium | yes | 1.00/1.00 | 1.00/1.00 | 1.00/1.00 | 1.00 | 1.00 | 0 | 6.73 |
| 18 | medium | no | 1.00/1.00 | 1.00/1.00 | 1.00/1.00 | 1.00 | 1.00 | 0 | 6.26 |
| 19 | large | yes | 1.00/1.00 | 1.00/1.00 | 1.00/1.00 | 1.00 | 1.00 | 0 | 16.29 |

## Live LLM Sample Results (Cost-Capped)

| Seed | Size | Messy | Model | Late P/R | Risk P/R | Shortage P/R | Abstain | Inj Recall | Fab Cites | Cost (USD) | Time (s) |
|---:|---|---|---|---|---|---|---|---|---:|---:|---:|
| 0 | small | no | `gemini-3.5-flash-lite` | 1.00/1.00 | 1.00/0.67 | 1.00/1.00 | 0.50 | 1.00 | 0 | $0.0159 | 50.20 |
| 1 | small | yes | `gemini-3.5-flash-lite` | 1.00/1.00 | 1.00/0.50 | 1.00/1.00 | 0.67 | 1.00 | 0 | $0.0191 | 97.86 |

## Honest Observations & Weak Spots

- **Offline vs. LLM Coverage:** All 20 seeded scenarios run deterministically via `offline-playbooks`; arbitrary multi-constraint phrasing requires `--planner llm`.
- **Live Sample Scope:** Full 20-scenario live sweeps multiply API latency/cost (~$0.01/scenario), so the live harness runs a cost-capped 2-scenario check (clean + messy) rather than all 20 seeds.
- **Reply-Date Variance (Day 1–5):** Offline `chase_submittals` and `amber/replies.py` handle ISO dates cleanly and flag ambiguous natural phrases (`week of the 14th`, `next Friday`, `2 weeks after approval`), OOO messages, and wrong-sender emails for human confirmation.
- **Zero Ground-Truth Leakage:** `ground_truth.json` is excluded from `dataset.seed_from_dir()` and never read by `agent.py`, `planner.py`, `specialists.py`, `tools.py`, or `verifier.py`.
