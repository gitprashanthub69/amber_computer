# Amber Computer — Engineering & Submission Status

**Repository:** `https://github.com/gitprashanthub69/amber_computer` (`main`, tag `v1.0-submission`)  
**Track:** Track 01 — Amber General Intelligence (`1.1` + `1.2` + `1.3`), Kaya AI Grand Challenge (Students Division)  
**Last Verified:** `2026-12-06`

---

## Tiny Polish Ledger (`tiny-polish` from `round1-safe6`)

| Step | Scope | Status | Commit | Evidence / Honest Notes |
| --- | --- | --- | --- | --- |
| Step 0 Safety Tag | Tagged `main` (`ba27ef2`) as `round1-safe6`, pushed tag, branched `tiny-polish` | `DONE` | `ba27ef2` | Rollback anchor pushed to `origin` |
| Step 1 `needs_human` Dedupe | Keyed `(entity_id, issue_type)` in `amber/scope.py` (`dedupe_needs_human`), wired into `agent.py` + `render.py`, added `test_dedupe_near_identical_needs_human_keeps_detailed_version` | `DONE` | `574b58a` | **`49 passed`** (`129.48s`) |
| Step 2 Duplicate `Why` Word | Stripped duplicated leading word/prefix before `_trunc` in `amber/render.py` (`_shorten_why` & findings), added `test_shorten_why_strips_duplicated_leading_word` | `DONE` | `9f888e3` | **`50 passed`** (`130.62s`) |
| Step 3 Out-of-Scope Line | Added `_wrap_comma_items` in `amber/render.py` to wrap whole comma items cleanly without dangling `"1..."`, added `test_out_of_scope_line_wraps_whole_items_without_dangling_truncation` | `DONE` | `5c09b68` | **`51 passed`** (`128.77s`) |
| Step 4 MCP Docs & Exit | Added `stderr` banner + `KeyboardInterrupt` exit in `mcp_server.py`, `"Running the MCP server"` note in `README.md`, added `test_mcp_server_banner_and_clean_keyboard_interrupt` | `DONE` | `2049626` | **`52 passed`** (`154.18s`); 8 tools verified via `list_tools()` |
| Step 5 `approvals-ui` Port Guard | Added `_ApprovalsHTTPServer` (`SO_EXCLUSIVEADDRUSE` on Windows) + `"Port <N> busy; try --port <N+1>"` nonzero exit in `amber/approvals.py`, added `test_approvals_ui_busy_port_exits_nonzero_with_helpful_error` | `DONE` | `623cbfe` | **`53 passed`** (`165.25s`) |
| Step 6 Outputs, Docs & Clean Clone | Refreshed `outputs/examples/` via offline `run_demo.py` (`12.63s`, no live LLM calls), updated `CHANGELOG.md`, `README.md`, `submission/STATUS.md`, ran clean-clone venv (`97200f1`) + `git log -p --all` secret scan | `DONE` | `97200f1`..HEAD | Clean-clone check (**`53 passed in 130.83s`**) + `0` secrets leaked |

---

## Prior Final Hardening Ledger (`final-hardening` from `round1-safe5`)

