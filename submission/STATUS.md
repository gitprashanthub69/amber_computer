# Amber Computer — Engineering & Submission Status

**Repository:** `https://github.com/gitprashanthub69/amber_computer` (`main`)  
**Track:** Track 01 — Amber General Intelligence (`1.1` + `1.2` + `1.3`), Kaya AI Grand Challenge (Students Division)  
**Last Verified:** `2026-12-05`  

---

## Upgrade Sprint Ledger (`2026-12-05`)

| Step | Scope | Status | Commit | Evidence / Notes |
| --- | --- | --- | --- | --- |
| Step 0 | Safety tag `round1-safe` on clean `main` & `round1-upgrades` working branch | `done` | `c78cd9d` | Tag `round1-safe` pushed on `origin` before Round 2 upgrades |
| Step 1 | Round 1 hardening (`schedule_risk` unambiguous field names, citation repair/escalation, deck copy in root, `pytest.ini`, top `Submission` section in `README.md`) | `done` | `7754ae6`..`c78cd9d` | Verified prior baseline cleanly before starting `round1-upgrades` |
| Step 2 | `<100`-char ASCII/rich brief renderer (`amber/render.py`), UTF-8 stdio guard, Markdown & zero-external-asset HTML exports, CLI/MCP integration | `done` | `a20900d` | Outputs `outputs/brief_job_*.{md,html}`, approval cards, and `brief_text` in MCP `job_status` |
| Step 3 | Parametric dataset (`small=18`, `medium=60`, `large=200`), multi-package quotes (`PKG-SG480`/`CHILLER`/`GEN`/`UPS`), PO edge cases, `history.csv`, hidden `ground_truth.json`, unlabeled injections | `done` | `fdc384d` | Generic multi-package `spec_compliance` + `package_conductor`; zero ground-truth leakage |
| Step 4 | Messy CSV/XLSX ingestion (`amber/ingest.py`), synonym & optional LLM header mapping, multi-format dates, fuzzy vendor match, `data_alt/`, `--data-dir` & `--messy` | `done` | `07b9a34` | Clean vs messy `data_alt/` produces identical schedule risks and shortages |
| Step 5 | 20-scenario precision/recall evaluation harness (`scripts/eval.py` & `docs/EVAL.md`) | `done` | `40cca63` | Regenerated post-Step 8 in `02ce025`: `0` fabricated citations across offline (20) & live (2) |
| Step 6 | Deterministic vendor reply parser (`amber/replies.py`): `"week of the 14th"`, `"next Friday"`, `"2 weeks after approval"`, partial quantities, OOO, wrong-sender | `done` | `02824a9` | Wired into `read_inbox`, `OfflinePlanner`, and LLM prompt guidance |
| Step 7 | Ranked `DO TODAY` brief table (owner, draft, sources), 3-tier escalation ladder, 3-day cooldown, P50/P80 historical lead times (`n < 3` handoff), holiday-aware `working_slack_days` | `done` | `2251f88` | Documented in `docs/CONFIDENCE.md` Section 6 |
| Step 8 | `"schema_version": "1.0"`, [`docs/report.schema.json`](../docs/report.schema.json), [`docs/OUTPUT_SCHEMA.md`](../docs/OUTPUT_SCHEMA.md), `python -m amber demo`, `pyproject.toml`, `CHANGELOG.md`, [`docs/ROADMAP.md`](../docs/ROADMAP.md) | `done` | `b0ddfe3` | Enforced via `jsonschema` validation tests across Agent, CLI, and MCP outputs |
| Live Fix A | Safe structural JSON compaction `_compact_result` + resilient `format_gemini_observation` parsing (caught on live Job C multi-package spec output) | `done` | `08d49f3` | Eliminated `JSONDecodeError` on `>8KB` specialist responses |
| Live Fix B | Normalize `"Line 2"` / `"line 2"` PO line prefixes cleanly in `amber/verifier.py` (caught on live Job B) | `done` | `db9c052` | Eliminated false-positive PO shortage flags on live Gemini outputs |
| Step 9 | Re-freeze `outputs/examples/`, `outputs/unseen/`, `docs/EVAL.md`, `README.md`, clean-clone reproduction, secret scan, and final merge | `done` | `02ce025`..HEAD | Verified `30 passed`, clean clone `30 passed in 93.16s`, `REAL_SECRET_HITS: 0` |

---

## Latest Verification Results (`2026-12-05`)

1. **Test Suite (`.\.venv\Scripts\python.exe -m pytest -q tests`):**
   - Result: **`30 passed`** (`0` warnings via `pytest.ini`, `0` skipped).
   - Covers: crash/resume & SQLite idempotency, approval gate & `approvals-ui` HTTP tests, prompt-injection firewall, day-over-day diff, deterministic verifier & citation repair, multi-provider mocked LLM loops, CLI/brief ASCII `<100` cols + HTML export, multi-size dataset & PO edge cases, messy CSV/`XLSX` `data_alt/` equivalence, `eval.py`, reply parser, escalation ladder + cooldown + P50/P80 `<3` abstention + working-day slack, JSON Schema (`1.0`) enforcement across Agent/CLI/MCP, and `python -m amber demo`.
