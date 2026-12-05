# Changelog

All notable changes are recorded strictly against verified code and test runs in this repository.

## Coverage Check, Hygiene & Consistency Polish (`v0.2.3` — branch `final-polish`)

- **Generic Source Coverage Check (`4b21db1`, [`amber/agent.py`](amber/agent.py))**
  - Added `_ensure_source_coverage` with declarative `_SOURCE_COVERAGE_RULES` comparing named/implied sources (`submittals`, `schedule`, `specs`, `quotes`, `purchase orders`, `deliveries`, `inbox`) against completed tools and running skipped deterministic specialists scoped to the job with `reason="coverage check"`.
- **Scope Hygiene & Precedence (`268e785`, `d4c274e`, [`amber/scope.py`](amber/scope.py), [`amber/agent.py`](amber/agent.py))**
  - Filtered out-of-scope sentences/clauses from LLM `summary` and `needs_human` prose into out-of-scope counts, deduplicated `needs_human` restatements of structured findings, and enforced explicit vendor scope precedence over incidental package adjacency.
- **Verdict, DO TODAY & 100-Col Brief Polish (`0f35679`, `2c8bfc2`, `e0db7af`, [`amber/render.py`](amber/render.py))**
  - Scoped verdicts show clean `Vendor: counts` format without trailing ID lists; `DO TODAY` suppresses duplicate `HUMAN` rows for already-listed items and caps unlisted items at 1 consolidated `HUMAN` row; expanded layout to full `100` columns with smart `Why` shortening, full vendor/item display names, and word-boundary `...` truncation.
- **3-Run Live Consistency Study ([`docs/CONSISTENCY.md`](docs/CONSISTENCY.md)):** Verified `3/3` identical core counts (`1` risk, `1` spec fail `Q-01`, `2` conflicts, `1` PO shortage, `0` verifier failures, `$0.0144` total across 3 runs) and saved Run 3 to `outputs/examples/voltera_*` (`43` passing tests).

## Scope Filtering, Risk & UX Clarity (`v0.2.2` — branch `scope-fixes`)

- **Dynamic Job Scope Filtering & Collapsed Out-of-Scope Reporting (`a7d33fc`)**
  - Added [`amber/scope.py`](amber/scope.py) and structured `scope` fields on `update_plan` / `finish_job` (`amber/tools.py`, `amber/planner.py`).
  - Updated `Agent._build_final_report` in [`amber/agent.py`](amber/agent.py) to merge only specialist risks, shortages, conflicts, and escalations matching the job's scope while preserving unscoped project-wide jobs and emitting `"other_project_risks_out_of_scope"` (plus one collapsed summary line in ASCII/HTML briefs).
- **Verdict & DO TODAY Conflicts / Spec Ranking (`f882693`)**
  - Updated `_plain_verdict` and `_build_do_today` in [`amber/render.py`](amber/render.py) so spec non-compliance (e.g., `Q-01`) and specialist conflicts appear in both `VERDICT` and ranked `DO TODAY` items.
- **Job vs Workspace Email Footer & Lateness Certainty Semantics (`232fc55`, `6c8e303`)**
  - Split brief footers into `Emails sent this job: N | workspace total: M | duplicates: 0` (read-only jobs report `0`).
  - Separated deterministic `Late: certain (date-based)` facts from schedule risk forecast confidence (`Risk conf`) in `DO TODAY`, approval cards (`amber/approvals.py`), and [`docs/CONFIDENCE.md`](docs/CONFIDENCE.md).
- **Risk Table Clarity, Vendor Display Names & `--day N` CLI (`e6a905d`, `803aa45`)**
  - Added `"float_left_days"` in [`amber/specialists.py`](amber/specialists.py), renamed `"Slack"` -> `"Days vs needed"` + `"Float left"`, resolved full vendor display names from workspace tables, widened `DO TODAY` `Item`/`Why` columns within `96` cols, added `--day N` to `amber.cli run` (`amber/cli.py`), and surfaced `"no events applied yet"` on un-advanced workspaces (`amber/events.py`).
- **Verification (`39` pytest tests, live Voltera & 4 unseen jobs):** Refreshed `outputs/examples/` (`voltera_*`, `demo_run_offline.txt`) and `outputs/unseen/` (`verifier_failed=0` across all jobs).

## Accuracy & Live-Eval Hardening (`v0.2.1` — branch `accuracy-fixes`)

- **Specialist Single Source of Truth & Risk Recall Fix (`0acd51e`)**
  - Ranked `schedule_risk` output deterministically in [`amber/specialists.py`](amber/specialists.py) (`delays_activity` -> `consumes_float` -> `unknown` -> `ok`, ascending slack) and instructed callers via [`amber/tools.py`](amber/tools.py) & [`amber/planner.py`](amber/planner.py) to pass `input={}` for project-wide schedule risk instead of restricting to `>7d` late IDs.
  - Updated `Agent._build_final_report` in [`amber/agent.py`](amber/agent.py) to deterministically merge all `schedule_risk`-flagged risks, `SUB-008` missing-data escalations, and `delivery_shortfall` shortages/unmatched deliveries/anomalies from SQLite action results so partial LLM summaries never drop findings or invent slack values.
- **Deterministic Chase Sub-Workflow Tool (`5342e4a`)**
  - Extracted shared [`amber/workflows.py`](amber/workflows.py) and registered `chase_late_submittals` in [`amber/tools.py`](amber/tools.py) / [`amber/agent.py`](amber/agent.py), routing every outbound `send_email` individually through `Agent.execute` (`pending_approval` gate preserved, crash-safe & idempotent) while eliminating skipped chases and duplicated logic.
- **20-Scenario Live Gemini Evaluation (`31a4bb7`, [`docs/EVAL.md`](docs/EVAL.md))**
  - Executed all `20/20` seeded scenarios (`small`/`medium`/`large`, clean/messy) against live Gemini under a `$1.00` cost cap (`$0.2145` total): **Live Risk Recall `0.58 -> 0.99`**, **Live Abstain Rate `0.58 -> 0.98`**, **Late P/R `1.00/1.00`**, **Shortage R `1.00` (`0.86` P)**, **Injection Recall `1.00`**, **`0` fabricated citations**. Added explicit generator regression disclaimer and weak-spot analysis in [`docs/EVAL.md`](docs/EVAL.md).

## Round 2 Readiness Upgrades (`v0.2.0` — commit `8d21fd5`)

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