| Step | Scope | Status | Commit | Evidence / Honest Notes |
| --- | --- | --- | --- | --- |
| Step 0 Safety Tag | Tagged `main` (`ee3c84a`) as `round1-safe5` (preserved pushed `round1-safe3`/`round1-safe4`), pushed tag, branched `final-hardening` | `DONE` | `ee3c84a` | Safe rollback anchor pushed to `origin` |
| Step 1 Scope Fixes | Verified vendor-scoped, package-scoped (`test_package_scoped_job_keeps_target_package_and_excludes_others`), and project-wide scoping, OOS collapsed count, verdict/DO TODAY conflicts & spec ranking, job vs workspace footer | `DONE` | `74fb364` | **`44 passed`** after Step 1 |
| Step 2 Consistency & Shortages | Shortages sourced strictly from `delivery_shortfall` (`_ensure_source_coverage`), `504` / `404` / `retryDelay` planner retry resilience, 5x 3-job live consistency study ([`docs/CONSISTENCY.md`](../docs/CONSISTENCY.md)) | `PARTIAL` | `e703e96`..`8500543` | Code hardening & Run 1 **DONE** (`$0.0309`, `41` calls, `8` sent, `0` dupes, `5` Job A risks, `2` Job B shortages, `1` Job C risk, `4` Job C conflicts, `0` verifier fails); **Runs 2–5 SKIPPED** (Gemini Free Tier `500` RPD `429 RESOURCE_EXHAUSTED`) |
| Step 3 Foreign Data Robustness | Added 3 hand-written foreign registers (`tests/foreign_data/`), table-scoped/parenthetical synonyms, `Status A`/`Closed` semantics, multi-sheet XLSX discovery & `.xlsx` verifier bounds, UOM normalization + `uom_mismatch`, Early/Late float derivation + `float_unknown` abstention, in-place CSV row updates ([`docs/ROBUSTNESS.md`](../docs/ROBUSTNESS.md)) | `DONE` | `e4dbe62` | **`46 passed`** (`test_foreign_data_registers_end_to_end`), `0` verifier fails on foreign Jobs A & B |
| Step 4 Scale Benchmark (`xlarge`, 1,000 Rows) | Extended `amber/dataset.py` with `size="xlarge"`, fixed `render.py` (`approval_context` deferral + top-15 table caps), `specialists.py` history/delivery caching, `verifier.py` cache, `state.py` SQLite WAL + close ([`docs/EVAL.md`](../docs/EVAL.md)) | `DONE` | `39007fd` | Offline Job A: `30.93s` (`build 0.12s`, `schedule_risk 0.62s`, `verifier 1.26s`, `render 1.52s`, `4.72 MiB` traced alloc, `108` rendered lines, `1,533/1,533` verified); Live `gemini-3-flash-preview`: `54.89s` (`8` calls, `93,838/3,290` tokens, `$0.3309` uncalibrated fallback, `201` risks, `65` lines, `2,204/2,204` verified, `2.71 MiB` traced alloc); **`47 passed`** |
| Step 5 Held-Out Eval (`Seeds 20..39`) | Added `--seed-start`, `--seed-count`, `--append-held-out` to `scripts/eval.py`; evaluated `Seeds 20..39` offline + live with zero post-eval tuning ([`docs/EVAL.md`](../docs/EVAL.md)) | `DONE` | `3561c92`..HEAD | Offline `20/20` (`1.00/1.00`, `0` fab cites, `9.49s` avg) & Live `gemini-3.5-flash-lite` `20/20` (**`1.00/1.00`** Late/Risk/Short/Abstain/Inj, `0` fab cites, `$0.3524` total, `77.93s` avg) |
| Step 6 Docs & Outputs | Updated `README.md`, `CHANGELOG.md`, `docs/ROADMAP.md` (`## Round 2 Plan` clearly marked planned), refreshed `outputs/examples/` offline artifacts | `DONE` | `4cdf883` | `demo_run_offline.txt`, `report_job1.json`, `report_job3.json`, `action_log_job1.jsonl` refreshed; `voltera_*` & `outputs/unseen/` retained from verified live runs |
| Step 7 Clean-Clone Freeze & Security Scan | Fresh local clone (`4cdf883`), fresh venv, `pip install -r requirements.txt` + `-e .`, `47` tests (`48` after conflict/spec/pricing polish), offline demos, MCP 8-tool inspect, `git log -p --all` secret scan | `DONE` | HEAD | Clean-clone `47 passed in 164.29s`; final suite **`48 passed`**, `0` real secret hits across history |

---

## Prior Round 1–2 Baseline Ledger (`2026-12-05`)

