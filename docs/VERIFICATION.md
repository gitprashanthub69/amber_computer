# Verification Summary & Known Limits

## Latest Clean-Clone Verification

Verified in an isolated virtual environment (`2026-12-07`):

- **Environment setup:** `pip install -r requirements.txt` and `pip install -e .`
- **Static lint (`ruff check amber tests scripts mcp_server.py specialists_mcp.py run_demo.py`):** **`All checks passed!`** (`0` errors across `[tool.ruff.lint]` bug/import rules)
- **Automated test suite (`python -m pytest -q tests`):** **`105 passed`** (`0` failed, `0` skipped in `500.59s` [`553.43s` with `--durations=15`]; fast path `pytest -q -m "not slow" tests` runs **`98 passed, 7 deselected in 377.57s`**, skipping `@pytest.mark.slow` fuzzing/`xlarge`/multi-seed-eval/multi-subprocess-MCP/Chromium-E2E tests registered in `pyproject.toml`; CI runs all `105` tests; includes transactional SQLite outbox crash recovery, failure-surfacing injection tests, deterministic pre-report `security_sweep` across inbox + attached docs, partial/full PO & empty-result semantic checks, `.amber_eval/` ground-truth workspace isolation, verbatim evidence-span grounding, SHA-256 audit hash-chain tamper/deletion detection, `14/14` adversarial red-team attacks, `.eml`/`.mbox` inbox import, `50`-seed randomized CSV/XLSX fuzzing, `what_if_schedule`, HTML/MD/PDF brief export, idempotent gated ack drafts, and `amber doctor`)
- **Offline multi-day demo (`python run_demo.py --planner offline` and `python -m amber demo`):** exit `0`, `Emails actually sent: 15; duplicates: 0` (`18` workspace emails across Jobs A–C including gated reply acknowledgements, `0` duplicates, `EM-4-1` injection flagged by `security_sweep` across Day-5 jobs, `Audit chain: intact (158 rows)`)
- **Diagnostics (`python -m amber doctor` & `python -m amber verify-log`):** exit `0`, `Status: PASS` (`INFO` for missing optional packages or missing API key), `Audit chain: intact (158 rows)`
- **MCP servers (`mcp_server.py` & `specialists_mcp.py`):** **`8` orchestrator tools** + **`6` specialist tools** verified over live JSON-RPC stdio (`tests/test_mcp_and_ui.py`, `tests/test_whatif.py`, and `scripts/mcp_client_demo.py`)
- **Amber Web Cockpit (`python -m amber ui --port 8765`):** Verified via automated HTTP API tests (`/api/state`, `/api/run` crash & resume, `/api/decide`, `/api/advance`, `/api/source` CSV/PDF/inbox provenance & traversal guard, `/api/outbox`), end-to-end headless Chromium automation (`tests/test_ui_e2e.py`: **`1 passed in 7.13s`** driving quick job run, CSV + PDF Page 2 citations, approve + reject with comments, Audit Trail, What-If simulator, Brief HTML export, and reload persistence with intact hash chain; **optional in CI**, skips cleanly when Playwright/Chromium is unavailable), and live visual review (`1440x900`).
- **Git history secret & env scan (`git log -p --all`, `git ls-files .env`):** **`0` leaked secrets** across commit history; `.env` untracked and `.env.example` free of real keys

---

## Live vs. Mocked Coverage

