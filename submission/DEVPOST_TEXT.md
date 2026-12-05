# Devpost Submission Fields (Ready to Paste)

## Project Name
Amber Computer

## Tagline (100 / 120 chars max)
Restart-safe general construction procurement agent with human approval, source verification, and MCP.

## Track & Division
- **Track:** Track 01 — Amber General Intelligence (AGI) *(covering 1.1 end-to-end general jobs, 1.2 specialist conductor with conflict detection, and 1.3 multi-day persistent execution)*
- **Division:** Students

## Built With
- Python 3.14
- Google Gemini (`gemini-3.5-flash-lite` via `google-genai`, plus adapters for Anthropic Claude, OpenAI, and Ollama)
- Model Context Protocol (`mcp` FastMCP stdio server)
- SQLite (`amber_state.db`)
- Pytest

## Inspiration
On large construction and data-center builds, one missed submittal follow-up, short shipment, or hidden switchgear spec deviation can cost weeks of critical-path delay. Project engineers do not just need a chatbot that summarizes spreadsheets—they need a colleague who can take a plain-English goal, work across days and systems, call specialists when needed, never guess when data is missing, and never send an external email or order without human sign-off.

## What It Does
**Amber Computer** executes open-ended construction procurement jobs in plain English end-to-end:
1. **Plans & Persists Multi-Day State (`1.1` + `1.3`)**: Writes step-by-step plans (`plan_steps`), action logs (`actions`), and simulated clock state to SQLite (`amber_state.db`). When killed mid-job, a fresh process resumes from saved state with idempotency keys (`to + submittal_id + round`) so zero duplicate emails are ever sent. Approved actions that fail during transient outages auto-retry on resume, and every re-run computes a day-over-day `changes_since_last_run` diff.
2. **Conducts Specialists & Catches Disagreements (`1.2`)**: Routes subtasks to 4 deterministic specialists (`schedule_risk`, `delivery_shortfall`, `spec_compliance`, `bid_and_lead_time`) and catches contradictions—such as Voltera's lowest switchgear quote (`Q-01`, `$410,000`) failing mandatory specs (`42 kAIC` vs `>= 65 kAIC`, `NEMA 1` vs `NEMA 3R`) and conflicting by 60 days against the submittal lead-time baseline (`90d` vs `150d`).
3. **Protects Trust End-to-End**:
   - **Approval Gate**: `send_email` is marked `irreversible=True` and blocks in `pending_approval` until reviewed via `python -m amber.cli approvals`, `approvals-ui`, or MCP `approve_action` (with approver identity and rejection comments logged; no bulk auto-approve exists).
   - **Output Verifier (`amber/verifier.py`)**: Checks every citation against real workspace CSV rows / inbox IDs, recomputes `slack_days`, `short_by`, `ordered`/`received`, quoted kAIC, and lead-time days from CSVs, caps confidence at `0.4` on mismatches, and escalates to `needs_human`.
   - **Prompt-Injection Defense (`amber/security.py`)**: Wraps untrusted emails and CSVs in `<<<UNTRUSTED_DATA>>>` markers and flags instruction-like payloads (`EM-4-1` -> `possible prompt injection in EM-4-1`).
4. **Callable by Amber via MCP**: `mcp_server.py` exposes 8 structured JSON tools (`run_job`, `list_jobs`, `job_plan`, `pending_approvals`, `approve_action`, `job_status`, `action_log`, `advance_simulated_days`) over stdio.

## How We Built It
- **Agent Loop & State (`amber/agent.py`, `amber/state.py`)**: Plan -> Guarded Execute -> Observe -> Verify loop backed by SQLite (`jobs`, `plan_steps`, `actions`, `meta`).
- **Multi-Provider Planner (`amber/planner.py`)**: `LLMPlanner` chooses tools purely from JSON schemas across Google Gemini (`gemini-3.5-flash-lite` tested live with retry/fallback), Anthropic Claude, OpenAI, and Ollama, plus a 3-playbook `OfflinePlanner` for keyless CI.
- **Deterministic Specialists & Verifier (`amber/specialists.py`, `amber/verifier.py`, `amber/diff.py`)**: Zero-hallucination calculations with explicit confidence thresholds (`HUMAN_BELOW = 0.7`, documented in `docs/CONFIDENCE.md`), post-run verification, and run-over-run diffs.
- **Synthetic Dataset (`amber/dataset.py`)**: Self-contained generator producing synthetic Project Alpha CSVs (`submittals.csv`, `schedule.csv`, `purchase_orders.csv`, `deliveries.csv`, `specs.csv`, `quotes.csv`) and multi-day `scenario.json` (fictional vendors, `.example` emails, synthetic `DEV-*` device IDs).