| Step | Scope | Status | Commit | Evidence / Notes |
| --- | --- | --- | --- | --- |
| Round 1 + 2 Baseline | Safety tag `round1-safe`, CLI/HTML renderer, parametric dataset (`small`/`medium`/`large`), messy `data_alt/`, `eval.py`, `replies.py`, P50/P80 & working-day slack, JSON schema `1.0` | `done` | `c78cd9d`..`8d21fd5` | Tagged `round1-safe2` on `main` (`8d21fd5`) |
| Accuracy Fixes | Fixed live Risk Recall `0.58 -> 0.99` & Abstain `0.58 -> 0.98`, deterministic `chase_late_submittals` tool, `20`-scenario live Gemini sweep (`$0.2145`) | `done` | `0acd51e`..`8483644` | Tagged `round1-safe3` on `main` (`8483644`) |
| Scope Fixes | Added `amber/scope.py`, job/workspace footer split, `Late: certain (date-based)` vs `Risk conf`, `Days vs needed` / `Float left`, `--day N` CLI flag | `done` | `a7d33fc`..`391373e` | Tagged `round1-safe4` on `main` (`391373e`) |
| Final Polish | Generic `_SOURCE_COVERAGE_RULES`, OOS prose hygiene, vendor-prefix verdicts, 100-col layout, `3/3` consistent Voltera live runs | `done` | `4b21db1`..`ee3c84a` | Tagged `round1-safe5` on `main` (`ee3c84a`) |

---

## Latest Verification Results (`2026-12-06`)

1. **Fresh Clean-Clone Verification (isolated clone of `tiny-polish` @ `97200f1` + fresh `.venv` + `pip install -r requirements.txt` + `pip install -e .`):**
   - `pytest -q tests`: **`53 passed in 130.83s`** (`0` warnings via `pytest.ini`, `0` failed, `0` skipped).
   - `run_demo.py --planner offline`: **`10.06s`** (`10.37s` subprocess), `Emails actually sent: 12; duplicates: 0`.
   - `python -m amber demo`: **`10.05s`** (`10.32s` subprocess), `Emails actually sent: 12; duplicates: 0`.
   - `mcp_server.mcp.list_tools()`: **`8` tools** (`run_job`, `list_jobs`, `job_plan`, `pending_approvals`, `approve_action`, `job_status`, `action_log`, `advance_simulated_days`).
2. **Secret History & Env Hygiene Scan (`git log -p --all`):**
   - API key regex scan (`AIza...`, `sk-...`, `AQ....`, non-empty `*_API_KEY=`): **`0` real secrets leaked** (verified empty `.env.example` headers only).
   - `git ls-files .env`: empty (`.env` untracked/git-ignored); `.env.example` verified clean.

---

## Benchmarks, Scale & Evaluation Summary

### Development (`Seeds 0..19`) vs. Held-Out (`Seeds 20..39`) ([`docs/EVAL.md`](../docs/EVAL.md))

| Suite / Planner | Seeds | Late P / R | Risk P / R | Shortage P / R | Abstain Rate | Injection Recall | Fabricated Citations | Avg Cost | Avg Time |
| --- | --- | --- | --- | --- | ---: | ---: | ---: | ---: | ---: |
| Offline Dev (`offline-playbooks`, *regression check*) | `0..19` (`20`) | `1.00 / 1.00` | `1.00 / 1.00` | `1.00 / 1.00` | `1.00` | `1.00` | `0` | `$0.0000` | `7.83s` |
| Live LLM Dev (`gemini-3.1-flash-lite`, total `$0.2145`) | `0..19` (`20`) | `1.00 / 1.00` | `1.00 / 0.99` | `0.86 / 1.00` | `0.98` | `1.00` | `0` | `$0.0107` | `134.46s` |
| Offline Held-Out (`offline-playbooks`, *regression check*) | `20..39` (`20`) | `1.00 / 1.00` | `1.00 / 1.00` | `1.00 / 1.00` | `1.00` | `1.00` | `0` | `$0.0000` | `9.49s` |
| Live LLM Held-Out (`gemini-3.5-flash-lite`, total `$0.3524`) | `20..39` (`20`) | `1.00 / 1.00` | `1.00 / 1.00` | `1.00 / 1.00` | `1.00` | `1.00` | `0` | `$0.0176` | `77.93s` |

### `xlarge` 1,000-Submittal Scale & Consistency Benchmarks

