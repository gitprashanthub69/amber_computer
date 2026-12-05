# Amber Computer: a general construction-procurement agent (Track 1)

Give it a job in plain English. It plans, maintains persistent multi-day state in SQLite, calls tools and specialist agents, catches disagreements between specialists, asks a human before anything irreversible, and survives crashes and restarts without repeating side effects.

> "Chase every submittal more than a week late, update the log as vendors reply, and tell me which ones put the schedule at risk."

## Quick start
```powershell
# Windows (PowerShell)
.\.venv\Scripts\python.exe -m pytest -v tests                 # 14 tests (offline + mocked LLM + live MCP stdio)
.\.venv\Scripts\python.exe run_demo.py --planner offline      # full 3-job scripted demo, no key needed
.\.venv\Scripts\python.exe mcp_server.py                      # MCP server (stdio) with 8 tools
```

Or create a fresh virtual environment anywhere:
```bash
python -m venv .venv
source .venv/bin/activate   # Windows: .venv\Scripts\activate
pip install -r requirements.txt
pytest -v tests
python run_demo.py --planner offline
```

### Live LLM mode (`--planner llm`)
Copy `.env.example` to `.env` and set **any one** provider (or `AMBER_PROVIDER` + `AMBER_MODEL`):
- **Anthropic Claude**: `ANTHROPIC_API_KEY=...` (default `claude-sonnet-4-5`)
- **Google Gemini**: `GEMINI_API_KEY=...` (default `gemini-3.5-flash-lite`)
- **OpenAI**: `OPENAI_API_KEY=...` (default `gpt-4o-mini`)
- **Local Ollama (offline open-weight)**: `AMBER_PROVIDER=ollama`, `AMBER_OLLAMA_MODEL=qwen2.5:7b`

Then run:
```bash
python run_demo.py --planner llm
python -m amber.cli run "Find which deliveries for Project Alpha are short against the PO"
```

## How it works
```
job (English) -> Planner -> tool calls -> Guard -> tools / specialists -> results -> Planner ... -> structured JSON
                   |                       |  de-dup side effects by stable identity (no double emails)
                   |                       |  irreversible tool? -> queue "pending_approval" (human decides)
                   |                       |  transient failure? -> retry once, else auto-retry on resume
                   v                       v
         SQLite: jobs, persisted plan_steps, action log (reason, sources, approver, notes), simulated clock
```
- **Planner** (`amber/planner.py`): `LLMPlanner` runs native tool-calling loops across Claude, Gemini, OpenAI, or Ollama using only tool descriptions, so it can take jobs it was never hardcoded for. `OfflinePlanner` provides deterministic playbooks for 3 jobs for keyless testing.
- **Tools** (`amber/tools.py`): `read_table`, `search_records`, `list_late_submittals`, `read_inbox`, `draft_email`, `send_email` (`irreversible=True`), `update_submittal_log` (before/after logged), `update_plan` (persists multi-day step statuses), `call_specialist`.
- **Specialists** (`amber/specialists.py`): `schedule_risk`, `delivery_shortfall`, `spec_compliance`, and `bid_and_lead_time` (includes honest lead-time `[min, expected, max]` ranges). Deterministic, source-citing (`file:row`), confidence-scored, sets `needs_human` below `0.7` instead of guessing.
- **Restart & outage safety** (`amber/state.py`, `amber/agent.py`): every action and plan step lives in SQLite. Side-effecting actions use stable identities (e.g., `to + submittal_id + round`), so crashes/replays never double-send. Previously approved actions that failed transiently are auto-retried on resume; rejection comments are preserved in `digest()`.
- **Simulated multi-day clock** (`amber/events.py`): advances days and injects vendor replies, schedule slips, and mail gateway outages.
- **MCP server** (`mcp_server.py`): exposes `run_job`, `list_jobs`, `job_plan`, `pending_approvals`, `approve_action`, `job_status`, `action_log`, and `advance_simulated_days`.

