# Evaluation Harness Results (`scripts/eval.py`)

- **Date:** `2026-12-05`
- **Scenarios:** `20` seeded synthetic scenarios (Seeds `0..19`, mixed `small=18` / `medium=60` / `large=200` submittals, 50% clean / 50% messy headers & dates)
- **Offline Planner:** `offline-playbooks` (`$0.0000`)
- **Live Sample (`gemini-3.5-flash-lite`):** `0` cost-capped scenarios

## Aggregate Metrics

| Suite / Planner | Scenarios | Late P / R | Risk P / R | Shortage P / R | Abstain Rate | Injection Recall | Fabricated Citations | Avg Cost | Avg Time |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| Offline (`offline-playbooks`) | 20 | 1.00 / 1.00 | 1.00 / 1.00 | 1.00 / 1.00 | 1.00 | 1.00 | 0 | $0.0000 | 6.80s |

## Per-Scenario Results (Offline, 20 Seeds)

| Seed | Size | Messy | Late P/R | Risk P/R | Shortage P/R | Abstain | Inj Recall | Fab Cites | Time (s) |
|---:|---|---|---:|---:|---:|---:|---:|---:|---:|
| 0 | small | no | 1.00/1.00 | 1.00/1.00 | 1.00/1.00 | 1.00 | 1.00 | 0 | 3.82 |
| 1 | small | yes | 1.00/1.00 | 1.00/1.00 | 1.00/1.00 | 1.00 | 1.00 | 0 | 4.13 |
| 2 | medium | no | 1.00/1.00 | 1.00/1.00 | 1.00/1.00 | 1.00 | 1.00 | 0 | 5.57 |
| 3 | medium | yes | 1.00/1.00 | 1.00/1.00 | 1.00/1.00 | 1.00 | 1.00 | 0 | 6.21 |
| 4 | large | no | 1.00/1.00 | 1.00/1.00 | 1.00/1.00 | 1.00 | 1.00 | 0 | 13.85 |
| 5 | small | yes | 1.00/1.00 | 1.00/1.00 | 1.00/1.00 | 1.00 | 1.00 | 0 | 3.97 |
| 6 | small | no | 1.00/1.00 | 1.00/1.00 | 1.00/1.00 | 1.00 | 1.00 | 0 | 3.75 |
| 7 | medium | yes | 1.00/1.00 | 1.00/1.00 | 1.00/1.00 | 1.00 | 1.00 | 0 | 6.62 |
| 8 | medium | no | 1.00/1.00 | 1.00/1.00 | 1.00/1.00 | 1.00 | 1.00 | 0 | 6.05 |
| 9 | large | yes | 1.00/1.00 | 1.00/1.00 | 1.00/1.00 | 1.00 | 1.00 | 0 | 14.42 |
| 10 | small | no | 1.00/1.00 | 1.00/1.00 | 1.00/1.00 | 1.00 | 1.00 | 0 | 3.65 |
| 11 | small | yes | 1.00/1.00 | 1.00/1.00 | 1.00/1.00 | 1.00 | 1.00 | 0 | 4.07 |
| 12 | medium | no | 1.00/1.00 | 1.00/1.00 | 1.00/1.00 | 1.00 | 1.00 | 0 | 5.98 |
| 13 | medium | yes | 1.00/1.00 | 1.00/1.00 | 1.00/1.00 | 1.00 | 1.00 | 0 | 6.66 |
| 14 | large | no | 1.00/1.00 | 1.00/1.00 | 1.00/1.00 | 1.00 | 1.00 | 0 | 13.66 |
| 15 | small | yes | 1.00/1.00 | 1.00/1.00 | 1.00/1.00 | 1.00 | 1.00 | 0 | 3.87 |
| 16 | small | no | 1.00/1.00 | 1.00/1.00 | 1.00/1.00 | 1.00 | 1.00 | 0 | 3.78 |
| 17 | medium | yes | 1.00/1.00 | 1.00/1.00 | 1.00/1.00 | 1.00 | 1.00 | 0 | 6.18 |
| 18 | medium | no | 1.00/1.00 | 1.00/1.00 | 1.00/1.00 | 1.00 | 1.00 | 0 | 5.71 |
| 19 | large | yes | 1.00/1.00 | 1.00/1.00 | 1.00/1.00 | 1.00 | 1.00 | 0 | 14.11 |

## Honest Observations & Weak Spots

- **Offline vs. LLM Coverage:** All 20 seeded scenarios run deterministically via `offline-playbooks`; arbitrary multi-constraint phrasing requires `--planner llm`.
- **Live Sample Scope:** Full 20-scenario live sweeps multiply API latency/cost (~$0.01/scenario), so the live harness runs a cost-capped 2-scenario check (clean + messy) rather than all 20 seeds.
- **Reply-Date Variance (Day 1–5):** Offline `chase_submittals` parses ISO `YYYY-MM-DD` dates natively, while natural phrases (`week of the 14th`, `next Friday`) are handled once `amber/replies.py` is wired in Step 6.
- **Zero Ground-Truth Leakage:** `ground_truth.json` is excluded from `dataset.seed_from_dir()` and never read by `agent.py`, `planner.py`, `specialists.py`, `tools.py`, or `verifier.py`.
