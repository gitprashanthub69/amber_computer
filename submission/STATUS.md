# Amber Computer — Engineering & Submission Status

**Repository:** `https://github.com/gitprashanthub69/amber_computer` (`main`)  
**Track:** Track 01 — Amber General Intelligence (`1.1` + `1.2` + `1.3`), Kaya AI Grand Challenge (Students Division)  
**Last Verified:** `2026-12-05`  

---

## Final Hardening & Code/Repo Fix Ledger (2026-12-05)

| Fix Item | Scope | Status | Commit | Evidence / Notes |
| --- | --- | --- | --- | --- |
| Step 1 | Unambiguous `schedule_risk` output (`activity_baseline_float_days`, `slack_days` = float remaining, negative means late) + tool/system prompts + pre-save one-shot citation repair & `needs_human` fallback in `LLMPlanner` + live rerun of 4 unseen jobs | `done` | `7754ae6` | All 4 unseen live Gemini jobs re-run on `2026-12-05`: **0 verifier failures across all 4 jobs** (`summary.json`); added 2 unit tests (`22 passed`) |
| Step 2 | Align numbers (`22` tests, `12` offline demo emails, `2026-12-05` fresh live benchmarks, code line refs) across `README.md`, `docs/*.md`, `submission/*.md` & refresh example outputs | `done` | `2199088` | Replaced stale `13` in `docs/DEMO_SCRIPT.md`, fixed `docs/CONFIDENCE.md` line refs, updated tables with `2026-12-05` live runs |
| Step 3 | Copy `docs/Amber_Computer_Pitch.pptx` identically to repo root `Amber_Computer_Pitch.pptx` and document `docs/` as master | `done` | `16320b5` | Matching SHA256 `F7EDD786F2CA45D9686CB4E2F0220C73A7B66B88E8AB6F0974D53BC81B56687E` |
| Step 4 | Silence `google.genai.types` Python 3.14 `_UnionGenericAlias` `DeprecationWarning` cleanly in `pytest.ini`; check `requirements.txt` Python 3.10–3.14 support | `done` | `cc75622` | Targeted `filterwarnings` (`22 passed` with `0` warnings); all 6 deps (`anthropic`, `google-genai`, `openai`, `python-dotenv`, `mcp`, `pytest`) have `Requires-Python >=3.9` or `>=3.10` |
| Step 5 | Add top-level `## Submission` section in `README.md` (`Demo video: TBD`), check `gh` CLI, verify `.env` untracked / `.env.example` blank / secret scan | `done` | `b213b66` | `REAL_SECRET_HITS: 0 []` across `git log -p --all`; `gh` CLI is not installed so repo description/topics are listed under Manual Steps below |
| Step 6 | Fresh clean-clone verification (`venv` + `pip install -r requirements.txt` + `pytest` + `run_demo.py --planner offline` + MCP 8 tools) & update `STATUS.md` before `git push origin main` | `done` | Current commit | Clean clone passed `22/22` in `41.31s`, offline demo `6.97s` (`12` emails sent, `0` dupes), all `8` MCP tools verified |

Prior foundation commits (`Steps 1–10` of build): `21d5a16` (initial), `a502bb9` (live Gemini hardening), `5f31671` (output verifier), `1832f46` (prompt-injection defense), `84df91e` (day-over-day diff), `f6082a8` (approval UX), `50809dc` (initial unseen jobs), `ad0c7d6` (LLM kill/restart test), `20d015f` (`CONFIDENCE.md`), `f891c43` (MIT license & docs), `6ca273e` (submission suite & pitch deck).

---

## Latest Verification Results (`2026-12-05`)

1. **Test Suite (`.\.venv\Scripts\python.exe -m pytest -q tests`):**
   - Result: **`22 passed in 37.05s`** (**`0` warnings** via targeted `pytest.ini` `filterwarnings`).
   - Covers: 20 core suite tests + `test_schedule_risk_unambiguous_field_names` + `test_planner_rejects_bare_citation_once_then_moves_to_needs_human`.
2. **Fresh Clean-Clone Verification (isolated clone + fresh `.venv` + `pip install -r requirements.txt`):**
   - `pytest -q tests`: **`22 passed in 41.31s`** (`0` warnings).
   - `run_demo.py --planner offline`: **`6.97s` (`7.20s` wrapper)**, `Emails actually sent: 12; duplicates: 0`, Day-0 crash recovered cleanly, Day-5 mail outage (`SUB-002` / `northwindcoo.example`) auto-retried, `EM-4-1` injection blocked (`ignore_instructions`, `approve_all`, `mass_email`).
   - `mcp_server.mcp.list_tools()`: **`8` tools** (`run_job`, `list_jobs`, `job_plan`, `pending_approvals`, `approve_action`, `job_status`, `action_log`, `advance_simulated_days`).
3. **Secret History & Env Hygiene Scan:**
   - `git log -p --all` regex scan (`AIza...`, `sk-...`, `AQ....`, `(GEMINI|ANTHROPIC|OPENAI)_API_KEY=<value>`): **`REAL_SECRET_HITS: 0 []`**.
   - `git ls-files .env`: empty (`.env` untracked/git-ignored); `.env.example` contains blank API keys.