## What the demo shows (`run_demo.py`)
1. **Job A — Day 0 (crash + restart + approval gate)**: crashes after 5 actions, restarts cleanly from SQLite with 0 duplicate emails; PM approves 8 chase emails and rejects 1 (`SUB-006`).
2. **Job A — Day 3 & Day 5 (multi-day waits + outage recovery)**: logs vendor replies, reflects `ACT-040` `-21d` slip (`SUB-004` at `-18d` slack), catches ambiguous reply (`SUB-008`), recovers `SUB-002` automatically after a 2-attempt mail outage (`13` sent, `0` duplicates).
3. **Job B — Unseen job**: reconciles deliveries against POs, flags 2 shortages and orphan delivery `D-06` without guessing.
4. **Job C — Track 1.2 Conductor (specialist disagreement detection)**: coordinates `bid_and_lead_time`, `spec_compliance`, and `schedule_risk` on `PKG-SG480`; catches that commercial leader `Q-01` (Voltera, `$410k`) fails mandatory specs (`42 kAIC` vs `65 kAIC`, `NEMA 1` vs `NEMA 3R`) and has a `90d` vs `150d` lead-time conflict, flags incomplete `Q-03`, and escalates conditional award `Q-02` (`Ironpeak Power`) for PM sign-off.

Outputs are written to `outputs/report_job*.json` and `outputs/action_log_job*.jsonl`.

## Requirement checklist
| Requirement | Implementation |
|---|---|
| Structured JSON output | Unified report JSON: `summary`, `confidence`, `sources`, `plan`, `findings`, `schedule_risks`, `shortages`, `conflicts`, `needs_human`, `pending_approvals` |
| Callable by another agent | `mcp_server.py` (FastMCP stdio, 8 structured JSON tools, verified end-to-end) |
| Sources on every answer | Exact `file:row` / `inbox.jsonl:id` citations rolled up per finding and top-level report |
| Confidence + human handoff | Per-finding and conservative top-level `confidence`; `< 0.7` escalated to `needs_human` |
| Never makes things up | Grounded strictly in synthetic `data/` (`data/README.md`); missing/unmatched items flagged, never guessed |
| Asks before irreversible actions | `send_email` (`irreversible=True`) pauses in `pending_approval`; rejections recorded and respected |
| Full action log & persisted plan | SQLite `actions` + `plan_steps` tables; `python -m amber.cli log JOB` / `plan JOB` |
| Restart-safe across days | SQLite state + idempotent keys + auto-retry of approved-but-failed actions on resume |

## Models, cost & speed
- **Supported LLM backends**: Anthropic Claude (`claude-sonnet-4-5`), Google Gemini (`gemini-3.5-flash-lite`), OpenAI (`gpt-4o-mini`), or local Ollama (`qwen2.5:7b`). Specialists are deterministic Python.
- **Offline mode**: full 3-job multi-day demo runs in ~6.5s at `$0`.
- **Measured live LLM run (`gemini-3.5-flash-lite`)**: full 3-job multi-day demo (`run_demo.py --planner llm`, see `outputs/demo_run_llm.txt`) completed in **172.14s** wall time (`35` model calls, `192,053` input / `13,667` output tokens, estimated cost **~$0.025**).
- Other providers (`claude-sonnet-4-5`, `gpt-4o-mini`, local Ollama) share the same tool-calling loop (`LLMPlanner`) and are verified via mocked tool-loop tests in `tests/test_agent.py`.

## Safety and trust
- Irreversible actions (`send_email`) block in `pending_approval`; no bulk auto-approve flag exists, and planners cannot invoke `approve_action`.
- Deterministic output verification (`amber/verifier.py`) checks every citation, recomputes numbers from CSVs, and caps failing items at `0.4`.
- Untrusted vendor emails and CSV data are framed inside `<<<UNTRUSTED_DATA>>>` blocks and scanned for prompt injections (`amber/security.py`).
- See [docs/CONFIDENCE.md](docs/CONFIDENCE.md) for exact code-derived confidence scores and human-handoff rules (`HUMAN_BELOW = 0.7`).

## Honest limits
- Synthetic dataset (`data/README.md`): fictional vendors, `.example` emails, and synthetic device IDs (`DEV-*`).
- Email sending appends to `workspace/sent.jsonl` rather than connecting to a live SMTP server.
- `OfflinePlanner` covers 3 playbooks for deterministic testing; general arbitrary jobs rely on `--planner llm`.
