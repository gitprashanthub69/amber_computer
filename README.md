# Amber Computer

**Amber Computer** is a general-purpose, restart-safe construction procurement agent built for **Track 1 (Amber General Intelligence)** of the Kaya AI Grand Challenge. Give it a plain-English procurement job—chasing overdue submittals across weeks, reconciling site deliveries against purchase orders, or resolving conflicting vendor bids and technical specifications—and it plans multi-step workflows from tool descriptions, orchestrates specialist agents, guards every irreversible action behind human approval, verifies all citations and recomputed numbers before returning, defends against prompt injection in vendor emails, and resumes seamlessly across crashes and simulated days without ever repeating a side effect.

## Submission

- **Track & Division:** Kaya AI Grand Challenge · Track 01 (Amber General Intelligence) · Students Division
- **Demo video:** TBD *(add your recorded `<= 5:00` video link here)*
- **Pitch Deck (master):** [docs/Amber_Computer_Pitch.pptx](docs/Amber_Computer_Pitch.pptx) (identical root copy: [Amber_Computer_Pitch.pptx](Amber_Computer_Pitch.pptx))
- **Output Schema Contract (`1.0`):** [docs/OUTPUT_SCHEMA.md](docs/OUTPUT_SCHEMA.md) · [docs/report.schema.json](docs/report.schema.json)
- **Confidence Calibration & Brief Ranking:** [docs/CONFIDENCE.md](docs/CONFIDENCE.md)
- **Changelog & Roadmap:** [CHANGELOG.md](CHANGELOG.md) · [docs/ROADMAP.md](docs/ROADMAP.md)
- **Video Script & Pre-Flight Guide:** [submission/VIDEO_SCRIPT.md](submission/VIDEO_SCRIPT.md)
- **Verified Outputs & Benchmarks:** [outputs/examples/](outputs/examples/) · [outputs/unseen/](outputs/unseen/) · [docs/EVAL.md](docs/EVAL.md) · [docs/CONSISTENCY.md](docs/CONSISTENCY.md) · [docs/ROBUSTNESS.md](docs/ROBUSTNESS.md) · [submission/STATUS.md](submission/STATUS.md)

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

- **Full test suite (48 tests, offline + mocked LLM + foreign spreadsheets + xlarge 1,000-row scale + JSON schema + live MCP stdio)**:
  ```bat
  .venv\Scripts\python.exe -m pytest -q tests
  ```
- **Package entrypoint (`python -m amber demo`, zero API key, ~7s)**:
  ```bat
  .venv\Scripts\python.exe -m amber demo
  ```
- **Offline multi-day 3-job demo (~7s, `$0`, writes ASCII + Markdown/HTML briefs under `outputs/`)**:
  ```bat
  .venv\Scripts\python.exe run_demo.py --planner offline
  ```
- **Live LLM 3-job demo (with crash/restart, approvals, outage recovery, injection defense)**:
  ```bat
  .venv\Scripts\python.exe run_demo.py --planner llm
  ```
- **Messy multi-format spreadsheet run (`data_alt/` CSV + `.xlsx` synonyms & noisy dates)**:
  ```bat
  .venv\Scripts\python.exe -m amber run "Check deliveries against purchase orders" --planner offline --data-dir data_alt
  ```
- **20-scenario benchmark harness (`docs/EVAL.md`)**:
  ```bat
  .venv\Scripts\python.exe scripts/eval.py
  ```
- **Single job via CLI (with `--day N` event advance) & interactive human approval screen**:
  ```bat
  .venv\Scripts\python.exe -m amber run "Check Project Alpha deliveries against purchase orders" --planner llm --day 5
  .venv\Scripts\python.exe -m amber run "Find everything across submittals, quotes, and purchase orders for Voltera Switchgear Co. and flag every schedule or spec risk" --planner llm --day 5
  .venv\Scripts\python.exe -m amber approvals
  .venv\Scripts\python.exe -m amber status 1
  ```
- **Live LLM kill/restart check via CLI**:
  ```bat
  .venv\Scripts\python.exe -m amber run "Chase every submittal more than a week late" --planner llm --crash-after 3
  .venv\Scripts\python.exe -m amber run "Chase every submittal more than a week late" --job 1 --planner llm
  ```
- **Optional local approval web UI (stdlib `http.server`)**:
  ```bat
  .venv\Scripts\python.exe -m amber approvals-ui --port 8765
  ```
