# Changelog

All notable changes are recorded strictly against verified code and test runs in this repository.

## Round 2 Readiness Upgrades (`v0.2.0` — branch `round1-upgrades`)

- **Output Schema Contract & Package Entrypoints**
  - Added explicit `"schema_version": "1.0"` on every report in `amber/agent.py`.
  - Documented and codified the JSON Schema in [`docs/report.schema.json`](docs/report.schema.json) and [`docs/OUTPUT_SCHEMA.md`](docs/OUTPUT_SCHEMA.md), enforced by `jsonschema` validation tests across Agent, Offline, and MCP outputs.
  - Added [`amber/demo.py`](amber/demo.py), [`amber/__main__.py`](amber/__main__.py), CLI `demo` subcommand, and [`pyproject.toml`](pyproject.toml) so `python -m amber demo`, `python -m amber run "<goal>" --data-dir X`, and `pip install -e .` work cleanly.
  - Added [`docs/ROADMAP.md`](docs/ROADMAP.md) distinguishing implemented Round 1/2 capabilities from post-submission integrations.
- **Daily Brief Ranking, Escalation Ladder & Historical Lead Times (`2251f88`)**
  - Ranked **DO TODAY** items in [`amber/render.py`](amber/render.py) by schedule impact (`delays_activity` -> `consumes_float` -> `conflicts` -> `shortages` -> manual), adding owners, drafts, and row/email sources within `<100` ASCII columns.
  - Added 3-tier vendor chase wording ladder and 3-day reply cooldown in [`amber/planner.py`](amber/planner.py).
  - Added P50/P80 historical lead times from `history.csv` (explicit `< 3` samples abstention/escalation) and holiday-aware `working_slack_days` alongside calendar `slack_days` in [`amber/config.py`](amber/config.py) and [`amber/specialists.py`](amber/specialists.py).
- **Robust Vendor Reply Parser (`02824a9`)**
  - Added [`amber/replies.py`](amber/replies.py) extracting ISO dates, `"week of the 14th"`, `"next Friday"`, `"2 weeks after approval"`, partial quantities (`"8 of 12 now, rest later"`), OOO ignores, and wrong-sender ignores + alerts, wired into `read_inbox` and `OfflinePlanner`.
- **Multi-Seed Evaluation Harness (`40cca63`)**
  - Added [`scripts/eval.py`](scripts/eval.py) scoring 20 clean + messy scenarios (`small`/`medium`/`large`) against hidden `ground_truth.json`, plus [`docs/EVAL.md`](docs/EVAL.md).
- **Messy Spreadsheet Ingestion (`07b9a34`)**
  - Added [`amber/ingest.py`](amber/ingest.py) supporting `.csv` + `.xlsx`, synonym + optional LLM header mapping, ambiguous date normalization, fuzzy vendor matching, duplicate/blank handling, logged human warnings, `--data-dir` / `--messy` CLI flags, and synthetic [`data_alt/`](data_alt/).
- **Parametric Dataset & Multi-Package Quotes (`fdc384d`)**
  - Expanded [`amber/dataset.py`](amber/dataset.py) with seeded `build(dest, seed, size=...)`, PO edge cases (partials, over-delivery, duplicate PO lines, damaged crates, orphans), 4 procurement packages, generic `spec_compliance` + `package_conductor`, `history.csv`, hidden `ground_truth.json`, and expanded prompt-injection variants.
- **Clean CLI & HTML Brief Renderer (`a20900d`)**
  - Added [`amber/render.py`](amber/render.py) generating `<100`-char ASCII briefs, standalone Markdown/HTML exports (`outputs/brief_job_*.{md,html}`), interactive approval cards, and `brief_text` in MCP `job_status`.

## Round 1 Baseline (`v0.1.0` — commit `c78cd9d`)

- Crash-safe SQLite execution state (`actions`, `plan_steps`, `meta`), transactional outbox deduplication (`sent.jsonl`), human approval gate (`pending_approval`, CLI & localhost UI `amber/approvals.py`), transient tool outage recovery, 4-provider planner (`anthropic`, `gemini`, `openai`, `ollama`, `offline`), 4 deterministic construction specialists, citation/arithmetic verifier (`amber/verifier.py`), prompt-injection firewall (`amber/security.py`), day-over-day diffs (`amber/diff.py`), 8-tool MCP server (`mcp_server.py`), and live Gemini unseen 4-job validation (`outputs/unseen/summary.json`, `0` verifier failures).
