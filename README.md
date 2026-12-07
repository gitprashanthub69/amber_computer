# Amber Computer

[![Tests](https://github.com/gitprashanthub69/amber_computer/actions/workflows/tests.yml/badge.svg)](https://github.com/gitprashanthub69/amber_computer/actions/workflows/tests.yml)

General-purpose, restart-safe construction procurement agent built for **Track 1 (Amber General Intelligence)** of the Kaya AI Grand Challenge.
Plans multi-step jobs in plain English, pauses every irreversible action for human approval, defends against prompt injection, verifies every citation against source files, and resumes cleanly across crashes and days.

## Cockpit at a Glance

> **0 fabricated citations across 80 eval runs (`40` live Gemini + `40` offline in [docs/EVAL.md](docs/EVAL.md)) · Deterministic verification · Crash-safe SQLite outbox · Offline `$0` mode + Live Gemini (`$0.0128`/scenario held-out avg, `1.00` Late/Risk/Shortage/Abstain/Injection Recall across `20` held-out seeds)**

| Brief, Schedule Risks & Injection Alert (`cockpit_brief.png`) | Multi-Page PDF Inspector & Track 1.2 Conflicts (`cockpit_pdf_inspector.png`) |
|---|---|
| ![Amber Cockpit Brief and CSV Provenance](docs/img/cockpit_brief.png) | ![Amber Cockpit Voltera Q-01 PDF Page 2 Inspector](docs/img/cockpit_pdf_inspector.png) |

Regenerate both hero screenshots locally (requires optional `playwright` + Chromium; skipped cleanly in minimal CI): `python scripts/make_screenshots.py`.

## Submission

- **Track & Division:** Kaya AI Grand Challenge · Track 01 (Amber General Intelligence) · Students Division
- **Judge Walkthrough & Data Provenance:** [docs/JUDGE_GUIDE.md](docs/JUDGE_GUIDE.md) · [docs/DATA.md](docs/DATA.md)
- **Demo video:** TBD *(add your recorded `<= 5:00` video link here)*
- **Pitch Deck:** [docs/Amber_Computer_Pitch.pptx](docs/Amber_Computer_Pitch.pptx)
- **Output Schema Contract (`1.1`):** [docs/OUTPUT_SCHEMA.md](docs/OUTPUT_SCHEMA.md) · [docs/report.schema.json](docs/report.schema.json)
- **Confidence, Calibration, Verification & Security:** [docs/CONFIDENCE.md](docs/CONFIDENCE.md) · [docs/CALIBRATION.md](docs/CALIBRATION.md) · [docs/REDTEAM.md](docs/REDTEAM.md) · [docs/VERIFICATION.md](docs/VERIFICATION.md) · [docs/ROADMAP.md](docs/ROADMAP.md) · [CHANGELOG.md](CHANGELOG.md)
- **Verified Outputs & Benchmarks:** [outputs/examples/](outputs/examples/) · [outputs/unseen/](outputs/unseen/) · [docs/EVAL.md](docs/EVAL.md) · [docs/CONSISTENCY.md](docs/CONSISTENCY.md) · [docs/ROBUSTNESS.md](docs/ROBUSTNESS.md)

## Quickstart (no API key needed)

```bash
pip install -r requirements.txt
pip install -e .
python -m amber demo
```

## Live-Mode Setup (Optional, for `--planner llm`)

### Windows (`cmd.exe` or PowerShell)
```bat
git clone https://github.com/gitprashanthub69/amber_computer.git
cd amber_computer
python -m venv .venv
.venv\Scripts\pip install -r requirements.txt
.venv\Scripts\pip install -e .
copy .env.example .env
```

### Linux / macOS
```bash
git clone https://github.com/gitprashanthub69/amber_computer.git
cd amber_computer
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
pip install -e .
cp .env.example .env
```

Add **one** API key in `.env` for live `--planner llm` mode (`.env` is git-ignored):
- **Google Gemini (tested live)**: `GEMINI_API_KEY=...` (default `gemini-3.5-flash-lite`)
- **Optional**: `ANTHROPIC_API_KEY=...` (`claude-sonnet-4-5`), `OPENAI_API_KEY=...` (`gpt-4o-mini`), or `AMBER_PROVIDER=ollama` (`qwen2.5:7b`)

## Architecture

```mermaid
flowchart LR
    Job["Plain-English Job (CLI / MCP)"] --> Planner["Planner (Gemini / Claude / OpenAI / Ollama or Offline)"]
    Planner -->|"tool calls"| Guard["Execution Guard (Idempotency Key + Approval Gate + Auto-Retry)"]
    Guard -->|"irreversible (send_email)"| Human["Human Approval Gate (cli approvals / web UI / MCP)"]
    Human -->|"approve or reject + comment"| Guard
    Guard -->|"read / PDF / log / specialist"| Tools["12 Agent Tools & 5 Specialists (In-Process or MCP)"]
    Tools -->|"<<<UNTRUSTED_DATA>>> + injection scan"| Planner
    Guard -->|"actions, plan_steps, clock"| DB["SQLite State (amber_state.db)"]
    Planner -->|"finish_job"| Sweep["Deterministic Security Sweep (All Inbox + Docs)"]
    Sweep --> Verifier["Deterministic Verifier (CSV/XLSX/PDF/Inbox + Semantics)"]
    Verifier --> Report["Verified JSON + Cockpit Provenance + .eml Outbox"]
```

### Mapped to Track 1 Rules
- **Asks before anything that can't be undone**: `send_email` has `irreversible=True`; calls block in `pending_approval` until a human approves or rejects via `python -m amber approvals`, the Swiss Amber Cockpit (`python -m amber ui` / `approvals-ui`), or MCP `approve_action`. Approval atomically commits a durable SQLite `outbox` record keyed by `action_id`; delivery writes `outbox/act_<id>_...eml` via atomic temp-file replacement and appends `sent.jsonl` idempotently by `action_id` before committing `outbox='exported'` + `actions='done'` together. No bulk/auto-approve flag exists, and planners cannot call `approve_action`.
- **Logs every action & specialist call**: Every table read, PDF page read, specialist call (in-process or over `specialists_mcp.py` stdio), plan update, email decision (approver identity + comment), retry note, and verifier check is stored in SQLite `actions` (`python -m amber log JOB` or MCP `action_log`).
- **Keeps own state across days & restarts**: `jobs`, `plan_steps`, `actions`, `outbox`, and simulated clock live in SQLite (`amber/state.py`). Side effects use deterministic identity keys (`to + submittal_id + round`) plus SQLite-backed outbox reconciliation (`Agent.run` recovers incomplete `approved` / `failed` actions without duplicating `.eml` files or `sent.jsonl` rows even if a crash occurs between disk writes and SQLite commit).
- **Trust & Verification**: Before building any final report (offline, LLM, chase workflow, or MCP `run_job`), `Agent._run_security_sweep` deterministically scans all visible inbox emails and attached/workspace documents (`reason="security sweep"`, idempotent across same-day resumes), surfacing alerts into `security_alerts`, `needs_human`, and the brief's `SECURITY / TRUST` block. `amber/verifier.py` checks every cited `file.csv:row N`, `file.xlsx:row N`, `file.pdf:page N`, `inbox.jsonl:id`, and verbatim `evidence_span`, verifies numeric/spec claims against tables and PDF page text, and recomputes goal semantics; `amber/security.py` frames untrusted outputs with `<<<UNTRUSTED_DATA>>>` markers.

## How to Run

- **Test suite (`108` total — full `pytest -q tests` runs everything including CI; fast path skips `7` `@pytest.mark.slow` scale/fuzz/`xlarge`/Chromium tests via `-m "not slow"`):**
  ```bat
  .venv\Scripts\python.exe -m pytest -q tests
  .venv\Scripts\python.exe -m pytest -q -m "not slow" tests
  ```
- **Environment & audit health checks (`--version`, `doctor`, `verify-log`, `whatif`, `brief`, `import-inbox`):**
  ```bat
  .venv\Scripts\python.exe -m amber --version
  .venv\Scripts\python.exe -m amber doctor
  .venv\Scripts\python.exe -m amber verify-log
  .venv\Scripts\python.exe -m amber whatif SUB-001 --slip 10
  ```
- **Swiss Black-and-White Amber Cockpit Web UI (clickable citations + PDF page inspector + crash/resume + approval gate):**
  ```bat
  .venv\Scripts\python.exe -m amber ui --port 8765
  ```
- **Package entrypoint (`python -m amber demo`, zero API key, ~11s):**
  ```bat
  .venv\Scripts\python.exe -m amber demo
  ```
- **Offline multi-day 3-job demo (~11s, `$0`, writes ASCII + Markdown/HTML briefs + `.eml` outbox under `outputs/` & `workspace/outbox/`):**
  ```bat
  .venv\Scripts\python.exe run_demo.py --planner offline
  ```
- **Live LLM 3-job demo (with crash/restart, approvals, outage recovery, injection defense):**
  ```bat
  .venv\Scripts\python.exe run_demo.py --planner llm
  ```
- **Messy multi-format spreadsheet run (`data_alt/` CSV + `.xlsx` synonyms & noisy dates, offline or live):**
  ```bat
  .venv\Scripts\python.exe -m amber run "Check deliveries against purchase orders" --planner offline --data-dir data_alt
  .venv\Scripts\python.exe -m amber run "Check deliveries against purchase orders and flag shortages, unit mismatches, or anomalies" --planner llm --data-dir data_alt
  ```
- **Live cross-document Voltera query (PDF vendor quotes + submittals + CSVs + specs, `--day 5`):**
  ```bat
  .venv\Scripts\python.exe -m amber run "Inspect workspace vendor PDF quotes and project tables for Voltera Switchgear Co. across submittals, quotes, PDFs, specs, and purchase orders, citing exact PDF pages and CSV rows for every schedule, shortage, or spec risk" --planner llm --day 5
  ```
- **20-scenario benchmark harness (`docs/EVAL.md`):**
  ```bat
  .venv\Scripts\python.exe scripts/eval.py
  ```
- **Live kill/restart & approvals via CLI (`--crash-after` -> resume -> `approvals`):**
  ```bat
  .venv\Scripts\python.exe -m amber run "Chase every submittal more than a week late" --planner llm --crash-after 2
  .venv\Scripts\python.exe -m amber run "Chase every submittal more than a week late" --job 1 --planner llm
  .venv\Scripts\python.exe -m amber approvals
  .venv\Scripts\python.exe -m amber status 1
  ```
- **MCP Servers & Live Client Walkthrough (`mcp_server.py` 8 tools + `specialists_mcp.py` 6 specialist tools):**
  ```bat
  .venv\Scripts\python.exe mcp_server.py
  .venv\Scripts\python.exe specialists_mcp.py
  .venv\Scripts\python.exe scripts/mcp_client_demo.py --planner llm
  ```

  **Running over MCP (`mcp_server.py` & `specialists_mcp.py`):** Set `AMBER_SPECIALISTS_MCP=1` to route `call_specialist` through `specialists_mcp.py` over real MCP JSON-RPC stdio instead of in-process calls. `mcp_server.py` waits silently for an MCP client on `stdin`/`stdout` (press `Ctrl+C` to stop). Example MCP host config:
  ```json
  {
    "mcpServers": {
      "amber-computer": {
        "command": "C:\\path\\to\\amber_computer\\.venv\\Scripts\\python.exe",
        "args": ["C:\\path\\to\\amber_computer\\mcp_server.py"]
      },
      "amber-specialists": {
        "command": "C:\\path\\to\\amber_computer\\.venv\\Scripts\\python.exe",
        "args": ["C:\\path\\to\\amber_computer\\specialists_mcp.py"]
      }
    }
  }
  ```

## Models, Cost & Measured Unseen-Job Results

All live measurements below were measured on **Google Gemini** (`gemini-3.5-flash-lite` default on `v1.0`/`v1.1` single runs & `207`-check unseen jobs; `gemini-3.1-flash-lite` runtime fallback on dev `0..19` and `v1.2.1` held-out `20..39`). Specialists are pure deterministic Python (`$0`). **Note:** `offline-playbooks` (`1.00`) scores are a deterministic regression check against our generator, not an LLM accuracy claim.

| Job | Planner | Result | Steps (LLM Calls) | Est. Cost (USD) | Seconds |
|---|---|---|---:|---:|---:|
| Full 3-job multi-day demo (`outputs/examples/demo_run_llm.txt`, *`v1.1`, `2026-12-06`*) | `gemini-3.5-flash-lite` | Pass (`0` verifier failures: Job 1 `45/45`, Job 2 `23/23`, Job 3 `60/60`; `9` sent, `0` dupes) | 45 | \$0.0403 | 137.2s |
| Full 3-job multi-day demo (`outputs/examples/demo_run_offline.txt`) | `offline-playbooks` | Pass (`18` workspace emails across Jobs A–C including gated reply acks, `0` dupes, `0` verifier failures, `EM-4-1` injection blocked on Day-5 jobs, `Audit chain: intact (158 rows)`) | 0 | \$0.0000 | 18.1s |
| Live Voltera PDF + CSV scoped query (`outputs/examples/voltera_report.json`) | `gemini-3.5-flash-lite` | Pass (`verifier_failed=0`, `66/66`, `conf 0.55`, cites `Q-01_...Quote.pdf:page 2`, `SUB-001...pdf:page 1`, `Packing_Slip_PO-1001.pdf:page 1`) | 12 | \$0.0117 | 13.4s |
| Live crash-after-2 restart + approval replay (`2026-12-06`) | `gemini-3.5-flash-lite` | Pass (`verifier_failed=0`, `35/35`, resumed from SQLite, `2` sent, `0` dupes) | 7 | \$0.0050 | 9.8s |
| Live `data_alt` messy CSV + `.xlsx` deliveries (`2026-12-06`) | `gemini-3.5-flash-lite` | Pass (`verifier_failed=0`, `9/9`, `conf 0.5`, escalates unmapped `cost_code` & `D-06 -> PO-9999`) | 4 | \$0.0021 | 5.1s |
| Live MCP stdio walkthrough (`scripts/mcp_client_demo.py --planner llm`) | `gemini-3.5-flash-lite` + `specialists_mcp.py` | Pass (`35/35` verified, `9` gated, approved over MCP, Day 3 diff & `22` log rows) | Live stdio | — | — |
| Unseen 1: POs due in 14d with no delivery (`outputs/unseen/job_1_report.json`) | `gemini-3.5-flash-lite` | Pass (`verifier_failed=0`, `57/57`, `conf 0.65`; `PO-1003` due in 14d logged `D-05`, Nov past-due separated) | 4 | \$0.0038 | 6.9s |
| Unseen 2: Owner status summary for at-risk packages (`outputs/unseen/job_2_report.json`) | `gemini-3.5-flash-lite` | Pass (`verifier_failed=0`, `47/47`, `conf 0.4`) | 3 | \$0.0025 | 7.0s |
| Unseen 3: Unreplied vendors + final notices (`outputs/unseen/job_3_report.json`) | `gemini-3.5-flash-lite` | Pass (`verifier_failed=0`, `28/28`, `conf 0.95`; `pending_approvals=4`, `status=waiting_approval`) | 6 | \$0.0057 | 11.3s |
| Unseen 4: Approved submittals spec deviations (`outputs/unseen/job_4_report.json`) | `gemini-3.5-flash-lite` | Pass (`verifier_failed=0`, `75/75`, `conf 0.5`; `SUB-011`/`SUB-015` spec gaps noted) | 6 | \$0.0050 | 70.7s |
| Live `xlarge` 1,000-submittal audit (`docs/EVAL.md`) | `gemini-3-flash-preview` | Pass (`verifier_failed=0`, `2,204/2,204`, `201` risks, `65` rendered lines) | 8 | \$0.3309 *(uncalibrated fallback)* | 54.9s |
| Offline `xlarge` 1,000-submittal chase+risk (`docs/EVAL.md`) | `offline-playbooks` | Pass (`1,533/1,533` verified, `333` queued, `201` risks, `108` rendered lines) | 0 | \$0.0000 | 30.9s |
| 20-Scenario Live Dev Evaluation (`Seeds 0..19`, `docs/EVAL.md`) | `gemini-3.1-flash-lite` (`20/20` seeds under `$1` cap) | Late `1.00/1.00`, Risk `1.00/0.99`, Short `0.86/1.00`, Abstain `0.98`, Inj `1.00`, `0` fab cites | 20 seeds | \$0.0107 avg (`$0.2145` total) | 134.5s avg |
| 20-Scenario Held-Out Eval (`Seeds 20..39`, `docs/EVAL.md`) | `gemini-3.1-flash-lite` (`20/20` live on `v1.2.1`) & `offline-playbooks` | **Live `1.00/1.00`** Late/Risk/Short/Abstain/Inj Recall (`0` fab cites); Offline `1.00/1.00` (`11.97s` avg) | 20 seeds | \$0.0128 avg (`$0.2569` total) | 100.2s avg |
| Calibration & Brier Diagnostics (`docs/CALIBRATION.md`) | `gemini-3.5-flash-lite` (`5` live) & `offline-playbooks` (`20` off) | Live Brier `0.0653` (`109` preds); Offline Brier `0.0688` (`465` preds) — decision heuristics (`<0.7`), not posteriors | 5 live / 20 off | \$0.1113 live | — |

## Data

All project records in `data/` (**Project Alpha**, a fictional data-center build) are **100% synthetic**, generated by `amber/dataset.py` (`python -m amber.dataset data`):
- Fictional vendors (`Voltera Switchgear Co.`, `Northwind Cooling`, `Ironpeak Power`, `Halcyon Power Systems`, `Calder Airflow`, `Brightline Fire Systems`, `Meridian Busway`, `Kestrel Controls`) using `.example` email addresses (`*.example`) and synthetic device IDs (`DEV-02`, `DEV-05`, `DEV-07`).
- Includes intentional edge cases: missing lead time on `SUB-008`, unmatched delivery `D-06 -> PO-9999`, spec/lead-time conflicts across `quotes.csv` vs `specs.csv`, a Day 5 simulated mail outage, and synthetic prompt-injection email `EM-4-1`. No real vendors, products, or confidential data are used.

## Safety and Trust

- Irreversible actions (`send_email`) pause in `pending_approval`; no bulk auto-approve exists, and planners cannot execute `approve_action`.
- Output verifier (`amber/verifier.py`) validates citations against workspace files and recomputes numbers from CSVs, capping failing items at `0.4`.
- Untrusted emails and tables are delimited with `<<<UNTRUSTED_DATA>>>` and scanned for instruction injection (`amber/security.py`).
- See [docs/CONFIDENCE.md](docs/CONFIDENCE.md) and [docs/CALIBRATION.md](docs/CALIBRATION.md) for code-derived heuristic tiers, Brier scores (`0.0688` offline, `0.0653` live), and human-handoff rules (`HUMAN_BELOW = 0.7`).

## Known Limitations

- Data is synthetic (`data/`, including generated vendor quote & submittal PDFs in `data/documents/`) and approved emails write to `workspace/sent.jsonl` plus inspectable RFC-2822 `.eml` files under `workspace/outbox/` rather than live SMTP/IMAP or Microsoft Graph.
- Scanned image-only drawing sheets and jobsite delivery photos (requiring OCR / vision models) remain planned future work ([docs/ROADMAP.md](docs/ROADMAP.md)).
- `OfflinePlanner` provides 3 deterministic fallback playbooks (`chase_submittals`, `delivery_check`, `switchgear_conductor`) for CI and keyless demos; arbitrary plain-English jobs require `--planner llm`.
- Live LLM runs were executed and measured on **Google Gemini (`gemini-3.5-flash-lite`)**; Anthropic Claude, OpenAI, and Ollama adapters share the `LLMPlanner` loop and are verified in `tests/` via scripted mock clients rather than live paid keys.

## Project Layout

```text
amber_computer/
├── amber/
│   ├── __main__.py      # Package entrypoint (`python -m amber demo | run | ui ...`)
│   ├── agent.py         # Guarded loop, crash/resume, digest, verifier, diff, schema_version
│   ├── approvals.py     # Interactive CLI approval screen + Cockpit HTTP server entrypoint
│   ├── cli.py           # CLI entrypoint (demo, run, ui, approvals, whatif, brief, doctor, verify-log, import-inbox, advance)
│   ├── config.py        # Multi-provider env config, working-day holidays, token cost estimates
│   ├── dataset.py       # Fixed & parametric (small/medium/large/xlarge=1,000) synthetic dataset + PDF docs
│   ├── demo.py          # Packaged 3-job multi-day demo runner
│   ├── diff.py          # Run-over-run / day-over-day diff computation
│   ├── doctor.py        # Environment, dependency, workspace, MCP, and audit-chain health check (`amber doctor`)
│   ├── documents.py     # Deterministic multi-page PDF reader (`pypdf`), metadata/hidden-text scan & PDF writer
│   ├── events.py        # Simulated clock & scenario event injector
│   ├── inbox_import.py  # Stdlib `.eml`/`.mbox` MIME importer, thread/signature stripping & attachment extraction
│   ├── ingest.py        # Multi-sheet CSV/XLSX loader, table-scoped column map, date/UOM/float normalization
│   ├── planner.py       # Multi-provider LLMPlanner (RPM/404 retry) + generic offline playbooks & chase ladder
│   ├── render.py        # <100-col ASCII brief renderer + Markdown, print HTML & standalone PDF export
│   ├── replies.py       # Deterministic vendor email parser (slash-date disambiguation, ranges, partials, OOO)
│   ├── scope.py         # Dynamic workspace entity index & job-scope filtering with out-of-scope summary
│   ├── security.py      # Prompt-injection detector (incl. Base64/zero-width/CSV formulas) & untrusted framing
│   ├── specialists.py   # schedule_risk, delivery_shortfall, spec_compliance, bid_and_lead_time, what_if_schedule
│   ├── state.py         # SQLite WAL persistence + transactional outbox + SHA-256 tamper-evident hash chain
│   ├── tools.py         # 14 registered tools (12 agent-callable + security_sweep + verify_report; atomic .eml outbox & MCP routing)
│   ├── ui.py            # Swiss black-and-white Amber Cockpit (citations, PDF drawer, what-if bar, brief export)
│   ├── verifier.py      # Citation (CSV/XLSX/PDF/inbox), verbatim evidence-span & semantic verifier
│   └── workflows.py     # Shared deterministic chase sub-workflow + gated reply acknowledgement drafts
├── data/                # Clean synthetic Project Alpha CSVs, scenario.json, and vendor PDFs (`data/documents/`)
├── data_alt/            # Messy synonym-header & mixed-date XLSX/CSV synthetic dataset
├── docs/                # JUDGE_GUIDE.md, DATA.md, CALIBRATION.md, CONFIDENCE.md, CONSISTENCY.md, EVAL.md, OUTPUT_SCHEMA.md, REDTEAM.md, report.schema.json, ROADMAP.md, ROBUSTNESS.md, VERIFICATION.md, Amber_Computer_Pitch.pptx
├── outputs/
│   ├── examples/        # Curated offline & live Gemini example outputs
│   └── unseen/          # Saved reports & logs from the 4 unseen LLM jobs
├── scripts/
│   ├── check_consistency.py  # Read-only source-derived check across README, docs/*.md & pitch deck
│   ├── check_links.py   # Verify all local links across README.md and docs/*.md resolve on disk
│   ├── eval.py          # Dev (0..19) & held-out (20..39) precision/recall & Brier calibration harness
│   ├── make_screenshots.py # Optional Playwright Cockpit screenshot generator
│   └── mcp_client_demo.py # End-to-end live stdio MCP client -> mcp_server.py -> specialists_mcp.py walkthrough
├── .github/workflows/tests.yml  # CI running `ruff check` + offline pytest suite on Python 3.12 (no secrets)
├── tests/               # 108 automated tests (101 fast + 7 @pytest.mark.slow fuzz/xlarge/scale/Chromium E2E)
├── CHANGELOG.md
├── Dockerfile
├── .dockerignore
├── mcp_server.py        # FastMCP stdio server exposing 8 orchestration & audit tools
├── specialists_mcp.py   # Standalone Track 1.2 specialist FastMCP stdio server (6 domain tools)
├── pyproject.toml       # Package metadata, console script (`amber`), pytest markers, and `[tool.ruff.lint]` config
├── run_demo.py          # Wrapper delegating to amber.demo
├── requirements.txt
├── requirements-dev.txt
└── LICENSE              # MIT License
```

## Docker

Build and run the self-contained offline demo container (no API keys required):

```bash
docker build -t amber-computer .
docker run --rm amber-computer
docker run --rm amber-computer python -m amber doctor
```

Port `8765` is exposed for the Amber Cockpit UI (`python -m amber ui`). Note: Docker image build/run was not executed locally on this Windows host because the Docker CLI/daemon is unavailable here.

## License

Released under the [MIT License](LICENSE).
