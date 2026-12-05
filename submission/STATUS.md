# Amber Computer — Engineering & Submission Status

**Repository:** `https://github.com/gitprashanthub69/amber_computer` (`main`)  
**Track:** Track 01 — Amber General Intelligence (`1.1` + `1.2` + `1.3`), Kaya AI Grand Challenge (Students Division)  
**Last Verified:** `2026-12-05`  

---

## Accuracy Hardening & Upgrade Ledger (`2026-12-05`)

| Step | Scope | Status | Commit | Evidence / Notes |
| --- | --- | --- | --- | --- |
| Round 1 + 2 Baseline | Safety tag `round1-safe`, clean CLI/HTML brief renderer, parametric dataset (`small`/`medium`/`large`), messy CSV/XLSX ingestion (`data_alt/`), `eval.py`, `replies.py`, P50/P80 & working-day slack, JSON schema `1.0` + `pyproject.toml` | `done` | `c78cd9d`..`8d21fd5` | Tagged as `round1-safe2` on `main` (`8d21fd5`) prior to `accuracy-fixes` |
| Accuracy Fix 1 | Diagnosed `0.58` live Risk Recall / `0.58` Abstain Rate (`schedule_risk` called only on `>7d` late IDs; partial LLM omission); ranked `schedule_risk` deterministically, guided `input={}`, and merged ALL `schedule_risk` / `delivery_shortfall` results in `Agent._build_final_report` | `done` | `0acd51e` | Zero `ground_truth.json` leakage; preserves scoped queries and `SUB-008` / `D-006` escalations |
| Accuracy Fix 2 | Extracted `amber/workflows.py` and registered `chase_late_submittals` tool so live runs execute the exact same ETA parse, 3-tier ladder, 3-day cooldown, drafts, and individual `pending_approval` gate as offline playbooks | `done` | `5342e4a` | `0` emails sent before approval; crash/resume skips zero chases with `0` duplicates |
| Accuracy Fix 3 | Ran full 20-scenario live Gemini eval under `$1.00` cap (`$0.2145` total) & updated [`docs/EVAL.md`](../docs/EVAL.md) with real metrics, generator regression disclaimer, and weak spots | `done` | `31a4bb7` | Live Risk Recall **`0.58 -> 0.99`**, Live Abstain Rate **`0.58 -> 0.98`**, **`0`** fabricated citations across all 20 scenarios |
| Step 4 Freeze | Refreshed `outputs/examples/`, updated `README.md`, `CHANGELOG.md`, `submission/STATUS.md`, clean-clone reproduction (`32 passed in 87.37s`), secret scan, and merge | `done` | `546fb3c`..`8483644` | Tagged `round1-safe3` on `main` (`8483644`) prior to `scope-fixes` |
| Scope & Brief Clarity (`scope-fixes`) | Added dynamic `amber/scope.py` filtering + collapsed out-of-scope summary line, verdict/DO TODAY spec & conflict ranking, job vs workspace footer email counts, `Late: certain (date-based)` vs `Risk conf`, `Days vs needed` + `Float left` + vendor display names, `--day N` CLI flag & `"no events applied yet"` header; refreshed `outputs/examples/voltera_*` & `outputs/unseen/` | `done` | `a7d33fc`..`391373e` | Tagged `round1-safe4` on `main` (`391373e`) prior to `final-polish` |
| Coverage Check, Hygiene & Consistency (`final-polish`) | Added generic `_SOURCE_COVERAGE_RULES` (`amber/agent.py`), OOS prose hygiene & restatement deduplication (`amber/scope.py`, `amber/agent.py`), vendor-prefix-only verdicts (`amber/render.py`), max-1 consolidated `HUMAN` row in `DO TODAY`, full `100`-col layout with word-boundary `...`, and `docs/CONSISTENCY.md` 3-run study | `done` | `4b21db1`..HEAD | Verified **`43 passed in 93.38s`** on clean clone (`2fd7ef6`), `3/3` identical live Voltera core counts (`0` verifier fails), `0` secret hits |

---

## Latest Verification Results (`2026-12-05`)

1. **Test Suite (`.\.venv\Scripts\python.exe -m pytest -q tests`):**
   - Result: **`43 passed`** (`0` warnings via `pytest.ini`, `0` skipped).
   - Added in `final-polish`: `test_coverage_check_runs_skipped_specialist_with_scope`, `test_scope_hygiene_strips_oos_summary_needs_human_and_restatements`, `test_do_today_skips_redundant_human_rows_and_caps_at_one`, `test_word_boundary_truncation_and_full_100_col_vendor_item_names` (+ vendor exclusion assertions).
