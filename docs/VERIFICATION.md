# Verification Summary & Known Limits

## Latest Clean-Clone Verification

Verified from a fresh clone in an isolated virtual environment (`2026-12-06`):

- **Environment setup:** `pip install -r requirements.txt` and `pip install -e .`
- **Automated test suite (`python -m pytest -q tests`):** **`55 passed`** (`0` failed, `0` skipped, `0` warnings; packaged `mcp_server` verified importable from clean `pytest -q tests` and `python -m pytest -q tests`)
- **Offline multi-day demo (`python run_demo.py --planner offline`):** exit `0` (`10.06s`), `Emails actually sent: 12; duplicates: 0` (`15` workspace emails across Jobs A–C, `0` duplicates)
- **Package demo entrypoint (`python -m amber demo`):** exit `0` (`10.05s`), `Emails actually sent: 12; duplicates: 0`
- **MCP server tools (`mcp_server.mcp.list_tools()`):** **`8` tools** verified (`run_job`, `list_jobs`, `job_plan`, `pending_approvals`, `approve_action`, `job_status`, `action_log`, `advance_simulated_days`)
- **Git history secret & env scan (`git log -p --all`, `git ls-files .env`):** **`0` leaked secrets** across commit history; `.env` untracked and `.env.example` free of real keys

---

## Live vs. Mocked Coverage

### Verified Live on Google Gemini
- **20-Scenario Dev Evaluation (`Seeds 0..19`, `gemini-3.1-flash-lite`):** Late `1.00 / 1.00`, Schedule Risk `1.00 / 0.99`, PO Shortage `0.86 / 1.00`, Abstain `0.98`, Injection Recall `1.00`, `0` fabricated citations (`$0.2145` total; details in [EVAL.md](EVAL.md)).
- **20-Scenario Held-Out Evaluation (`Seeds 20..39`, `gemini-3.5-flash-lite`):** **`1.00 / 1.00`** across Late, Schedule Risk, PO Shortage, Abstain Rate, and Injection Recall, **`0` fabricated citations**, with zero post-evaluation tuning (`$0.3524` total; details in [EVAL.md](EVAL.md)).
- **`xlarge` 1,000-Submittal Benchmark (`gemini-3-flash-preview`):** `54.89s` across `8` API calls (`2,204 / 2,204` verifier checks passed, `201` risks, `65` rendered lines).
- **Scoped Consistency & Unseen Queries:** `3/3` identical core results on Voltera Switchgear queries (`gemini-3.1-flash-lite`, `$0.0144` total; [CONSISTENCY.md](CONSISTENCY.md)), and `4/4` unseen general jobs (`gemini-3.5-flash-lite`, `$0.0169` total; [outputs/unseen/summary.json](../outputs/unseen/summary.json)) passed `207/207` verifier checks (`0` failed, Job 3 queued `4` `send_email` actions into `pending_approvals`).
- **Gemini Free-Tier Quota Limit:** In the 5-run live multi-day 3-job demo consistency check ([CONSISTENCY.md](CONSISTENCY.md)), Run 1 completed cleanly (`$0.0309`, `41` calls, `8` sent, `0` duplicates, `0` verifier failures), while Runs 2–5 were blocked by the earlier key's Free Tier `500` requests-per-day limit (`429 RESOURCE_EXHAUSTED`). After switching to a new API key, held-out `Seeds 20..39` completed `20/20` live.

### Verified via Mocked Adapters & Automated Tests Only
- **Other LLM Providers:** Anthropic Claude, OpenAI, and local Ollama adapters in `amber/planner.py` share the `LLMPlanner` loop and are tested with scripted mock responses in `tests/test_agent.py`, not against live paid Anthropic/OpenAI keys or a local Ollama server.
- **Approval Web UI (`approvals-ui`):** Verified via automated local HTTP `GET` / `POST` round-trips and busy-port CLI exit tests in `tests/test_agent.py`.

---

## Known Limits

- **Synthetic Datasets:** Records in `data/`, `data_alt/`, and `tests/foreign_data/` are synthetic project fixtures using fictional `.example` vendor addresses.
- **Simulated Outbox:** `send_email` records approved messages to `workspace/sent.jsonl` rather than live SMTP/IMAP or Microsoft Graph mailboxes.
- **Offline Fallback:** `OfflinePlanner` covers 3 deterministic playbooks for keyless demos and CI; open-ended natural-language jobs require `--planner llm`.
- **Planned Integrations:** Live mail/Procore connectors and Track 3 drawing/PDF extractors remain documented as future work in [ROADMAP.md](ROADMAP.md).