- **Editable install (optional, after installing `setuptools`)**:
  ```bat
  .venv\Scripts\pip install -e .
  ```
- **MCP Server (stdio, 8 tools)**:
  ```bat
  .venv\Scripts\python.exe mcp_server.py
  ```

  **Running the MCP server:** `mcp_server.py` is a `stdio` server that prints `"Amber MCP server ready (stdio, 8 tools); waiting for client"` to `stderr` and waits silently for an MCP client on `stdin`/`stdout`. **Do not type into the terminal** after starting it; press `Ctrl+C` to stop cleanly. To inspect the registered tools without a client, run the `list_tools` one-liner or configure an MCP host (Claude Desktop, Cursor, etc.):
  ```bat
  .venv\Scripts\python.exe -c "import asyncio, mcp_server; tools = asyncio.run(mcp_server.mcp.list_tools()); [print(t.name, '-', t.description.splitlines()[0]) for t in tools]"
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

All live measurements below were measured on **2026-12-05** on **Google Gemini** (`gemini-3.5-flash-lite` default, with automatic runtime fallback to `gemini-3.1-flash-lite` on transient `503`/`404` responses). Specialists are pure deterministic Python (`$0`). **Note:** `offline-playbooks` (`1.00`) scores are a deterministic regression check against our generator, not an LLM accuracy claim.

| Job | Planner | Result | Steps (LLM Calls) | Est. Cost (USD) | Seconds |
|---|---|---|---:|---:|---:|
| Full 3-job multi-day demo (`outputs/examples/demo_run_llm.txt`, *prior `accuracy-fixes` sweep*) | `gemini-3.1-flash-lite` | Pass (`0` verifier failures: Job A `44/44`, B `9/9`, C `55/55`; `8` sent, `0` dupes) | 33 | \$0.0216 | 249.8s |
| Full 3-job multi-day demo (`outputs/examples/demo_run_offline.txt`) | `offline-playbooks` | Pass (`15` workspace emails across Jobs A–C, `0` dupes, `0` verifier failures, injection blocked) | 0 | \$0.0000 | 8.3s |
| Live Voltera scoped CLI query (`outputs/examples/voltera_report.json`, 3/3 consistent; [docs/CONSISTENCY.md](docs/CONSISTENCY.md)) | `gemini-3.1-flash-lite` | Pass (`verifier_failed=0`, `40/40`, `conf 0.55`, `1` risk + `1` spec fail `Q-01` + `2` conflicts + `1` PO shortage, `8` OOS collapsed) | 6 | \$0.0040 | 35.9s |
| Unseen 1: POs due in 14d with no delivery (`outputs/unseen/job_1_report.json`) | `gemini-3.1-flash-lite` | Pass (`verifier_failed=0`, `51/51`, `conf 0.65`) | 6 | \$0.0035 | 40.6s |
| Unseen 2: Owner status summary for at-risk packages (`outputs/unseen/job_2_report.json`) | `gemini-3.1-flash-lite` | Pass (`verifier_failed=0`, `conf 0.65`) | 5 | \$0.0045 | 44.2s |
| Unseen 3: Unreplied vendors + final notices (`outputs/unseen/job_3_report.json`) | `gemini-3.1-flash-lite` | Pass (`verifier_failed=0`, `25/25`, `conf 0.9`; drafted notices in text, `pending_approvals=0`) | 10 | \$0.0085 | 53.4s |
| Unseen 4: Approved submittals spec deviations (`outputs/unseen/job_4_report.json`) | `gemini-3.1-flash-lite` | Pass (`verifier_failed=0`, `41/41`, `conf 0.6`; spec gaps escalated cleanly) | 7 | \$0.0059 | 46.7s |
| Live `xlarge` 1,000-submittal audit (`docs/EVAL.md`) | `gemini-3-flash-preview` | Pass (`verifier_failed=0`, `2,204/2,204`, `201` risks, `65` rendered lines) | 8 | \$0.3309 *(uncalibrated fallback)* | 54.9s |
| Offline `xlarge` 1,000-submittal chase+risk (`docs/EVAL.md`) | `offline-playbooks` | Pass (`1,533/1,533` verified, `333` queued, `201` risks, `108` rendered lines) | 0 | \$0.0000 | 30.9s |
| Live 3-job demo 5x consistency (`docs/CONSISTENCY.md`) | `gemini-3.1-flash-lite` | Partial (`1/5` completed: `0` verifier fails, `8` sent, `0` dupes; Runs 2–5 blocked by Gemini `500` RPD `429`) | 41 (Run 1) | \$0.0309 | 284.8s |
| 20-Scenario Live Eval Dev Sweep (`Seeds 0..19`, `docs/EVAL.md`) | `gemini-3.1-flash-lite` (`20/20` seeds under `$1` cap) | Late `1.00/1.00`, Risk `1.00/0.99`, Short `0.86/1.00`, Abstain `0.98`, Inj `1.00`, `0` fab cites | 20 seeds | \$0.0107 avg (`$0.2145` total) | 134.5s avg |
| 20-Scenario Held-Out Eval (`Seeds 20..39`, `docs/EVAL.md`) | `gemini-3.5-flash-lite` (`20/20` live) & `offline-playbooks` | **Live `1.00/1.00`** across Late/Risk/Short/Abstain/Inj (`0` fab cites); Offline `1.00/1.00` (`9.5s` avg) | 20 seeds | \$0.0176 avg (`$0.3524` total) | 77.9s avg |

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
│   ├── __main__.py      # Package entrypoint (`python -m amber demo | run ...`)
│   ├── agent.py         # Guarded loop, crash/resume, digest, verifier, diff, schema_version
│   ├── approvals.py     # Interactive CLI approval screen + stdlib local web UI
│   ├── cli.py           # CLI entrypoint (demo, run, approvals, status, plan, log, advance)
│   ├── config.py        # Multi-provider env config, working-day holidays, token cost estimates
│   ├── dataset.py       # Fixed & parametric (small/medium/large/xlarge=1,000) synthetic Project Alpha generator
│   ├── demo.py          # Packaged 3-job multi-day demo runner
│   ├── diff.py          # Run-over-run / day-over-day diff computation
│   ├── events.py        # Simulated clock & scenario event injector
│   ├── ingest.py        # Multi-sheet CSV/XLSX loader, table-scoped column map, date/UOM/float normalization
│   ├── planner.py       # Multi-provider LLMPlanner (RPM/404 retry) + generic offline playbooks & chase ladder
│   ├── render.py        # <100-col ASCII brief renderer (capped top-15 tables + count summaries) + Markdown & HTML
│   ├── replies.py       # Deterministic vendor email parser (relative dates, partials, OOO, wrong-sender)
│   ├── scope.py         # Dynamic workspace entity index & job-scope filtering with out-of-scope summary
│   ├── security.py      # Prompt-injection detector & <<<UNTRUSTED_DATA>>> framing
│   ├── specialists.py   # schedule_risk (P50/P80, working days, float_unknown), delivery_shortfall (UOM), spec_compliance, bid_and_lead_time
│   ├── state.py         # SQLite WAL persistence (jobs, plan_steps, actions, meta)
│   ├── tools.py         # Registered tools with side-effect identity keys & row-preserving CSV updates
│   ├── verifier.py      # Citation (CSV/XLSX/inbox), numeric recomputation, and confidence/source verifier
│   └── workflows.py     # Shared deterministic chase sub-workflow (ETA parse, ladder, cooldown, gated send)
├── data/                # Clean synthetic Project Alpha CSVs, history.csv, scenario.json & ground_truth.json
├── data_alt/            # Messy synonym-header & mixed-date XLSX/CSV synthetic dataset
├── docs/                # CONFIDENCE.md, CONSISTENCY.md, EVAL.md, OUTPUT_SCHEMA.md, report.schema.json, ROADMAP.md, ROBUSTNESS.md, Amber_Computer_Pitch.pptx
├── outputs/
│   ├── examples/        # Curated offline & live Gemini example outputs
│   └── unseen/          # Saved reports & logs from the 4 unseen LLM jobs
├── scripts/
│   └── eval.py          # Dev (0..19) & held-out (20..39) precision/recall evaluation harness
├── tests/               # 48 automated tests + tests/foreign_data/ hand-written foreign registers
├── Amber_Computer_Pitch.pptx  # Identical root copy of docs/Amber_Computer_Pitch.pptx (edit docs/ master first)
├── CHANGELOG.md
├── mcp_server.py        # FastMCP stdio server exposing 8 structured JSON tools
├── pyproject.toml       # Editable package & console script (`amber`) metadata
├── run_demo.py          # Wrapper delegating to amber.demo
├── requirements.txt
└── LICENSE              # MIT License
```

## License

Released under the [MIT License](LICENSE).