2. **Fresh Clean-Clone Verification (isolated clone of `final-polish` @ `2fd7ef6` + fresh venv + `pip install -r requirements.txt` + `pip install -e .`):**
   - `pytest -q tests`: **`43 passed in 93.38s`** (`0` warnings).
   - `run_demo.py --planner offline`: **`8.26s` (`8.60s` wrapper)**, `Emails actually sent: 12; duplicates: 0` (Job A Day 5; recovered Day-0 crash & `#69` Day-5 Northwind outage; `15` cumulative across Jobs A–C).
   - `python -m amber demo`: **`8.18s` (`8.47s` wrapper)**, `Emails actually sent: 12; duplicates: 0`.
   - `mcp_server.mcp.list_tools()`: **`8` tools** (`run_job`, `list_jobs`, `job_plan`, `pending_approvals`, `approve_action`, `job_status`, `action_log`, `advance_simulated_days`).
3. **Secret History & Env Hygiene Scan:**
   - `git log -p --all` regex scan (`AIza...`, `sk-...`, `AQ....`, `(GEMINI|ANTHROPIC|OPENAI)_API_KEY=<value>`): **`REAL_SECRET_HITS: 0 []`**.
   - `git ls-files .env`: empty (`.env` untracked/git-ignored); `.env.example` contains blank API keys.

---

## Live Gemini & 20-Scenario Evaluation (`2026-12-05`)

*(Configured default: `gemini-3.5-flash-lite`; during live runs `_call_with_retry` automatically fell back to `gemini-3.1-flash-lite` on transient `503`/`404` API errors. Both share `$0.10 / $0.40` per 1M input/output tokens in `amber/config.py`.)*

### 20-Scenario Eval Benchmark ([`docs/EVAL.md`](../docs/EVAL.md), `--max-cost-usd 1.00`)

| Suite / Planner | Scenarios | Late P / R | Risk P / R | Shortage P / R | Abstain Rate | Injection Recall | Fabricated Citations | Avg Cost | Avg Time |
| --- | ---: | --- | --- | --- | ---: | ---: | ---: | ---: | ---: |
| Offline (`offline-playbooks`, *regression check only*) | 20 | `1.00 / 1.00` | `1.00 / 1.00` | `1.00 / 1.00` | `1.00` | `1.00` | `0` | `$0.0000` | `7.83s` |
| Live LLM (`gemini-3.1-flash-lite`, total `$0.2145`) | 20 | `1.00 / 1.00` | `1.00 / 0.99` | `0.86 / 1.00` | `0.98` | `1.00` | `0` | `$0.0107` | `134.46s` |

- **Honest Note on Offline `1.00`:** Offline playbook scores validate deterministic regression stability against `amber/dataset.py`'s generator and are **not** an LLM accuracy claim.
- **Observed Live Weak Spots:** (1) On `6/20` seeds (`2, 3, 4, 9, 10, 17`), the LLM appended extra/non-canonical entries to `shortages`, lowering shortage precision to `0.50–0.79` (`0.86` avg) even though `Shortage R = 1.00`; (2) On `1/20` seeds (`seed=5`, messy `small`), the LLM passed a subset instead of `{}` to `schedule_risk` (`Risk R = 0.75`, `Abstain = 0.67` on that seed).

### Full 3-Job Demo, Voltera CLI & 4 Unseen General Jobs

