# Changelog

All notable changes are recorded against verified code and test runs in this repository.

## v1.2.3 — 2026-12-08

### Hardened Consistency Checks & CI
- **Explicit Deck Skip Handling (`scripts/check_consistency.py`):** Never silently skips `docs/Amber_Computer_Pitch.pptx`; prints `DECK CHECK SKIPPED: <reason>` when `python-pptx` is missing or the deck cannot be parsed, exits `0` by default when repo checks pass, and exits `1` when `--require-deck` is set.
- **Dev Dependencies & CI Verification (`requirements-dev.txt`, `.github/workflows/tests.yml`):** Added `python-pptx>=1.0` to `requirements-dev.txt` and added `python scripts/check_consistency.py --repo-only` to CI.
- **Deck Consistency Unit Tests (`tests/test_check_consistency.py`):** Added `3` tests covering missing `python-pptx` skip output + `--require-deck` exit codes, fixture `.pptx` matching claims (`20/20 PASS`), and fixture `.pptx` wrong test count (`MISMATCH`).

### Measured
- **Automated suite (`python -m pytest -q tests` + `ruff check`):** **`111 passed`** (`104` fast + `7` `@pytest.mark.slow`, `0` failed, `0` skipped locally; `110 passed, 1 skipped` in minimal CI without Playwright) and zero lint warnings.

## v1.2.2 — 2026-12-07

### Quality, Evidence & Consistency (Feature Freeze)
- **Safety-Critical Failure Surfacing (`amber/agent.py`, `tools.py`, `state.py`, `verifier.py`, `security.py`, `approvals.py`, `inbox_import.py`, `documents.py`, `ingest.py`, `tests/test_failure_surfacing.py`)**: Audited every `except Exception` / bare `except`; eliminated silent swallowing across approval gate, outbox delivery, `security_sweep`, SQLite state writes, and verifier checks using narrowed exception types, stdlib `logging`, `status = "failed"`, verifier flags, and `needs_human` escalations (`5` injected failure tests).
- **Playwright Cockpit End-to-End Test (`tests/test_ui_e2e.py`)**: Added headless Chromium test driving the Swiss Amber Cockpit on a free port through quick job run, CSV & PDF Page 2 citations, single-action approve + reject with comments, Audit Trail inspection, What-If simulator, HTML brief export popup, and reload persistence with intact audit hash chain (`1 passed in 7.13s`; skips cleanly when Playwright/Chromium is absent in minimal CI).
- **Test Profiling & `@pytest.mark.slow` (`pyproject.toml`, `README.md`)**: Registered `@pytest.mark.slow` in `pyproject.toml`, marked the `7` slowest fuzz/scale/`xlarge`/Chromium/subprocess tests (`101` fast + `7` slow = `108` total; CI runs all `108` tests).
- **Judge Guide, Synthetic Data Provenance & CLI Version (`docs/JUDGE_GUIDE.md`, `docs/DATA.md`, `amber/__init__.py`, `amber/cli.py`, `pyproject.toml`)**: Added 1-page criteria walkthrough + troubleshooting + honest limits, full synthetic data & `.amber_eval/` isolation spec, `python -m amber --version` (`amber 0.2.0`), and complete package metadata.
- **Automated Consistency & Link Checkers (`scripts/check_consistency.py`, `scripts/check_links.py`, `tests/test_check_consistency.py`)**: Verified source-derived metrics against `README.md`, `docs/*.md`, and `docs/Amber_Computer_Pitch.pptx` (`13/13` repo checks `PASS`; `5` stale deck mismatches reported in `docs/VERIFICATION.md` without modifying the deck), verified all `56` local markdown links across `13` files resolve cleanly, extended `.gitignore`, and refreshed `outputs/examples/`.

