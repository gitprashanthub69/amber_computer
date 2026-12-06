# Output Schema Contract (`schema_version: "1.1"`)

Every completed or paused job report returned by `Agent.run`, `python -m amber run --json`, `outputs/report_job*.json`, and MCP tools (`run_job` directly, `job_status["report"]`) conforms to [`docs/report.schema.json`](report.schema.json).

## Stability & Versioning Policy

- **`schema_version` (`"1.1"`)** is emitted on every report built by `Agent._build_final_report` (bumped from `"1.0"` in v1.2 for verbatim `evidence_span` / `evidence_spans` grounding on PDF/email extractions).
- Backwards-compatible additive keys keep major version `"1.x"`; breaking field renames or removals increment the major version.

## Top-Level Fields

| Field | Type | Description |
| --- | --- | --- |
| `schema_version` | `"1.1"` | Contract version string |
| `job_id`, `goal` | `int`, `str` | Persistent SQLite job identifier and plain-English objective |
| `as_of_day`, `as_of_date` | `int`, `YYYY-MM-DD` | Simulated clock day and ISO date at report generation |
| `planner` | `str` | `"offline-playbooks"` or provider/model identifier (`"gemini"`, etc.) |
| `summary` | `str` | One-line verdict summarizing counts and critical findings |
| `confidence` | `float` (`0.0..1.0`) | Conservative minimum of item confidences (`0.4` cap if verifier fails) |
| `sources` | `list[str]` | Deduplicated row/email citations (e.g. `submittals.csv:row 5`, `inbox.jsonl:EM-1-0`) |
| `plan` | `list[dict]` | Ordered multi-day checklist (`step_key`, `title`, `status`, `notes`, `updated_day`) |
| `findings` | `list[dict]` | General / bid / compliance evaluations (`confidence`, `sources`, optional verbatim `evidence_span` / `evidence_spans`, domain fields) |
| `schedule_risks` | `list[dict]` | Late/at-risk submittals (`level`, calendar `slack_days`, `working_slack_days`, P50/P80 history) |
| `shortages` | `list[dict]` | PO delivery discrepancies (`po_id`, `line`, `ordered`, `received`, `short_by`, etc.) |
| `conflicts` | `list[dict]` | Cross-specialist disagreements (e.g. lowest bid vs spec fail or lead-time mismatch) |
| `security_alerts` | `list[dict]` | Prompt-injection alerts stripped before planner context exposure |
| `needs_human` | `list[str]` | Plain-English escalations, low-confidence flags, missing history, and rejected emails |
| `pending_approvals` | `list[dict]` | Queued irreversible actions waiting on `approve_action` (`action_id`, `tool`, `args`, `reason`) |
| `action_counts` | `dict[str, int]` | Counts by action status (`done`, `pending_approval`, `rejected`, `failed`) |
| `verification` | `dict` | Deterministic `amber/verifier.py` audit (`checked`, `passed`, `failed`, `verifier_version`) |
| `changes_since_last_run` | `dict \| null` | Delta since previous run of the same job (`null` on first run; otherwise `risks_added`, `slack_changes`, `newly_pending`, `summary_lines`) |
| `llm_usage` | `dict` (optional) | Token, call count, latency, and cost telemetry when an LLM planner runs |

## How Amber Consumes This Output

1. Call MCP tool `run_job(goal=..., planner=..., data_dir=...)`.
2. Inspect `report["verification"]["failed"]` (must be `[]`) and `report["confidence"]`.
3. Present `report["pending_approvals"]` to the human operator and forward their decision exclusively via `approve_action(action_id, approve, comment)`.
4. Surface `job_status(job_id)["brief_text"]` in chat or UI, using `report["changes_since_last_run"]["summary_lines"]` on subsequent days.