- **Live Gemini 3-Job Demo (*prior `accuracy-fixes` baseline*, `outputs/examples/demo_run_llm.txt`, `gemini-3.1-flash-lite`):** `33` LLM calls, `189,390` input / `6,761` output tokens, estimated cost **`$0.021644`**, wall time **`249.77s`** (`245.025s` LLM). Sent **`8` emails (`0` duplicates, `0` skipped chases across Day 0 crash recovery)** with `SUB-006` rejected manually via gate; **`0` verifier failures** across Job 1 (`44/44` Day 5, `conf=0.65`), Job 2 (`9/9`, `conf=0.5`), and Job 3 (`55/55`, `conf=0.65`, caught Spec & Lead Time conflicts); blocked `EM-4-1` injection.
- **Offline Playbooks (`outputs/examples/demo_run_offline.txt`):** **`8.34s`** (`$0.0000`), **`15` workspace emails sent across Jobs A–C (`12` in Job A, `0` dupes)**, `EM-4-1` injection blocked, `0` verifier failures across Jobs 1–3 (`17/17` on Job 3).
- **Live Voltera Scoped CLI Query (`3/3` consistency runs, [`docs/CONSISTENCY.md`](../docs/CONSISTENCY.md), `gemini-3.1-flash-lite`, total `$0.014424` vs `$0.10` cap):** Best run (`Run 3`, `outputs/examples/voltera_report.json`): **`35.86s`** (`6` calls, `36,335` / `969` tokens, **`$0.004021`**), `confidence=0.55`, **`VERIFIED 40/40` (`verifier_failed=0`)**, `emails_sent_job=0`, **`1` schedule risk (`SUB-001`) + `1` spec non-compliance (`Q-01`) + `2` conflicts + `1` PO shortage (`PO-1001`) + `8` out-of-scope collapsed** (`3/3` identical core counts across Runs 1–3).
- **4 Unseen General Jobs ([`outputs/unseen/summary.json`](../outputs/unseen/summary.json), `gemini-3.1-flash-lite`, total `$0.02241`):** All `4` passed with **`verifier_failed=0`**: Job 1 (`$0.003549`, `40.61s`, `conf=0.65`, `51/51`), Job 2 (`$0.004525`, `44.23s`, `conf=0.65`), Job 3 (`$0.00845`, `53.36s`, `conf=0.9`, `25/25`, drafted notices in summary text with `pending_approvals=0`), Job 4 (`$0.005886`, `46.74s`, `conf=0.6`, `41/41`).

---

## Honest Scope & Untested Live Configurations

- **Other LLM backends:** `LLMPlanner` adapters for Anthropic Claude, OpenAI, and local Ollama (`amber/planner.py`) were verified with mocked tool loops in `tests/test_agent.py`, not against live Anthropic/OpenAI API keys or a running Ollama daemon.
- **Standalone CLI crash flag:** `amber.cli run --crash-after` is verified in automated tests (`test_llm_kill_and_restart_no_duplicates`, `test_chase_late_submittals_tool_live_loop_matches_offline_and_preserves_gate`) and live crash recovery is verified in `run_demo.py --planner llm` (`crash_after=5`), not invoked separately as a standalone CLI command against live Gemini.
- **Approval Web UI (`approvals-ui`):** Tested via automated HTTP `GET` + `POST` requests in `tests/test_agent.py`.
- **Synthetic Data Boundary:** All records in `data/` and `data_alt/` belong to synthetic **Project Alpha** (`*.example`), and outbound sends write locally to `workspace/sent.jsonl`. Planned connectors are listed in [`docs/ROADMAP.md`](../docs/ROADMAP.md).

---

## Quick Verification Commands (User Re-Run)

```bat
.venv\Scripts\python.exe -m pytest -q tests
.venv\Scripts\python.exe -m amber demo
.venv\Scripts\python.exe run_demo.py --planner offline
.venv\Scripts\python.exe -m amber run "Check deliveries against purchase orders" --planner offline --data-dir data_alt
.venv\Scripts\python.exe scripts/eval.py
```

---

## Remaining Manual Actions (GitHub UI, Video, Deck Placeholders, Devpost)

1. **GitHub Repository Description & Topics (`gh` CLI is not installed locally):**
   - Open `https://github.com/gitprashanthub69/amber_computer` -> click the gear icon next to **About**.
   - Set **Description** (e.g. `Restart-safe general construction procurement agent with human approval gates, output verification, and MCP`) and **Topics**: `hackathon`, `agents`, `mcp`, `construction`, `procurement`, `gemini`.
2. **Invite Collaborator (if still pending on GitHub):** Invite `Nisith-Naman` in GitHub Repository Settings -> Collaborators.
3. **Demo Video, Pitch Deck Placeholders, README Link & Devpost:**
   - Record the `<= 5:00` demo video using [`submission/VIDEO_SCRIPT.md`](VIDEO_SCRIPT.md) against the frozen demo.
   - Fill teammate names and video link on Slides 1 & 10 of [`docs/Amber_Computer_Pitch.pptx`](../docs/Amber_Computer_Pitch.pptx), then copy identically to root [`Amber_Computer_Pitch.pptx`](../Amber_Computer_Pitch.pptx).
   - Replace `Demo video: TBD` in [`README.md`](../README.md) with your published video URL.
   - Submit Track 01 (Students Division) on Devpost using [`submission/DEVPOST_TEXT.md`](DEVPOST_TEXT.md).
