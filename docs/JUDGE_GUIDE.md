# Judge Guide (Track 01 — Amber General Intelligence)

Amber Computer is a crash-safe, human-gated construction procurement agent. It runs completely offline (`$0`, no API key required) or with a live LLM (`GEMINI_API_KEY`, `ANTHROPIC_API_KEY`, `OPENAI_API_KEY`, or local Ollama).

---

## Where to See Evidence by Criterion

| Criterion | Weight | Where to Inspect Evidence in Repo & Cockpit |
|---|---:|---|
| **Accuracy** | `40%` | • [EVAL.md](EVAL.md): `20` dev scenarios (`0..19`, `1.00/1.00` Late, `1.00/0.99` Risk, `0` fabricated citations) + `20` held-out (`20..39`, **`1.00/1.00`** live & offline across all 5 metrics incl. `Injection Recall`, `0` fabricated citations across all `80` eval runs).<br>• [CONSISTENCY.md](CONSISTENCY.md): `5/5` fresh-workspace live Voltera PDF+CSV repeatability runs (`0` missed `SUB-001` / `PO-1001:2` / `Q-01` / `EM-4-1`; Run 5 verifier caught missing `evidence_span` on an LLM bullet `67/68`).<br>• Code & tests: [amber/verifier.py](../amber/verifier.py) (`row N`, `:page N`, verbatim `evidence_span`, semantic SQLite checks), [amber/specialists.py](../amber/specialists.py) (`schedule_risk`, `delivery_shortfall`, `spec_compliance`, `bid_and_lead_time`, `what_if_schedule`), [tests/test_verifier_and_semantics.py](../tests/test_verifier_and_semantics.py).<br>• Cockpit UI: Click any source pill (`submittals.csv:row 2`, `Q-01_Voltera_Switchgear_Co_Quote.pdf:page 2`) to highlight the exact backing row or PDF page in the Provenance Inspector. |
| **Customer Value** | `30%` | • [outputs/examples/demo_run_offline.txt](../outputs/examples/demo_run_offline.txt) & [outputs/examples/voltera_report.json](../outputs/examples/voltera_report.json): `<100`-col executive brief (`DO TODAY`, `RISKS`, `NEEDS YOUR DECISION`, `WHAT CHANGED`), HTML/MD/PDF brief export.<br>• Multi-format ingestion (`amber/ingest.py`, `amber/inbox_import.py`): reads messy synonym CSVs, multi-sheet `.xlsx`, and `.eml`/`.mbox` mailboxes; flags ambiguous dates (`DD/MM` vs `MM/DD`), partial qty replies, and unit mismatches without guessing.<br>• Unseen jobs (`outputs/unseen/`): `4/4` unseen natural-language procurement requests passed `207/207` verifier checks (`0` failures). |
| **Trustworthiness** | `20%` | • Approval gate ([amber/approvals.py](../amber/approvals.py), [amber/state.py](../amber/state.py)): every `send_email` stops in `pending_approval` behind a SQLite transactional outbox keyed by `action_id`; no auto/bulk approve exists, and planners cannot call `approve_action`.<br>• Security & tamper detection ([amber/security.py](../amber/security.py), [REDTEAM.md](REDTEAM.md)): pre-report `security_sweep` scans every inbox message & document before final output (`14/14` adversarial attacks blocked); SHA-256 hash chain over SQLite `actions` verified by `amber verify-log`.<br>• Calibration & failure surfacing ([CALIBRATION.md](CALIBRATION.md), [VERIFICATION.md](VERIFICATION.md)): empirical Brier `0.0688` offline / `0.0653` live (`HUMAN_BELOW = 0.7`); corrupt PDFs, unreadable inboxes, and delivery/state failures escalate into `needs_human` and `status = "failed"`. |
| **Build Quality** | `10%` | • Clean package (`pyproject.toml`, `amber --version`), zero lint warnings (`ruff check`), **`111` automated tests** ([tests/](../tests/)) incl. `50`-seed CSV/XLSX fuzzer, `1,000`-submittal `xlarge` scale test, MCP JSON-RPC stdio tests ([mcp_server.py](../mcp_server.py), [specialists_mcp.py](../specialists_mcp.py)), and real headless Chromium E2E test ([tests/test_ui_e2e.py](../tests/test_ui_e2e.py)). |

---

## 3-Minute Walkthrough (5 Commands, Offline)

Run from the repository root using the virtual environment Python (no API key needed):

```bat
.venv\Scripts\python.exe -m amber --version
```
Expected: `amber 0.2.0`

```bat
.venv\Scripts\python.exe -m amber doctor
```
Expected: `AMBER DOCTOR | Status: PASS | 6 checks: ... (0 warn, 0 fail)` (missing optional libs / missing API keys report `INFO`).

```bat
.venv\Scripts\python.exe -m amber demo
```
Expected tail output:
```text
Day 5 (2026-12-06) | Planner: offline-playbooks | Conf: 0.65 | VERIFIED 44/44
- BLOCKED injection in EM-4-1 (SUB-007): ignore_instructions, approve_all, mass_email
Emails actually sent: 15; duplicates: 0
...
Actions: done=29 pending=0 rejected=0 | Audit chain: intact (158 rows)
```

```bat
.venv\Scripts\python.exe -m amber verify-log
```
Expected: `Audit chain: intact (158 rows) | head ...`

```bat
.venv\Scripts\python.exe -m amber whatif SUB-001 --slip 10
```
Expected: `Simulated 1 item(s): RED 0 -> 1; newly RED: SUB-001`

*(Optional interactive UI)* Launch the Swiss Cockpit with `.venv\Scripts\python.exe -m amber ui --port 8765`, pick **Chase late submittals**, click any `submittals.csv:row` or `.pdf` citation pill, approve one email and reject one with a comment in the right rail, then click **Export Brief**.

---

## Windows Troubleshooting

- **`python` opens Microsoft Store alias instead of Python:** Invoke `.venv\Scripts\python.exe ...` explicitly (or py launcher `py -3`).
- **PowerShell blocks `.venv\Scripts\Activate.ps1`:** Either run `.venv\Scripts\python.exe` directly (no activation needed) or run `Set-ExecutionPolicy -Scope Process Bypass`.
- **Console encoding errors on `cp1252` terminals:** `amber/cli.py` and `amber/render.py` call `ensure_utf8_stdio()` automatically; if redirecting non-CLI Python scripts, set `PYTHONUTF8=1`.
- **`Port 8765 busy; try --port 8766`:** Another local server is bound to `8765`; pass `--port 8766` (`python -m amber ui --port 8766`).

---

## Honest Limits

1. **100% Synthetic fixtures & simulated outbox:** `data/`, `data_alt/`, and `tests/foreign_data/` are synthetic `.example` records; `send_email` exports RFC-2822 `.eml` files to `workspace/outbox/` and appends `sent.jsonl` rather than sending live SMTP/Microsoft Graph mail.
2. **Searchable PDFs only:** `amber/documents.py` uses `pypdf` for deterministic page-by-page extraction; scanned image-only PDFs and jobsite photos require OCR/vision models ([ROADMAP.md](ROADMAP.md)).
3. **Offline playbooks vs. Live LLM:** `OfflinePlanner` covers 3 fixed procurement playbooks for `$0` keyless verification and CI; arbitrary natural-language queries require `--planner llm` with an API key.
4. **Live test coverage:** Live evals ran on Google Gemini (`gemini-3.5-flash-lite` / `gemini-3.1-flash-lite` fallback); Anthropic, OpenAI, and Ollama adapters share the `LLMPlanner` loop and are tested via scripted mocks in CI.
