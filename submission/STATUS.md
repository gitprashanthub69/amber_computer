# Amber Computer — Engineering & Submission Status

**Repository:** `https://github.com/gitprashanthub69/amber_computer` (`main`)  
**Track:** Track 01 — Amber General Intelligence (`1.1` + `1.2` + `1.3`), Kaya AI Grand Challenge (Students Division)  
**Deadline:** Sunday, December 6, 2026  

---

## Step-by-Step Completion Ledger

| Step | Scope | Status | Commit | Evidence / Notes |
| --- | --- | --- | --- | --- |
| Baseline | SQLite state, approval gate, multi-provider `LLMPlanner`, 8-tool MCP server, Jobs A/B/C | `done` | `21d5a16`, `a502bb9` | Hardened `gemini-3.5-flash-lite` retry/fallback, `finish_job` nudge, measured token/cost footer |
| Step 1 | Deterministic output verifier (`amber/verifier.py`) | `done` | `5f31671` | Checks every `file:row` / `inbox.jsonl:id` citation & recomputes CSV numbers; caps mismatches at `0.4`; logs `verify_report` |
| Step 2 | Prompt-injection defense (`amber/security.py`, synthetic `EM-4-1`) | `done` | `1832f46` | Wraps data in `<<<UNTRUSTED_DATA>>>`, flags `EM-4-1` (`SUB-007`) to `needs_human` + `security_alerts`; `approve_action` blocked from planner |
| Step 3 | Day-over-day report diff (`amber/diff.py`) | `done` | `84df91e` | Populates `changes_since_last_run` and prints `"What changed"` across `run_demo.py`, `amber.cli` (`run` / `status`), and MCP `job_status` |
| Step 4 | Human approval UX (`amber/approvals.py`) | `done` | `f6082a8` | Interactive CLI `approvals` (`a`/`r`/`s`) & stdlib HTTP `approvals-ui`; persists `approved_by` + comments; `--approve-all-safe` forbidden |
| Step 5 | 4 unseen general jobs on live Gemini (`outputs/unseen/`) | `done` | `50809dc` | Ran Jobs 1–4 from Day-5 state on `gemini-3.5-flash-lite` and archived all 4 reports, action logs, and `summary.json` |
| Step 6 | LLM kill/restart idempotency & CLI `--crash-after` | `done` | `ad0c7d6` | Added `--crash-after` to `amber.cli run` and `test_llm_kill_and_restart_no_duplicates` |
| Step 7 | Code-derived confidence policy (`docs/CONFIDENCE.md`) | `done` | `20d015f` | Exact rules & code references (`HUMAN_BELOW = 0.7`, `0.9` / `0.65` / `0.5` / `0.4` thresholds, min rollup) linked from `README.md` |
| Step 8 | MIT `LICENSE`, `README.md`, clean `.gitignore`, docstrings & `outputs/examples/` | `done` | `f891c43` | Archived clean offline/LLM example runs; kept transient `outputs/*.json` ignored while tracking `outputs/examples/**` and `outputs/unseen/**` |
| Step 9 | Clean-clone reproduction & git history secret scan | `done` | Verified on `f891c43` | Fresh `git clone` + `pip install -r requirements.txt` -> `20 passed in 36.75s`, offline demo `6.95s`, 8 MCP tools verified, `0` secrets across git history |
| Step 10 | Pitch deck, `DEVPOST_TEXT.md`, `VIDEO_SCRIPT.md`, `DECK_CONTENT.md`, `CHECKLIST.md`, `demo_reset.bat`, `STATUS.md` | `done` | Current commit | 10-slide `docs/Amber_Computer_Pitch.pptx` generated and visually verified via PowerPoint PNG export (`Slide1.PNG`–`Slide10.PNG`) |

---

## Latest Verification Results

1. **Test Suite (`.\.venv\Scripts\python.exe -m pytest -q tests`):**
   - Result: **`20 passed, 1 warning in 37.24s`** (Python 3.14 upstream `DeprecationWarning` from `google/genai/types.py`).
2. **End-to-End Offline Demo (`.\.venv\Scripts\python.exe run_demo.py --planner offline`):**
   - Result: **Exited 0 in `7.00s`**, `12` emails sent (`0` duplicates), simulated Day-0 crash recovered cleanly, Day-5 mail gateway outage (`SUB-002`) auto-retried, `EM-4-1` injection blocked (`ignore_instructions`, `approve_all`, `mass_email`), day-over-day `"What changed"` diffs printed, Jobs B and C (`3` specialist disagreements caught) completed.
