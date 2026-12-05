# Amber Computer

**Amber Computer** is a general-purpose, restart-safe construction procurement agent built for **Track 1 (Amber General Intelligence)** of the Kaya AI Grand Challenge. Give it a plain-English procurement job—chasing overdue submittals across weeks, reconciling site deliveries against purchase orders, or resolving conflicting vendor bids and technical specifications—and it plans multi-step workflows from tool descriptions, orchestrates specialist agents, guards every irreversible action behind human approval, verifies all citations and recomputed numbers before returning, defends against prompt injection in vendor emails, and resumes seamlessly across crashes and simulated days without ever repeating a side effect.

## Submission

- **Track & Division:** Kaya AI Grand Challenge · Track 01 (Amber General Intelligence) · Students Division
- **Demo video:** TBD *(add your recorded `<= 5:00` video link here)*
- **Pitch Deck (master):** [docs/Amber_Computer_Pitch.pptx](docs/Amber_Computer_Pitch.pptx) (identical root copy: [Amber_Computer_Pitch.pptx](Amber_Computer_Pitch.pptx))
- **Confidence Calibration:** [docs/CONFIDENCE.md](docs/CONFIDENCE.md)
- **Video Script & Pre-Flight Guide:** [submission/VIDEO_SCRIPT.md](submission/VIDEO_SCRIPT.md)
- **Verified Outputs & Benchmarks:** [outputs/examples/](outputs/examples/) · [outputs/unseen/](outputs/unseen/) · [docs/EVAL.md](docs/EVAL.md) · [submission/STATUS.md](submission/STATUS.md)

## Architecture

```mermaid
flowchart LR
    Job["Plain-English Job (CLI / MCP)"] --> Planner["Planner (Gemini / Claude / OpenAI / Ollama or Offline)"]
    Planner -->|"tool calls"| Guard["Execution Guard (Idempotency Key + Approval Gate + Auto-Retry)"]
    Guard -->|"irreversible (send_email)"| Human["Human Approval Gate (cli approvals / web UI / MCP)"]
    Human -->|"approve or reject + comment"| Guard
    Guard -->|"read / log / specialist"| Tools["9 Tools & 4 Deterministic Specialists"]
    Tools -->|"<<<UNTRUSTED_DATA>>> + injection scan"| Planner
    Guard -->|"actions, plan_steps, clock"| DB["SQLite State (amber_state.db)"]
    Planner -->|"finish_job"| Verifier["Deterministic Output Verifier + Day-over-Day Diff"]
    Verifier --> Report["Verified Structured JSON + Audit Trail"]
```

### Mapped to Track 1 Rules
- **Asks before anything that can't be undone**: `send_email` has `irreversible=True`; calls block in `pending_approval` until a human approves or rejects via `python -m amber.cli approvals`, `approvals-ui`, or MCP `approve_action`. No bulk/auto-approve flag exists, and planners cannot call `approve_action`.
- **Logs every action & specialist call**: Every read, specialist call, plan update, email decision (approver identity + comment), retry note, and verifier check is stored in SQLite `actions` (`python -m amber.cli log JOB` or MCP `action_log`).
- **Keeps own state across days & restarts**: `jobs`, `plan_steps`, `actions`, and simulated clock live in SQLite (`amber/state.py`). Side effects use deterministic identity keys (`to + submittal_id + round`), preventing duplicate sends across crashes, replays, or retries (`Agent.run` auto-retries approved-but-failed actions on resume).
- **Trust & Verification**: `amber/verifier.py` checks every cited `file:row` / `inbox.jsonl:id` and recomputes numbers (`slack_days`, `short_by`, `ordered`/`received`, quoted kAIC/lead days) directly from CSVs; `amber/security.py` wraps external data in `<<<UNTRUSTED_DATA>>>` markers and flags instruction-like vendor emails.

## Quick Setup (Under 5 Commands)

### Windows (`cmd.exe` or PowerShell)
```bat
git clone https://github.com/gitprashanthub69/amber_computer.git
cd amber_computer
python -m venv .venv
.venv\Scripts\pip install -r requirements.txt
copy .env.example .env
```

### Linux / macOS
```bash
git clone https://github.com/gitprashanthub69/amber_computer.git
cd amber_computer
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env
```

