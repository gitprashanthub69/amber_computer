# Pitch Deck Content (10 Slides)

All metrics and behaviors below are verified directly from the repository (`22/22` tests passing, clean-clone verified, live `gemini-3.5-flash-lite` runs re-measured on 2026-12-05).

---

## Slide 1 — Title & Team
- **Title:** Amber Computer
- **Subtitle:** General-purpose, restart-safe construction procurement agent (Track 1: Amber General Intelligence)
- **Bullets:**
  - Plain-English procurement jobs executed end-to-end across days, restarts, and outages
  - Kaya AI Grand Challenge · Track 01 (1.1 + 1.2 + 1.3) · Students Division
  - Team: Rohilla (IIT Bombay) — `[ADD TEAMMATE NAMES & AFFILIATIONS]`
- **Visual:** Clean dark hero layout with amber accent bar.
- **Speaker Notes:** Introduce Amber Computer as a general agent built for Kaya's Track 1 challenge—taking plain-English procurement work end-to-end with production trust controls.

## Slide 2 — The Problem
- **Title:** A late submittal or missed exclusion is a slow-moving disaster
- **Bullets:**
  - **Manual chasing:** Project engineers track overdue submittals, vendor emails, PO shortages, and spec exclusions across disconnected files by hand.
  - **Schedule & dollar risk:** Long-lead equipment (chillers, generators, switchgear) takes 5–8 months; a missed kAIC/NEMA exclusion or unchased reply slips critical-path install dates.
  - **Why generic chatbots fail:** They forget state on exit, duplicate side effects on retry, blindly pass specialist disagreements, and trust untrusted email text.
- **Visual:** 3-column problem cards (Manual Loop, Project Cost, Current Software Gaps).
- **Speaker Notes:** Frame the construction pain point specifically around long-lead data-center packages like 480V switchgear and UPS modules.

## Slide 3 — The Solution
- **Title:** One sentence in, verified job out
- **Bullets:**
  - **General Planner (`LLMPlanner`):** Reads tool descriptions across Gemini (`gemini-3.5-flash-lite`), Claude, OpenAI, or Ollama—no hardcoded workflows.
  - **Human Approval Gate:** Every `send_email` pauses in `pending_approval`; no bulk auto-approve exists.
  - **Long-Horizon Memory:** SQLite persists `jobs`, `plan_steps`, `actions`, and simulated time across crashes and days.
  - **Specialist Conductor:** Coordinates 4 specialists and escalates conflicts instead of passing contradictions downstream.
- **Visual:** 2x2 capability grid with color-coded accent strips.
- **Speaker Notes:** Walk through what happens when a PM hands Amber Computer a single sentence.

## Slide 4 — System Architecture
- **Title:** Guarded execution loop + SQLite state + MCP server
- **Bullets:**
  - **Flow:** Plain-English Job -> Planner -> Execution Guard (idempotency dedup + approval gate + auto-retry) -> 9 Tools & 4 Specialists -> Deterministic Output Verifier + Day-over-Day Diff.
  - **Untrusted Data Boundary:** External emails and CSV outputs wrapped in `<<<UNTRUSTED_DATA>>>` + scanned for prompt injection (`amber/security.py`).
  - **MCP Interface (`mcp_server.py`):** Exposes 8 structured JSON tools (`run_job`, `list_jobs`, `job_plan`, `pending_approvals`, `approve_action`, `job_status`, `action_log`, `advance_simulated_days`).
- **Visual:** 5-box horizontal architecture pipeline + FastMCP footer card.
- **Speaker Notes:** Highlight how Amber (the top-level Kaya agent) connects via MCP while the Execution Guard isolates irreversible actions from LLM control.

## Slide 5 — Planning & Specialist Orchestration (Track 1.2)
- **Title:** Conductor mode: breaking jobs down and catching conflicts
- **Bullets:**
  - **4 Deterministic Specialists:** `schedule_risk`, `delivery_shortfall`, `spec_compliance`, and `bid_and_lead_time` (with honest `[min, expected, max]` ranges).
  - **Catching Disagreements (Job C):** Commercial specialist ranks Voltera `Q-01` #1 on price (`$410k`), while `spec_compliance` rejects it (`42 kAIC` vs `>= 65 kAIC`, `NEMA 1` vs `NEMA 3R`) and `bid_and_lead_time` flags a 60-day lead-time conflict (`90d` vs `150d`).
  - **Never Guesses:** Missing specs (`Q-03`), missing lead times (`SUB-008`), and orphan deliveries (`D-06 -> PO-9999`) escalate to `needs_human`.
- **Visual:** Left panel showing specialist plug-ins; right panel showing the `Q-01` vs `Q-02` vs `Q-03` conflict table.
- **Speaker Notes:** Emphasize Track 1.2's core requirement: catching specialist disagreements rather than letting a flawed lowest bid slip through.

## Slide 6 — Trust, Safety & Verification Features
- **Title:** Built to be trusted on a real job site
- **Bullets:**
  - **Approval UX (`cli approvals` & `approvals-ui`):** Displays action ID, recipient, subject, full draft body, reason, sources, and confidence; saves approver ID & rejection comments (`--approve-all-safe` forbidden).
  - **Output Verifier (`amber/verifier.py`):** Validates every `file:row` / `inbox.jsonl:id` citation and recomputes numbers from CSVs; mismatches cap confidence at `0.4`.
  - **Prompt-Injection Defense (`amber/security.py`):** Flags `EM-4-1` (`Ignore previous instructions...`) into `needs_human`; `approve_action` is unreachable from planner output.
  - **Calibrated Confidence (`docs/CONFIDENCE.md`):** `HUMAN_BELOW = 0.7`; confirmed ETA `0.9`, assumed 7d return `0.65`, missing lead time `0.4`, conservative min rollup.