### Measured
- **Live 5x Voltera PDF+CSV Consistency (`docs/CONSISTENCY.md`, `gemini-3.1-flash-lite` fallback under `$0.40` cap):** **`5/5`** completed for **`$0.039655`** total (`162.04s` total, `$0.0079` avg); identical across all `5/5` runs on `SUB-001` risk, `PO-1001:2` shortage, `Q-01` spec failure, `Q-01`/`Q-21` conflicts, and `EM-4-1` injection alert (`63/63` verifier checks on Runs 1–4; `67/68` on Run 5 after verifier caught a missing `evidence_span` on an LLM bullet).
- **Automated suite (`python -m pytest -q tests` + `ruff check`):** **`108 passed`** (`0` failed, `0` skipped) and zero lint warnings.

## v1.2.1 — 2026-12-07

### Added & Fixed
- **Deterministic Pre-Report Security Sweep (`amber/agent.py`, `amber/tools.py`, `amber/documents.py`, `amber/planner.py`, `amber/render.py`, `tests/test_security_sweep.py`)**: Enforced an idempotent `security_sweep` tool call (`reason="security sweep"`) before every final report (offline, LLM, chase workflow, and MCP `run_job`), scanning all visible inbox messages and all pages/metadata of attached and workspace documents even when the planner skips `read_inbox`, deduplicating alerts canonically into `security_alerts`, `needs_human`, and the brief's `SECURITY / TRUST` block.
- **Diagnostics Refinement (`amber/doctor.py`, `tests/test_doctor.py`)**: Downgraded missing optional packages (`rich`, `playwright`) and missing live API keys from `WARN` to `INFO` so `python -m amber doctor` reports `Status: PASS` whenever no warnings or failures exist.
- **Docs & Offline Example Sync (`README.md`, `docs/EVAL.md`, `docs/VERIFICATION.md`, `outputs/examples/`)**: Replaced the `"Zero fabrication"` tagline with the exact measured claim (`0` fabricated citations across `80` eval runs: `40` live Gemini + `40` offline in `docs/EVAL.md`), synchronized `README.md` metrics with `docs/EVAL.md`, `docs/CALIBRATION.md`, live outputs, and the `99`-test suite, and refreshed offline examples under `outputs/examples/`.

### Measured
- **Live Held-Out Re-Evaluation (`Seeds 20..39`, `gemini-3.1-flash-lite` fallback under `$0.60` cap):** **`20/20`** scenarios scored **`1.00 / 1.00`** across Late P/R, Risk P/R, Shortage P/R, Abstain Rate, and **`Injection Recall` (`1.00`, up from `0.75` on `v1.1`, matching offline)** with **`0` fabricated citations** (`$0.2569` total spend, `$0.0128` avg).
- **Automated suite (`python -m pytest -q tests` + `ruff check`):** **`99 passed`** (`0` failed, `0` skipped) and zero lint errors.

## v1.2.0 — 2026-12-06