## Challenges We Ran Into
- **Live LLM `503` spikes & plain-text stops**: During live Gemini testing, transient `503 UNAVAILABLE` errors and occasional plain-text endings without `finish_job` occurred; we solved both with exponential backoff/fallback (`_call_with_retry`) and a one-time structured finish nudge (`_append_user_nudge`).
- **LLM numeric drift (`float` vs `slack`) & bare citations**: Early live Gemini runs exposed two subtle failure modes—mixing up `float_days` with `slack_days` on Unseen Job 1 and citing bare `"specs.csv"` without a row number on Unseen Job 4. Our verifier (`amber/verifier.py`) caught both immediately, and we fixed them at the root by renaming the specialist field to `activity_baseline_float_days`, defining `slack_days` cleanly in tool/system prompts, and adding a pre-save one-shot citation repair + `needs_human` fallback in `LLMPlanner`—bringing all 4 unseen live Gemini jobs on Dec 5, 2026 to `0` verifier failures.
- **Post-crash completeness**: After simulating a kill mid-batch, the resuming LLM needed exact returned IDs from `list_late_submittals` and prior rejection comments in `digest()` so it finished chasing the remaining unchased IDs without duplicating the pre-crash send.

## Accomplishments That We're Proud Of
- **22 / 22 automated tests passing** (`tests/test_agent.py`), including live MCP stdio round-trips, adversarial prompt-injection tests, verifier error catching, `schedule_risk` field clarity & citation repair, CLI interactive approvals, and LLM kill/restart idempotency.
- **Verified across fresh live Gemini runs (Dec 5, 2026)** at ~\$0.003–\$0.006 per unseen single job (`14.0–26.3s`, `0` verifier failures across all 4 unseen jobs), with the full 3-job multi-day demo completing at `\$0.0371` (`147.4s`, `43` calls). Offline demo finishes in `~7.5s` (`12` emails sent, `0` duplicates).
- **Clean-clone verified** in an isolated virtual environment from `requirements.txt` with 0 leaked secrets in git history.

## What We Learned
In construction procurement, wrapping an LLM around tools is not enough—reliability comes from deterministic state, idempotency keys, untrusted-data boundaries, post-run numeric verification against ground-truth CSVs, and honest human escalation whenever confidence drops below `0.7`.

## What's Next
- Connect real project mailboxes (IMAP/Graph), Procore/ACC submittal logs, and ERP PO systems.
- Plug in Track 3 PDF/drawing spec extraction and vendor pre-qualification MCP servers.
- Add dollar-value and critical-path policy rules for multi-tier approvals.

## Judging Criteria Mapping
| Criterion | How Amber Computer Delivers |
|---|---|
| **Accuracy** | Deterministic specialists recompute float/slack, PO shortfalls, and spec checks; `amber/verifier.py` catches numeric mismatches (`slack_days`, `short_by`, kAIC, lead days) and bad citations before output. |
| **Customer Value** | Takes any plain-English job (`run_demo.py`, CLI, MCP), shows day-over-day `"What changed"` diffs, and gives PMs a clean interactive approval screen (`cli approvals` & local web UI) showing draft body, reason, confidence, and sources. |
| **Trustworthiness** | Approval gate on irreversible actions (no bulk auto-approve), `<<<UNTRUSTED_DATA>>>` + prompt-injection alerts (`EM-4-1`), code-calibrated confidence (`docs/CONFIDENCE.md`), zero invented vendors/ETAs (`SUB-008`, `D-06`, `Q-03` escalated). |
| **Build Quality** | Clean modular package (`amber/`), 8-tool FastMCP stdio server, 22 passing pytest tests, clean-clone verified from `requirements.txt`, documented real `gemini-3.5-flash-lite` cost/latency metrics, MIT licensed. |
