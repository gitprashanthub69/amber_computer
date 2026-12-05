# Amber Computer — Roadmap (Post-Submission Extensions)

> [!NOTE]
> Everything listed under **Round 2 Plan** below is **planned future work** and is **not** implemented in the current Round 1 codebase. Implemented capabilities live in [`README.md`](../README.md) and [`CHANGELOG.md`](../CHANGELOG.md).

## Round 2 Plan

1. **Separate MCP Specialists via Amber MCP Client**:
   Split domain specialists (`schedule_risk`, `delivery_shortfall`, `spec_compliance`, `bid_and_lead_time`) and Primavera P6 / MS Project / ERP feeds into separate external MCP servers invoked by Amber as an MCP client alongside Amber Computer's own `mcp_server.py`, preserving unified `verification` and `schema_version` guarantees.
2. **Real Submittal PDF & Drawing Cut-Sheet Parsing**:
   Extract specification compliance tables, kAIC/NEMA ratings, and revision deltas directly from multi-page vendor PDF submittals (`PyMuPDF`/`pdfplumber`) and cross-check Rev 0 vs Rev 1 engineering review comments.
3. **Delivery-Note Photo & Packing-Slip Reconciliation**:
   Accept jobsite receiving photos and PDF packing slips, match line items against PO quantities and damage annotations, and stage PO receiving updates for foreman approval before mutating `deliveries.csv`.
4. **Live Mailbox & Chat Approval Connectors via MCP**:
   Replace simulated `inbox.jsonl` / `sent.jsonl` adapters with authenticated Microsoft Graph / Gmail API watchers and signed Slack / Teams approval cards via MCP, backed by the existing SQLite `action_id` approval gate.
5. **Multi-Provider Live Evaluation Matrix**:
   Run `scripts/eval.py --live-sample` benchmarks across Claude Sonnet, OpenAI `gpt-4o-mini`, Gemini Flash-Lite, and local Ollama (`qwen2.5:7b`) on held-out contractor spreadsheets.