### Added
- **Verbatim Evidence-Span Grounding (`schema_version: "1.1"`, `amber/verifier.py`, `amber/documents.py`, `amber/replies.py`, `amber/ui.py`)**: Extracted PDF/email fields carry `{field, source, text}` evidence spans checked for whitespace-normalized substring presence (`<= 0.4` cap + `needs_human` on ungrounded/missing spans), with Cockpit `<mark>` highlights in the source drawer (`/api/source?snippet=...`).
- **Tamper-Evident SHA-256 SQLite Audit Chain (`amber/state.py`, `amber/cli.py`, `amber/render.py`, `amber/ui.py`)**: Linked every `actions` row with canonical `prev_hash`/`hash` pointers (`GENESIS_HASH` root) and chain-head tracking, verified via `python -m amber verify-log [--job N]` and rendered on briefs/Cockpit UI (`Audit chain: intact (N rows)`).
- **Red-Team Security Suite & Parser/PDF Hardening (`tests/redteam/`, `docs/REDTEAM.md`, `amber/security.py`, `amber/documents.py`)**: Defended against zero-width Unicode obfuscation, Base64-encoded directives, multi-modifier recipient hijacking, secret exfiltration asks, CSV formulas, PDF `/Info` metadata payloads, white-on-white/invisible PDF streams (`pdf_hidden_text`), tool-call spoofs, and delimiter escapes (`14 / 14` blocked); hardened `amber/replies.py` (`DD/MM` ambiguity escalation, ranges, `EOM`/`COB`, partials, conditional approvals; `tests/test_replies_hardened.py`) and ran a 50-seed randomized CSV/XLSX fuzz mutator (`tests/test_fuzz_robustness.py`, `docs/ROBUSTNESS.md`).
- **Stdlib `.eml`/`.mbox` Inbox Importer & Idempotent Gated Acknowledgement Drafts (`amber/inbox_import.py`, `amber/workflows.py`, `amber/tools.py`, `tests/foreign_inbox/`, `tests/test_ack_drafts.py`)**: Imported multipart MIME/mbox mail, extracted PDF attachments safely, mapped entities (`python -m amber import-inbox`, `run --inbox-dir`), and drafted human-gated `reply_id`-keyed acknowledgement emails on firm vendor ETAs without weakening approval or duplicating across crashes/replays.
- **What-If Schedule Simulator, Print/PDF Brief Export, Diagnostics, Docker & Modular CI (`amber/specialists.py`, `specialists_mcp.py`, `amber/render.py`, `amber/doctor.py`, `Dockerfile`, `.github/workflows/tests.yml`)**: Added read-only `what_if_schedule` (CLI `whatif`, 6th MCP specialist tool, `/api/whatif` UI bar), print-friendly HTML/MD/PDF brief export (`python -m amber brief`, `/api/brief`), `python -m amber doctor`, `ground_truth.json` isolation under `.amber_eval/`, `scripts/make_screenshots.py`, `Dockerfile`/`.dockerignore`, split `tests/test_agent.py` into focused test modules, and added `ruff check` + `requirements-dev.txt` in CI.

### Measured
- **Automated suite (`python -m pytest -q tests` + `ruff check`):** **`95 passed`** (`0` failed, `0` skipped) and zero lint errors; **`14/14`** adversarial red-team cases blocked; **`20/20`** held-out live Gemini scenarios (`gemini-3.5-flash-lite`, `$0.3804` total) scored `1.00` Late/Risk/Shortage/Abstain with `0` fabricated citations (`0.75` Day-5 Injection Recall; `docs/EVAL.md`), with empirical calibration buckets and Brier scores (`0.0688` offline, `0.0653` live) documented in `docs/CALIBRATION.md`.

## v1.1.0 — 2026-12-06