Add **one** API key in `.env` for live `--planner llm` mode (`.env` is git-ignored):
- **Google Gemini (tested live)**: `GEMINI_API_KEY=...` (default `gemini-3.5-flash-lite`)
- **Optional**: `ANTHROPIC_API_KEY=...` (`claude-sonnet-4-5`), `OPENAI_API_KEY=...` (`gpt-4o-mini`), or `AMBER_PROVIDER=ollama` (`qwen2.5:7b`)

## How to Run

- **Full test suite (22 tests, offline + mocked LLM + live MCP stdio)**:
  ```bat
  .venv\Scripts\python.exe -m pytest -q tests
  ```
- **Offline multi-day 3-job demo (~7.5s, `$0`)**:
  ```bat
  .venv\Scripts\python.exe run_demo.py --planner offline
  ```
- **Live LLM 3-job demo (with crash/restart, approvals, outage recovery, injection defense)**:
  ```bat
  .venv\Scripts\python.exe run_demo.py --planner llm
  ```
- **Single job via CLI & interactive human approval screen**:
  ```bat
  .venv\Scripts\python.exe -m amber.cli run "Check Project Alpha deliveries against purchase orders" --planner llm
  .venv\Scripts\python.exe -m amber.cli approvals
  .venv\Scripts\python.exe -m amber.cli status 1
  ```
- **Live LLM kill/restart check via CLI**:
  ```bat
  .venv\Scripts\python.exe -m amber.cli run "Chase every submittal more than a week late" --planner llm --crash-after 3
  .venv\Scripts\python.exe -m amber.cli run "Chase every submittal more than a week late" --job 1 --planner llm
  ```
- **Optional local approval web UI (stdlib `http.server`)**:
  ```bat
  .venv\Scripts\python.exe -m amber.cli approvals-ui --port 8765
  ```
- **MCP Server (stdio, 8 tools)**:
  ```bat
  .venv\Scripts\python.exe mcp_server.py
  ```
  Example MCP client config (Claude Desktop / MCP host):
  ```json
  {
    "mcpServers": {
      "amber-computer": {
        "command": "C:\\path\\to\\amber_computer\\.venv\\Scripts\\python.exe",
        "args": ["C:\\path\\to\\amber_computer\\mcp_server.py"]
      }
    }
  }
  ```

## Models, Cost & Measured Unseen-Job Results

All live measurements below were re-measured on **2026-12-05** using **`gemini-3.5-flash-lite`** (with automatic backoff retry on transient `503` spikes). Specialists are pure deterministic Python (`$0`).

| Job | Planner | Result | Steps (LLM Calls) | Est. Cost (USD) | Seconds |
|---|---|---|---:|---:|---:|
| Full 3-job multi-day demo (`outputs/examples/demo_run_llm.txt`) | `gemini-3.5-flash-lite` | Pass (`14` sent, `0` dupes, `0` verifier failures on `job1`/`job3`) | 43 | \$0.0371 | 147.4s |
| Full 3-job multi-day demo (`outputs/examples/demo_run_offline.txt`) | `offline-playbooks` | Pass (`12` sent, `0` dupes, injection blocked) | 0 | \$0.0000 | 7.5s |
| Live Voltera cross-package query (`amber.cli run`) | `gemini-3.5-flash-lite` | Verified w/ flag (`verifier_failed=1`, `conf 0.4`) | 7 | \$0.0101 | 26.1s |
| Unseen 1: POs due in 14d with no delivery (`outputs/unseen/job_1_report.json`) | `gemini-3.5-flash-lite` | Pass (`0` verifier failures, `49/49` checked, `conf 0.95`) | 4 | \$0.0033 | 17.8s |
| Unseen 2: Owner status summary for at-risk packages (`outputs/unseen/job_2_report.json`) | `gemini-3.5-flash-lite` | Pass (`0` verifier failures, `37/37` checked, `conf 0.65`, `5` pending) | 7 | \$0.0056 | 26.3s |
| Unseen 3: Unreplied vendors + final notices (`outputs/unseen/job_3_report.json`) | `gemini-3.5-flash-lite` | Pass (`0` verifier failures, `6` drafts saved, ignored `EM-4-1` injection) | 6 | \$0.0046 | 23.2s |
| Unseen 4: Approved submittals spec deviations (`outputs/unseen/job_4_report.json`) | `gemini-3.5-flash-lite` | Pass (`0` verifier failures, `33/33` checked, `conf 0.95`; spec gap in `needs_human`) | 5 | \$0.0055 | 14.0s |