3. **Secret Scan (`git log -p --all` + tracked workspace regex & literal key check):**
   - Result: **`REAL_SECRET_HITS: 0 []`** (`.env` stays untracked/git-ignored; `.env.example` contains blank placeholders).
4. **Clean-Clone Verification (Step 9 isolated check):**
   - Fresh `git clone` into temporary directory + fresh `.venv` + `pip install -r requirements.txt`:
   - `pytest -q tests`: `20 passed in 36.75s`
   - `run_demo.py --planner offline`: `6.95s`, `12` emails sent, `0` duplicates
   - `mcp_server.mcp.list_tools()`: verified all 8 tools (`run_job`, `list_jobs`, `job_plan`, `pending_approvals`, `approve_action`, `job_status`, `action_log`, `advance_simulated_days`)
   - Temporary clone removed after verification.

---

## Live Gemini (`gemini-3.5-flash-lite`) Measured Runs

### Full 3-Job Multi-Day Demo (`outputs/examples/demo_run_llm.txt`)
- **Total LLM calls:** `35`
- **Tokens:** `192,053` input / `13,667` output
- **Estimated cost:** `$0.024672`
- **Duration:** `172.14s` wall (`163.162s` LLM)

### Live CLI Cross-Table Voltera Query
- **Duration:** `16.645s` (`7` LLM calls, `60,900` input / `4,530` output tokens, estimated cost `$0.007902`, `confidence: 0.55`)

### 4 Unseen General Jobs (`outputs/unseen/summary.json`, Day 5 state)

| Job | Steps | Input / Output Tokens | Cost (USD) | Time | Verifier & Outcome |
| --- | --- | --- | --- | --- | --- |
| 1. POs due <= 14d with no delivery | `5` | `28,237` / `1,918` | `$0.003591` | `20.15s` | `verified_with_flags`, `conf=0.4` (`verifier_failed=2`: caught LLM mixing `float` vs `slack` on `SUB-006`/`SUB-001`) |
| 2. Owner status summary (at-risk packages) | `6` | `41,328` / `5,729` | `$0.006424` | `22.97s` | `done`, `conf=0.65`, `verifier_failed=0` (all 5 at-risk packages cited) |
| 3. Unreplied vendors + draft final notices | `4` | `19,587` / `1,867` | `$0.002706` | `12.16s` | `done`, `conf=1.0`, `verifier_failed=0` (`6` pending emails queued; treated `EM-4-1` injection as non-response) |
| 4. Approved submittals vs spec deviations | `13` | `97,223` / `788` | `$0.010038` | `33.93s` | `verified_with_flags`, `conf=0.4` (`verifier_failed=1`: bare `"specs.csv"` cite caught; refused to invent deviations for `SUB-011`/`SUB-015`) |

---

## Honest Scope & Untested Live Configurations

- **Other LLM backends:** `LLMPlanner` includes working adapters for Anthropic Claude, OpenAI, and local Ollama (`amber/planner.py`), tested with mocked tool loops in `tests/test_agent.py`. No live runs were executed against Anthropic, OpenAI, or a local Ollama server in this repo (all live runs used `gemini-3.5-flash-lite`).
- **Standalone CLI crash flag:** `amber.cli run --crash-after` was verified in `test_llm_kill_and_restart_no_duplicates` (mocked) and end-to-end crash recovery was run live in `run_demo.py --planner llm` (`crash_after=5`), rather than executing a standalone live CLI `--crash-after` invocation separately.
- **Approval Web UI:** Implemented using Python stdlib `http.server` (`amber/approvals.py`) and verified via automated HTTP `GET` + `POST` requests in `tests/test_agent.py`.
- **Synthetic Data Boundary:** All vendor names, emails (`*.example`), schedules, quotes, and purchase orders belong to the synthetic **Project Alpha** scenario (`data/`). Outbound email delivery writes locally to `workspace/sent.jsonl`.

---

## Remaining Manual Actions Before Final Submit

See [`submission/CHECKLIST.md`](CHECKLIST.md) for the exact step-by-step manual items (GitHub collaborator invite if not already sent, `<= 5:00` video recording using `scripts/demo_reset.bat` + `submission/VIDEO_SCRIPT.md`, replacing `[ADD TEAMMATE NAMES & AFFILIATIONS]` / `[ADD DEMO VIDEO LINK]` in `docs/Amber_Computer_Pitch.pptx`, and submitting on Devpost).