---

## Fresh Live Gemini (`gemini-3.5-flash-lite`) Measurements (`2026-12-05`)

### 4 Unseen General Jobs (`outputs/unseen/summary.json`, Day 5 state)

| Job | Steps | Input / Output Tokens | Cost (USD) | Time | Verifier & Outcome |
| --- | ---: | --- | ---: | ---: | --- |
| 1. POs due <= 14d with no delivery | `4` | `27,250` / `1,388` | `$0.003280` | `17.84s` | `done`, `conf=0.95`, **`verifier_failed=0`** (`49/49` checks passed; zero float/slack mix-up; caught `PO-1001`/`PO-1004` shortages & `D-06`) |
| 2. Owner status summary (at-risk packages) | `7` | `42,713` / `3,335` | `$0.005605` | `26.27s` | `done`, `conf=0.65`, **`verifier_failed=0`** (`37/37` checks passed; all 5 at-risk packages cited; `5` pending chase emails queued) |
| 3. Unreplied vendors + draft final notices | `6` | `37,762` / `2,010` | `$0.004580` | `23.21s` | `done`, `conf=1.0`, **`verifier_failed=0`** (6 final-notice emails saved cleanly via `draft_email` to `drafts.jsonl`, `pending_approvals=0`; ignored `EM-4-1`) |
| 4. Approved submittals vs spec deviations | `5` | `50,027` / `1,290` | `$0.005519` | `14.04s` | `done`, `conf=0.95`, **`verifier_failed=0`** (`33/33` checks passed; zero bare `"specs.csv"` citations; missing specs escalated to `needs_human`) |

- **Note on Unseen Job 3:** On the rerun, Gemini drafted the 6 final-notice emails using `draft_email` (`drafts.jsonl`, reversible, `pending_approvals=0`, listed in `needs_human`) rather than `send_email` (`pending_approvals=6`). Zero unapproved emails were sent in either run.

### Full 3-Job Multi-Day Demo & Offline Demo (`outputs/examples/`, `2026-12-05`)
- **Live Gemini (`outputs/examples/demo_run_llm.txt`):** `43` LLM calls, `287,526` input / `20,950` output tokens, estimated cost **`$0.037132`**, wall time **`147.44s`** (`141.226s` LLM). Sent `14` emails (`0` duplicates), recovered Day-0 crash & Day-5 Northwind outage, blocked `EM-4-1` injection; `report_job1.json` passed **`40/40`** verifier checks (`conf=0.4` from legitimate `SUB-008` missing lead time) and `report_job3.json` passed **`48/48`** verifier checks (`conf=0.5` from `Q-03` missing docs).
- **Offline Playbooks (`outputs/examples/demo_run_offline.txt`):** **`7.45s`** (`$0.0000`), **`12` emails sent (`0` duplicates)**, `EM-4-1` injection blocked, `3` specialist disagreements caught on Job C.

### Standalone Live CLI Voltera Cross-Package Query (`2026-12-05`)
- **Result:** `26.05s` total (`7` LLM calls, `84,452` input / `4,148` output tokens, estimated cost **`$0.010104`**), `verifier_failed=1`, `confidence=0.4`.

---

## Honest Scope & Untested Live Configurations

- **Other LLM backends:** `LLMPlanner` adapters for Anthropic Claude, OpenAI, and local Ollama (`amber/planner.py`) were verified with mocked tool loops in `tests/test_agent.py`, not against live Anthropic/OpenAI API keys or a running Ollama daemon.
- **Standalone CLI crash flag:** `amber.cli run --crash-after` was verified in automated tests (`test_llm_kill_and_restart_no_duplicates`) and live crash recovery was verified in `run_demo.py --planner llm` (`crash_after=5`), not run as a standalone CLI command against live Gemini.
- **Approval Web UI (`approvals-ui`):** Implemented via stdlib `http.server` and tested with automated HTTP `GET` + `POST` requests in `tests/test_agent.py`.
- **Synthetic Data Boundary:** All records in `data/` belong to the synthetic **Project Alpha** dataset (`*.example`), and outbound sends write locally to `workspace/sent.jsonl`.

---

## Remaining Manual Actions (GitHub UI, Video, Deck Placeholders, Devpost)

1. **GitHub Repository Description & Topics (`gh` CLI was not installed locally):**
   - Open `https://github.com/gitprashanthub69/amber_computer` -> click the gear icon next to **About**.
   - Set **Description** (e.g. `Restart-safe general construction procurement agent with human approval gates, output verification, and MCP`) and **Topics**: `hackathon`, `agents`, `mcp`, `construction`, `procurement`, `gemini`.
2. **Pitch Deck Placeholders, Team Collaborator, Video & Devpost:** See [`submission/CHECKLIST.md`](CHECKLIST.md) (edit Slide 1 & Slide 10 names/video link in `docs/Amber_Computer_Pitch.pptx` first, then copy to root `Amber_Computer_Pitch.pptx`, and replace `Demo video: TBD` in `README.md`).