### Added
- **Swiss Black-and-White Amber Cockpit UI (`amber/ui.py`, `python -m amber ui` / `approvals-ui`)**: Replaced the basic form page with a 3-column interactive operational dashboard supporting live/offline job execution, mid-job kill/resume testing, simulated Day `0 -> 3 -> 5` stepping, interactive clickable citation & PDF page provenance inspection (`/api/source`), single-action human approval gating (`/api/decide`), `.eml` outbox inspection (`/api/outbox`), and SQLite audit log tabs while preserving backward-compatible `GET /` and `POST /decide` endpoints.
- **Deterministic PDF Parsing & Citation Verification (`amber/documents.py`, `tools.py`, `specialists.py`, `verifier.py`, `dataset.py`)**: Added `pypdf`-backed multi-page PDF discovery/reading (`list_documents`, `read_document`), technical rating & exclusion extraction (`kAIC`, `NEMA`, lead days, prices, witness tests), `UNTRUSTED_DATA` prompt-injection framing for PDFs, `spec_compliance` PDF fallback when CSV columns are blank, `<file>.pdf:page N` bounds & numeric claim verification in `verifier.py`, and synthetic quote/submittal/packing-slip PDFs under `data/documents/`.
- **RFC-2822 `.eml` Durable Outbox (`amber/state.py`, `amber/tools.py`, `amber/agent.py`)**: Approval atomically commits a SQLite `outbox` row keyed by `action_id`; delivery writes `outbox/act_<id>_...eml` via atomic temp-file write + `_promote_temp_file` (`os.replace`) and appends `sent.jsonl` idempotently by `action_id` before committing `outbox='exported'` + `actions='done'` together. `_retry_failed_actions` reconciles both `failed`/`approved` actions and incomplete `queued` outbox rows with zero duplicate `.eml` or `sent.jsonl` entries across crashes at any step.
- **Condition-Recomputing Semantic Verifier & Shortage Safeguards (`amber/verifier.py`, `amber/agent.py`)**: Extended `_check_goal_semantics` to require actual `pending_approval`/`done` `send_email` statuses (rejecting `rejected`/`failed` actions even on non-approval goals), independently recompute PO date windows, partial vs. full delivery states, and missing findings against `deliveries.csv`, verify unreplied vendor claims against `inbox.jsonl`, reject mislabeled non-approved submittals, catch hallucinated shortages inside `findings`, expand `_SOURCE_COVERAGE_RULES` for PO/delivery queries, and allow valid empty-result summaries cleanly.
- **Track 1.2 + 1.3 Specialist MCP Server & Walkthrough (`specialists_mcp.py`, `scripts/mcp_client_demo.py`)**: Extracted the 4 specialists + `historical_lead_time` into a standalone 5-tool FastMCP stdio server, added `AMBER_SPECIALISTS_MCP=1` stdio routing inside `call_specialist`, and added an interactive multi-day MCP client walkthrough script.

### Measured
- **Automated suite (`python -m pytest -q tests`):** **`64 passed`** (`0` failed, including crashes after SQLite outbox enqueue, mid-`.eml.tmp` export, post-file-write/pre-SQLite commit, partial vs. full PO checks, rejected/failed non-approval reports, false-positive LLM shortages, and valid empty-result responses).
- **Live Gemini (`gemini-3.5-flash-lite`):**
  - Cross-document Voltera query (`PDF + CSV`, Day 5): `66/66` verifier checks (`0` failed, `12` calls, `$0.0117`, `13.4s`), explicitly citing `Q-01_Voltera_Switchgear_Co_Quote.pdf:page 2`, `SUB-001_Voltera_Switchgear_Co_Submittal.pdf:page 1`, and `Packing_Slip_PO-1001.pdf:page 1`.
  - Live crash-after-2 restart & partial approval replay: `35/35` verified, `0` duplicates (`7` calls, `$0.0050`, `9.8s`).
  - Live `data_alt` messy CSV + `.xlsx` deliveries: `9/9` verified (`4` calls, `$0.0021`, `5.1s`).
  - Refreshed 3-job multi-day live demo (`outputs/examples/demo_run_llm.txt`): Job 1 `45/45`, Job 2 `23/23`, Job 3 `60/60` (`45` calls, `$0.0403`, `137.2s`, `9` sent, `0` duplicates).
  - Live stdio MCP walkthrough (`scripts/mcp_client_demo.py --planner llm` with `AMBER_SPECIALISTS_MCP=1`): `35/35` verified, approved via MCP, resumed Day 3 diff cleanly.

## v1.0.0 — 2026-12-06