2. **Fresh Clean-Clone Verification (isolated clone of `round1-upgrades` @ `d9ff124` + fresh venv + `pip install -r requirements.txt` + `pip install -e .`):**
   - `pytest -q tests`: **`30 passed in 93.16s`** (`0` warnings).
   - `run_demo.py --planner offline`: **`8.76s` (`9.22s` wrapper)**, `Emails actually sent: 12; duplicates: 0` (Job A Day 5; recovered Day-0 crash & Day-5 Northwind outage).
   - `python -m amber demo`: **`8.91s` (`9.37s` wrapper)**, `Emails actually sent: 12; duplicates: 0`.
   - `mcp_server.mcp.list_tools()`: **`8` tools** (`run_job`, `list_jobs`, `job_plan`, `pending_approvals`, `approve_action`, `job_status`, `action_log`, `advance_simulated_days`).
3. **Secret History & Env Hygiene Scan:**
   - `git log -p --all` regex scan (`AIza...`, `sk-...`, `AQ....`, `(GEMINI|ANTHROPIC|OPENAI)_API_KEY=<value>`): **`REAL_SECRET_HITS: 0 []`**.
   - `git ls-files .env`: empty (`.env` untracked/git-ignored); `.env.example` contains blank API keys.

---

## Fresh Live Gemini (`gemini-3.5-flash-lite`) & Eval Measurements (`2026-12-05`)

### 4 Unseen General Jobs ([`outputs/unseen/summary.json`](../outputs/unseen/summary.json), Day 5 state)

| Job | Steps | Input / Output Tokens | Cost (USD) | Time | Verifier & Outcome |
| --- | ---: | --- | ---: | ---: | --- |
| 1. POs due <= 14d with no delivery | `6` | `38,307` / `756` | `$0.004133` | `19.23s` | `done`, `conf=0.95`, **`verifier_failed=0`** |
| 2. Owner status summary (at-risk packages) | `5` | `42,539` / `2,273` | `$0.005163` | `18.95s` | `done`, `conf=0.4`, **`verifier_failed=0`** |
| 3. Unreplied vendors + final notices | `6` | `43,502` / `1,735` | `$0.005044` | `21.65s` | `done`, `conf=0.95`, **`verifier_failed=0`** |
| 4. Approved submittals vs spec deviations | `7` | `89,501` / `923` | `$0.009319` | `26.94s` | `done`, `conf=1.0`, **`verifier_failed=0`** |

### Full 3-Job Multi-Day Demo, Voltera CLI & Eval Harness ([`outputs/examples/`](../outputs/examples/), [`docs/EVAL.md`](../docs/EVAL.md))

- **Live Gemini 3-Job Demo (`outputs/examples/demo_run_llm.txt`):** `39` LLM calls, `280,230` input / `18,239` output tokens, estimated cost **`$0.035319`**, wall time **`135.65s`** (`130.213s` LLM). **`0` verifier failures** across Job 1 (`34/34` Day 5, `conf=0.4`), Job 2 (`32/32`, `conf=0.5`), and Job 3 (`76/76`, `conf=0.5`, caught `spec_compliance_vs_price` and `lead_time_conflict`); blocked `EM-4-1` injection; `0` duplicate emails. *(Note: in this stochastic Gemini run, Gemini used `draft_email` for most Job 1 chases and `send_email` once, so `1` outbound record landed in `sent.jsonl`.)*
- **Offline Playbooks (`outputs/examples/demo_run_offline.txt`):** **`6.97s`** (`$0.0000`), **`15` emails sent across Jobs A–C (`12` in Job A, `0` duplicates)**, recovered Day-0 crash & Day-5 Northwind outage, blocked `EM-4-1` injection, **`0` verifier failures** across Job 1 (`40/40`), Job 2 (`6/6`), Job 3 (`17/17`, caught `3` specialist disagreements).
- **Standalone Live Voltera Cross-Package CLI Query (`amber.cli run --planner llm`):** **`26.27s`** (`6` LLM calls, `69,507` input / `4,978` output tokens, estimated cost **`$0.008942`**), `confidence=0.85`, **`verifier_failed=0`**.
- **20-Scenario Benchmark (`docs/EVAL.md`):**
  - Offline (`20` mixed clean/messy `small`/`medium`/`large` scenarios): Late `1.00/1.00`, Risk `1.00/1.00`, Shortage `1.00/1.00`, Abstain `1.00`, Injection Recall `1.00`, Fabricated Citations `0`, Avg Cost `$0.0000`, Avg Time `7.52s`.
  - Live Sample (`2` cost-capped `small` clean+messy scenarios, `gemini-3.5-flash-lite`): Late `1.00/1.00`, Risk `1.00/0.58`, Shortage `1.00/1.00`, Abstain `0.58`, Injection Recall `1.00`, Fabricated Citations `0`, Avg Cost `$0.0175`, Avg Time `74.03s`.

---

## Honest Scope & Untested Live Configurations

- **Other LLM backends:** `LLMPlanner` adapters for Anthropic Claude, OpenAI, and local Ollama (`amber/planner.py`) were verified with mocked tool loops in `tests/test_agent.py`, not against live Anthropic/OpenAI API keys or a running Ollama daemon.
- **Standalone CLI crash flag:** `amber.cli run --crash-after` is verified in automated tests (`test_llm_kill_and_restart_no_duplicates`) and live crash recovery is verified in `run_demo.py --planner llm` (`crash_after=5`), not invoked separately as a standalone CLI command against live Gemini.
- **Approval Web UI (`approvals-ui`):** Implemented via stdlib `http.server` and tested with automated HTTP `GET` + `POST` requests in `tests/test_agent.py`.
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