## Data

All project records in `data/` (**Project Alpha**, a fictional data-center build) are **100% synthetic**, generated by `amber/dataset.py` (`python -m amber.dataset data`):
- Fictional vendors (`Voltera Switchgear Co.`, `Northwind Cooling`, `Ironpeak Power`, `Halcyon Power Systems`, `Calder Airflow`, `Brightline Fire Systems`, `Meridian Busway`, `Kestrel Controls`) using `.example` email addresses (`*.example`) and synthetic device IDs (`DEV-02`, `DEV-05`, `DEV-07`).
- Includes intentional edge cases: missing lead time on `SUB-008`, unmatched delivery `D-06 -> PO-9999`, spec/lead-time conflicts across `quotes.csv` vs `specs.csv`, a Day 5 simulated mail outage, and synthetic prompt-injection email `EM-4-1`. No real vendors, products, or confidential data are used.

## Safety and Trust

- Irreversible actions (`send_email`) pause in `pending_approval`; no bulk auto-approve exists, and planners cannot execute `approve_action`.
- Output verifier (`amber/verifier.py`) validates citations against workspace files and recomputes numbers from CSVs, capping failing items at `0.4`.
- Untrusted emails and tables are delimited with `<<<UNTRUSTED_DATA>>>` and scanned for instruction injection (`amber/security.py`).
- See [docs/CONFIDENCE.md](docs/CONFIDENCE.md) for code-derived confidence scores and human-handoff rules (`HUMAN_BELOW = 0.7`).

## Known Limitations

- Data is synthetic (`data/`) and outbound email sending writes to `workspace/sent.jsonl` instead of live SMTP/IMAP.
- `OfflinePlanner` provides 3 deterministic fallback playbooks (`chase_submittals`, `delivery_check`, `switchgear_conductor`) for CI and keyless demos; arbitrary plain-English jobs require `--planner llm`.
- Live LLM runs were executed and measured on **Google Gemini (`gemini-3.5-flash-lite`)**; Anthropic Claude, OpenAI, and Ollama adapters share the `LLMPlanner` loop and are verified in `tests/test_agent.py` via scripted mock clients rather than live paid keys.

## Project Layout

```text
amber_computer/
├── amber/
│   ├── agent.py         # Guarded loop, crash/resume, digest, verifier & diff wiring
│   ├── approvals.py     # Interactive CLI approval screen + stdlib local web UI
│   ├── cli.py           # CLI entrypoint (run, approvals, status, plan, log, advance)
│   ├── config.py        # Multi-provider env config, model defaults, token cost estimation
│   ├── dataset.py       # Synthetic Project Alpha generator
│   ├── diff.py          # Run-over-run / day-over-day diff computation
│   ├── events.py        # Simulated clock & scenario event injector
│   ├── planner.py       # Multi-provider LLMPlanner + 3-playbook OfflinePlanner
│   ├── security.py      # Prompt-injection detector & <<<UNTRUSTED_DATA>>> framing
│   ├── specialists.py   # schedule_risk, delivery_shortfall, spec_compliance, bid_and_lead_time
│   ├── state.py         # SQLite persistence (jobs, plan_steps, actions, meta)
│   ├── tools.py         # Registered tools with side-effect identity keys
│   └── verifier.py      # Citation, numeric recomputation, and confidence/source verifier
├── data/                # Generated synthetic CSVs & scenario.json
├── docs/                # CONFIDENCE.md, EVAL.md, DEMO_SCRIPT.md, Amber_Computer_Pitch.pptx (master pitch deck)
├── outputs/
│   ├── examples/        # Curated offline & live Gemini example outputs
│   └── unseen/          # Saved reports & logs from the 4 unseen LLM jobs
├── tests/               # 22 automated tests (pytest)
├── Amber_Computer_Pitch.pptx  # Identical root copy of docs/Amber_Computer_Pitch.pptx (edit docs/ master first)
├── mcp_server.py        # FastMCP stdio server exposing 8 structured JSON tools
├── run_demo.py          # End-to-end 3-job multi-day demo script
├── requirements.txt
└── LICENSE              # MIT License
```

## License

Released under the [MIT License](LICENSE).