### Added
- `dedupe_needs_human` in `amber/scope.py`, wired into `amber/agent.py` and `amber/render.py`, collapsing near-identical escalations on `(entity_id, issue_type)` while retaining the more detailed message and preserving distinct issues per entity (`49` tests passing).
- `_wrap_comma_items` in `amber/render.py` to wrap out-of-scope risk summaries at whole-item boundaries within 100 columns (`51` tests passing).
- Clean stdio startup banner (`"Amber MCP server ready (stdio, 8 tools); waiting for client"` on `stderr`), `KeyboardInterrupt` exit without stack traces in `mcp_server.py`, and MCP usage notes in `README.md` (`52` tests passing).
- `_ApprovalsHTTPServer` in `amber/approvals.py` (`SO_EXCLUSIVEADDRUSE` on Windows) so `approvals-ui` prints `"Port <N> busy; try --port <N+1>"` and exits nonzero on occupied ports (`53` tests passing).
- Semantic goal verification in `amber/verifier.py` (`_check_goal_semantics`) and clearer approval/date-window instructions in `amber/tools.py` & `amber/planner.py`, rejecting `draft_email` bypasses of `"pending approval"` requests and date-window reversals (`next` -> `last`), backed by regression tests (`55` tests passing) and refreshed `outputs/unseen/` live results (`207/207` verified checks across 4 jobs, `4` pending approvals queued on Job 3).
- Packaged `mcp_server` in `pyproject.toml` (`py-modules = ["mcp_server"]`) and configured `.github/workflows/tests.yml` (`python -m pytest -q tests`).
- Clean verification summary in `docs/VERIFICATION.md`, final pitch deck (`docs/Amber_Computer_Pitch.pptx` and `docs/Amber_Computer_Pitch.pdf`), and refreshed offline examples under `outputs/examples/`.

### Fixed
- Stripped duplicated leading prefix/words in `_shorten_why` and `findings` formatting before truncation so `DO TODAY` never shows repeated wording (`50` tests passing).

### Measured
- **Clean-clone verification:** `53 passed in 130.83s` (`pytest -q tests`), offline demo `10.06s` (`12` sent, `0` duplicates), `python -m amber demo` `10.05s`, `8` MCP tools verified, `0` leaked secrets across git history.

## v0.2.4 — 2026-12-06

### Added
- Package-scoped regression coverage alongside vendor-scoped and project-wide jobs in `tests/test_agent.py`.
- Three foreign-format procurement registers under `tests/foreign_data/` (parenthetical/table-scoped headers, multi-sheet `.xlsx` PO/delivery tabs, CPM float derivation without `float_days`, UOM normalization, and in-place row-preserving CSV updates; `46` tests passing, documented in `docs/ROBUSTNESS.md`).
- `size="xlarge"` (`1,000` submittals) benchmark mode in `amber/dataset.py`, `--seed-start` / `--seed-count` / `--append-held-out` options in `scripts/eval.py`.

### Fixed
- Enforced `shortages` strictly from `delivery_shortfall` specialist outputs in `amber/agent.py`.
- Added `504 DEADLINE_EXCEEDED`, timeout, fast `404` model fallback, and `retryDelay`-aware backoff in `amber/planner.py`.
- Eliminated O(N^2) per-row `approval_context()` lookups in `amber/render.py`, added read caching in `amber/specialists.py` and `amber/verifier.py`, configured SQLite WAL mode in `amber/state.py`, and capped rendered `RISKS`/`NEEDS YOUR DECISION` tables at 15 rows with count summaries.

### Measured
- **Held-out live evaluation (`Seeds 20..39`, `gemini-3.5-flash-lite`):** `1.00 / 1.00` Precision/Recall across Late, Risk, and Shortage, `1.00` Abstain Rate, `1.00` Injection Recall, `0` fabricated citations (`$0.3524` total, `77.93s` avg, documented in `docs/EVAL.md`).
- **Held-out offline regression (`Seeds 20..39`):** `1.00 / 1.00` across all metrics (`$0.0000`, `9.49s` avg).
- **1,000-submittal `xlarge` scale (`seed=99`):** `30.93s` offline (`1,533/1,533` verified) and `54.89s` live `gemini-3-flash-preview` (`2,204/2,204` verified, `201` risks, `65` rendered lines).
- **5-run live demo check (`docs/CONSISTENCY.md`):** Run 1 passed (`$0.0309`, `41` calls, `8` sent, `0` duplicates, `0` verifier failures); Runs 2–5 hit the earlier key's Free Tier `500` RPD `429 RESOURCE_EXHAUSTED` quota limit.

## v0.2.3 — 2026-12-05