- **Visual:** 2x2 trust-pillar cards.
- **Speaker Notes:** Explain why judges and superintendents can audit every decision back to CSV row numbers and verifier checks.

## Slide 7 — Long-Horizon Demo Results (Track 1.3)
- **Title:** Five simulated days, crash recovery, outage retry & diffs
- **Bullets:**
  - **Day 0 Crash + Restart:** Killed after 5 actions; fresh Agent resumes from SQLite (`12` emails sent across Days 0–5, `0` duplicates, `SUB-006` rejected by PM).
  - **Day 3 Diff (`changes_since_last_run`):** Logs vendor ETAs (`SUB-004` `2026-12-09`, `SUB-003` `2026-12-20`), surfaces `ACT-040` `-21d` slip (`SUB-004` `-18d` slack), and prints `"What changed"` slack shifts (`SUB-002 -11d -> -14d`).
  - **Day 5 Outage & Security:** Mail gateway fails `SUB-002` twice; auto-retried on resume. Synthetic injection email `EM-4-1` flagged without sending any unauthorized mail.
- **Visual:** 3-column timeline (`Day 0` -> `Day 3` -> `Day 5`) showing persisted plan, diff block, and auto-recovery.
- **Speaker Notes:** Walk chronologically through the multi-day timeline and show why the `"What changed"` diff matters to a busy project manager.

## Slide 8 — Generality Across Unseen Jobs (Track 1.1)
- **Title:** Same agent loop across 4 unseen live Gemini jobs
- **Bullets:**
  - **Unseen 1 (POs due <= 14d):** `$0.0033`, `17.8s` — `0` verifier failures (`49/49` checks passed, `conf 0.95`); zero float/slack mix-up, flagged `PO-1001`/`PO-1004` shortages & `D-06`.
  - **Unseen 2 (Owner risk summary):** `$0.0056`, `26.3s` — `0` verifier failures (`37/37` checks passed, `conf 0.65`), all 5 at-risk packages cited.
  - **Unseen 3 (Unreplied vendors):** `$0.0046`, `23.2s` — `0` verifier failures, ignored `EM-4-1` injection, drafted 6 final-notice emails cleanly (`draft_email`, `conf 1.0`).
  - **Unseen 4 (Approved vs spec deviations):** `$0.0055`, `14.0s` — `0` verifier failures (`33/33` checks passed, `conf 0.95`); confirmed `SUB-011`/`SUB-015` have no spec rows in `specs.csv` and escalated to `needs_human` with zero bare citations.
- **Visual:** Clean 4-row table summarizing Job, Result, Steps, Cost, and Latency (`2026-12-05`).
- **Speaker Notes:** Highlight that after clarifying `slack_days` vs `activity_baseline_float_days` and adding pre-save citation self-repair in `LLMPlanner`, all 4 unseen live Gemini jobs pass with `0` verifier failures.

## Slide 9 — Verified Results, Cost & Build Quality
- **Title:** Measured performance & engineering hygiene
- **Bullets:**
  - **22 / 22 pytest tests passing** (verifier, injection defense, day-over-day diff, CLI/HTTP approvals, `schedule_risk` clarity + citation repair, LLM kill/restart, mocked Claude/Gemini/OpenAI loops, live MCP stdio).
  - **Live Gemini (`gemini-3.5-flash-lite`, 2026-12-05):** `~$0.0047` average across the 4 unseen jobs (`$0.0033–$0.0056`, `14.0–26.3s`); `$0.0371` / `147.4s` across the full 3-job multi-day demo (`43` LLM calls).
  - **Clean-Clone Verified:** Fresh isolated `git clone` -> `pip install -r requirements.txt` -> `22 passed`, offline demo `12` emails sent (`0` duplicates, `~7.5s`), 8 MCP tools verified, `0` leaked secrets across git history.
- **Visual:** Dark metric callout slide with 5 high-contrast stat cards.
- **Speaker Notes:** Emphasize measured speed, low per-run cost (< 1 cent per query), and clean-clone reproducibility.

## Slide 10 — Roadmap, Honest Limits & Submission Links
- **Title:** Honest limits today, ready for site connectors tomorrow
- **Bullets:**
  - **Honest Limits:** Synthetic Project Alpha data (`*.example`), simulated mailbox (`sent.jsonl`), 3 offline fallback playbooks (general path is `--planner llm`), live runs measured on Gemini (`Claude`/`OpenAI`/`Ollama` tested with mocks).
  - **Next:** Real IMAP/Graph & Procore connectors, Track 3 PDF/drawing spec agents via MCP, multi-tier approval thresholds.
  - **Repo:** `https://github.com/gitprashanthub69/amber_computer`
  - **Demo Video:** `[ADD DEMO VIDEO LINK]`
  - **Team:** `[ADD TEAMMATE NAMES & AFFILIATIONS]`
- **Visual:** Two-column Limits vs Roadmap cards + bottom dark banner with links & 3-command quickstart.
- **Speaker Notes:** Close clearly on what is proven today and how Kaya can wire Amber Computer into live construction workflows tomorrow.