- **Scale (`size="xlarge"`, `1,000` submittals, [`docs/EVAL.md`](../docs/EVAL.md)):** Offline Job A finished in **`30.933s`** (`1,533/1,533` verifier passed, `108` rendered lines, `4.72 MiB` traced Python alloc); Live `gemini-3-flash-preview` finished in **`54.892s`** (`8` calls, `2,204/2,204` verified, `201` risks, `65` rendered lines, `2.71 MiB` traced Python alloc).
- **Voltera 3x Live Consistency (`gemini-3.1-flash-lite`, [`docs/CONSISTENCY.md`](../docs/CONSISTENCY.md)):** `3/3` identical core counts (`1` risk `SUB-001`, `1` spec fail `Q-01`, `2` conflicts, `1` PO shortage `PO-1001`, `0` verifier fails, `$0.0144` total).
- **Full 3-Job Demo 5x Live Consistency ([`docs/CONSISTENCY.md`](../docs/CONSISTENCY.md)):** `1/5` completed (`$0.0309`, `41` calls, `8` emails sent, `0` dupes, `0` verifier fails); Runs 2–5 blocked by Gemini Free Tier `500` RPD `429` limit.
- **4 Unseen General Jobs ([`outputs/unseen/summary.json`](../outputs/unseen/summary.json), `gemini-3.1-flash-lite`, total `$0.02241`):** All `4` passed with `verifier_failed=0`.

---

## Honest Scope & Untested Live Configurations

- **Blocked Live Portion:** Full 3-job demo 5x consistency Runs 2–5 (`docs/CONSISTENCY.md`) stopped at `1/5` on the earlier Free Tier key's `500` RPD quota limit (`429 RESOURCE_EXHAUSTED`); held-out `Seeds 20..39` completed `20/20` live (`$0.3524`, `1.00/1.00`) once the new key was supplied.
- **Other LLM backends:** `LLMPlanner` adapters for Anthropic Claude, OpenAI, and local Ollama (`amber/planner.py`) were verified with mocked tool loops in `tests/test_agent.py`, not against live Anthropic/OpenAI API keys or a running Ollama model.
- **Approval Web UI (`approvals-ui`):** Tested via automated HTTP `GET` + `POST` requests in `tests/test_agent.py`.
- **Synthetic Data Boundary:** All records in `data/`, `data_alt/`, and `tests/foreign_data/` are synthetic/constructed test fixtures; planned Round 2 external MCP/PDF/photo/mailbox integrations live under `## Round 2 Plan` in [`docs/ROADMAP.md`](../docs/ROADMAP.md).

---

## Quick Verification Commands (User Re-Run)

```bat
.venv\Scripts\python.exe -m pytest -q tests
.venv\Scripts\python.exe -m amber demo
.venv\Scripts\python.exe run_demo.py --planner offline
.venv\Scripts\python.exe -m amber run "Check deliveries against purchase orders" --planner offline --data-dir data_alt
.venv\Scripts\python.exe -m amber run "Chase overdue submittals and check deliveries" --planner offline --data-dir tests/foreign_data --day 5
.venv\Scripts\python.exe scripts/eval.py --seed-start 20 --seed-count 20 --append-held-out
```

---

## Remaining Manual Actions (GitHub UI, Video, Deck Placeholders, Devpost)

1. **GitHub Repository Description & Topics (`gh` CLI is not installed locally):**
   - Open `https://github.com/gitprashanthub69/amber_computer` -> click the gear icon next to **About**.
   - Set **Description** (e.g. `Restart-safe general construction procurement agent with human approval gates, output verification, and MCP`) and **Topics**: `hackathon`, `agents`, `mcp`, `construction`, `procurement`, `gemini`.
2. **Invite Collaborator (if still pending on GitHub):** Invite `Nisith-Naman` in GitHub Repository Settings -> Collaborators.
3. **Demo Video, Slide 10 Video Link, README Link & Devpost:**
   - Record the `<= 5:00` demo video (using Slide 2 Problem and Slide 4 Architecture from the refreshed 10-slide [`docs/Amber_Computer_Pitch.pptx`](../docs/Amber_Computer_Pitch.pptx)).
   - Replace `[INSERT DEMO VIDEO URL]` on Slide 10 of [`docs/Amber_Computer_Pitch.pptx`](../docs/Amber_Computer_Pitch.pptx), then copy identically to root [`Amber_Computer_Pitch.pptx`](../Amber_Computer_Pitch.pptx).
   - Replace `Demo video: TBD` in [`README.md`](../README.md) with your published video URL.
   - Submit Track 01 (Students Division) on Devpost using [`submission/DEVPOST_TEXT.md`](DEVPOST_TEXT.md) and the 10-slide deck.