### Verified Live on Google Gemini
- **Refreshed 3-Job Multi-Day Demo (`outputs/examples/demo_run_llm.txt`, `gemini-3.5-flash-lite`):** `45` calls (`$0.0403`, `137.2s`), `0` verifier failures (Job 1 `45/45`, Job 2 `23/23`, Job 3 `60/60`), `9` workspace emails sent, `0` duplicates, `EM-4-1` injection blocked.
- **Voltera Cross-Document Audit (`PDF + CSV`, `outputs/examples/voltera_report.json`):** `12` calls (`$0.0117`, `13.4s`), `66/66` verified checks (`0` failed), citing `Q-01_Voltera_Switchgear_Co_Quote.pdf:page 2`, `SUB-001_Voltera_Switchgear_Co_Submittal.pdf:page 1`, and `Packing_Slip_PO-1001.pdf:page 1`.
- **Live Crash-After-2 Restart & `data_alt` Generalization (`gemini-3.5-flash-lite`):** Live crash/restart resumed cleanly (`35/35` verified, `0` dupes, `$0.0050`, `9.8s`); live `data_alt` messy CSV + `.xlsx` run passed (`9/9` verified, `$0.0021`, `5.1s`).
- **Live Stdio MCP Walkthrough (`scripts/mcp_client_demo.py --planner llm` + `AMBER_SPECIALISTS_MCP=1`):** Orchestrator (`mcp_server.py`) called specialists over real MCP stdio (`specialists_mcp.py`), paused behind the approval gate (`35/35` verified), approved via MCP, and resumed Day 3 diff (`22` logged actions).
- **20-Scenario Dev Evaluation (`Seeds 0..19`, `gemini-3.1-flash-lite`):** Late `1.00 / 1.00`, Schedule Risk `1.00 / 0.99`, PO Shortage `0.86 / 1.00`, Abstain `0.98`, Injection Recall `1.00`, `0` fabricated citations (`$0.2145` total; details in [EVAL.md](EVAL.md)).
- **20-Scenario Held-Out Evaluation (`Seeds 20..39`, `v1.2.1`, `gemini-3.1-flash-lite`):** **`1.00 / 1.00`** across Late, Schedule Risk, PO Shortage, Abstain Rate, and **`Injection Recall` (`1.00`, matching offline)** with **`0` fabricated citations** for `$0.2569` total (`20..26` `$0.0844` + `27..39` `$0.1727` after a transient local DNS drop before `seed=27`; [EVAL.md](EVAL.md)). Earlier `v1.1` (`gemini-3.5-flash-lite`, `$0.3804`) had `0.75` Day-5 Injection Recall before `security_sweep`.
- **`xlarge` 1,000-Submittal Benchmark (`gemini-3-flash-preview`):** `54.89s` across `8` API calls (`2,204 / 2,204` verifier checks passed, `201` risks, `65` rendered lines).
- **Consistency & Unseen Queries:** `5/5` fresh-workspace Voltera PDF+CSV live runs (`gemini-3.1-flash-lite`, `$0.0397` total; [CONSISTENCY.md](CONSISTENCY.md)) matched identically on `SUB-001` risk, `PO-1001:2` shortage, `Q-01` spec non-compliance, `Q-01`/`Q-21` conflicts, and `EM-4-1` security sweep (`63/63` verifier pass on Runs 1–4, `67/68` on Run 5 where verifier caught and flagged a missing `evidence_span` on an LLM-authored finding). Separately, `4/4` unseen general jobs (`gemini-3.5-flash-lite`, `$0.0169` total; [outputs/unseen/summary.json](../outputs/unseen/summary.json)) passed `207/207` verifier checks (`0` failed, Job 3 queued `4` `send_email` actions into `pending_approvals`).
- **Gemini Quota Notes:** In `v1.1`, held-out `Seeds 20..39` succeeded `20/20` cleanly on `v1.2.1` after updating the API key (`$0.2569` total); empirical bucket reliability & Brier score metrics (`0.0688` offline, `0.0653` live) are in [CALIBRATION.md](CALIBRATION.md).

### Verified via Mocked Adapters & Automated Tests Only
- **Other LLM Providers:** Anthropic Claude, OpenAI, and local Ollama adapters in `amber/planner.py` share the `LLMPlanner` loop and are tested with scripted mock responses in `tests/test_core_agent.py`, not against live paid Anthropic/OpenAI keys or a local Ollama server.
- **Single-Job Demo Artifacts Refresh on `v1.2.1`:** `outputs/examples/demo_run_llm.txt`, `outputs/examples/voltera_report.json`, and `outputs/unseen/` remain from live Gemini `v1.0`/`v1.1` runs (`demo_run_offline.txt`, `report_job1.json`, `report_job3.json`, `action_log_job1.jsonl` are refreshed on `v1.2.1`).
- **Docker Container Packaging:** Added multi-layer `Dockerfile` and `.dockerignore`; **not built locally: Docker daemon unavailable** on the verification Windows host.

---

## Known Limits

- **Synthetic Datasets & PDFs:** Records in `data/`, `data/documents/`, `data_alt/`, and `tests/foreign_data/` are synthetic project fixtures using fictional `.example` vendor addresses.
- **Text-Searchable PDFs Only:** `amber/documents.py` uses `pypdf` for deterministic page-by-page extraction of searchable PDFs; scanned image-only drawing sheets and camera packing-slip photos require vision/OCR ([ROADMAP.md](ROADMAP.md)).
- **Simulated Outbox:** `send_email` records approved messages to `workspace/sent.jsonl` and exports RFC-2822 `.eml` files in `workspace/outbox/` rather than live SMTP/IMAP or Microsoft Graph mailboxes.
- **Offline Fallback:** `OfflinePlanner` covers 3 deterministic playbooks for keyless demos and CI; open-ended natural-language jobs require `--planner llm`.

---

## Error-Handling & Failure-Surfacing Policy

Across safety-critical modules (`agent.py`, `tools.py`, `state.py`, `verifier.py`, `security.py`, `approvals.py`, `inbox_import.py`, `documents.py`, `ingest.py`):

- **Never swallow critical failures:** Errors in the human approval gate, outbox delivery, `security_sweep`, verifier checks, or SQLite state transactions are either narrowed, logged with Python stdlib `logging`, escalated (`needs_human`, `action.status = "failed"`, verifier failure flags), or re-raised cleanly after rollback.
- **Explicit failure surfacing:** Corrupt PDF pages preserve surrounding pages while surfacing `Document/security read error (...)` and invalid PDF citation checks; unreadable `inbox.jsonl` marks `security_sweep`/`read_inbox` as `failed` and adds a `needs_human` item; failed `send_email` outbox deliveries remain `queued` (no orphan `.eml`/`sent.jsonl`) and escalate in `needs_human`; corrupt `sent.jsonl` or `ingestion_log.json` emits ingestion warnings; invalid submittal `due_date` in `approval_context` surfaces `unknown (invalid due_date ...)` to the reviewer.
- **Test coverage:** Verified in `tests/test_failure_surfacing.py`.