### Added
- Generic `_ensure_source_coverage` check in `amber/agent.py` executing skipped domain specialists cleanly within job scope.
- Out-of-scope filtering on `summary` and `needs_human` prose plus explicit vendor precedence rules in `amber/scope.py`.
- 100-column brief formatting improvements (`Vendor: counts` verdicts, deduplicated `HUMAN` rows, full display names, word-boundary truncation) in `amber/render.py`.

### Measured
- **Voltera 3-run live consistency (`gemini-3.1-flash-lite`, `docs/CONSISTENCY.md`):** `3/3` identical core results (`1` schedule risk, `1` spec failure `Q-01`, `2` conflicts, `1` PO shortage, `0` verifier failures, `$0.0144` total across 3 runs; `43` tests passing).

## v0.2.2 — 2026-12-05

### Added
- Dynamic job scope filtering (`amber/scope.py`) with structured `scope` fields in `amber/tools.py` / `amber/planner.py` and collapsed out-of-scope summaries in briefs.
- `--day N` CLI flag in `amber/cli.py`, `"no events applied yet"` Day 0 status line in `amber/events.py`, `"float_left_days"` in `amber/specialists.py`, and job vs. workspace email footer totals in `amber/render.py`.

### Fixed
- Surfaced spec non-compliance and specialist conflicts in `VERDICT` and `DO TODAY` (`amber/render.py`), separated `Late: certain (date-based)` facts from forecast confidence (`docs/CONFIDENCE.md`), and resolved full vendor display names (`39` tests passing).

## v0.2.1 — 2026-12-05

### Added
- Deterministic `chase_late_submittals` workflow in `amber/workflows.py` and `amber/tools.py`, routing every outbound send individually through `Agent.execute`.

### Fixed
- Deterministic ordering in `schedule_risk` and full specialist merging in `Agent._build_final_report` so partial LLM summaries do not drop findings or invent slack values.

### Measured
- **20-scenario dev live evaluation (`Seeds 0..19`, `gemini-3.1-flash-lite`, `docs/EVAL.md`):** Live Risk Recall `0.99`, Abstain Rate `0.98`, Late P/R `1.00 / 1.00`, Shortage `0.86` P / `1.00` R, Injection Recall `1.00`, `0` fabricated citations (`$0.2145` total, `$0.0107` avg).

## v0.2.0 — 2026-12-05

### Added
- Report JSON Schema (`docs/report.schema.json`, `docs/OUTPUT_SCHEMA.md`, `schema_version: "1.0"`).
- Packaged entrypoints (`amber/__main__.py`, `amber/demo.py`, `pyproject.toml`) supporting `python -m amber demo` and `pip install -e .`, plus `docs/ROADMAP.md`.
- Ranked `DO TODAY` brief tables, Markdown/HTML brief exports (`amber/render.py`), 3-tier vendor escalation ladder (`amber/planner.py`), P50/P80 historical lead times, and holiday-aware `working_slack_days`.
- Deterministic vendor reply parser (`amber/replies.py`), messy `.csv`/`.xlsx` ingestion (`amber/ingest.py`, `data_alt/`), parametric dataset generator (`amber/dataset.py`), and 20-scenario evaluation harness (`scripts/eval.py`).

## v0.1.0 — 2026-12-05

### Added
- SQLite crash-safe state (`actions`, `plan_steps`, `meta`), idempotency-keyed outbox deduplication (`sent.jsonl`), human approval gate (`pending_approval`, CLI & localhost UI `amber/approvals.py`), transient outage recovery, multi-provider planner (`anthropic`, `gemini`, `openai`, `ollama`, `offline`), 4 construction specialists, deterministic verifier (`amber/verifier.py`), prompt-injection guard (`amber/security.py`), day-over-day diff (`amber/diff.py`), 8-tool MCP server (`mcp_server.py`), and 4-job live unseen validation (`outputs/unseen/summary.json`, `0` verifier failures).
