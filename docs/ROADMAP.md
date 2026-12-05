# Amber Computer — Roadmap (Post-Submission Extensions)

> [!NOTE]
> Everything listed below is **planned future work** and is **not** part of the current Round 1 / Round 2 codebase. Implemented capabilities live in [`README.md`](../README.md) and [`CHANGELOG.md`](../CHANGELOG.md).

1. **Amber Multi-MCP Orchestration**:
   Have Amber directly invoke external vendor/estimation/CPM scheduling MCP servers (e.g., Primavera P6 / MS Project / ERP procurement feeds) as specialist peers alongside Amber Computer's `mcp_server.py`, preserving unified `verification` and `schema_version` guarantees.
2. **Real Submittal PDF & Drawing Cut-Sheet Parsing**:
   Extract specification compliance tables, kAIC/NEMA ratings, and revision deltas directly from multi-page vendor PDF submittals (`PyMuPDF`/`pdfplumber`) and cross-check Rev 0 vs Rev 1 engineering review comments.
3. **Delivery-Note Photo & Packing-Slip Reconciliation**:
   Accept jobsite receiving photos and PDF packing slips, extract line quantities and damage annotations, and stage PO receiving updates for foreman approval before mutating `deliveries.csv`.
4. **Authenticated Live Mailbox & Chat Approval Connectors**:
   Replace simulated `inbox.jsonl` / `sent.jsonl` outbox adapters with Microsoft Graph / Gmail API watchers and signed Slack / Teams approval cards backed by the existing SQLite `action_id` approval gate.
5. **Multi-Provider Live Evaluation Matrix**:
   Run `scripts/eval.py --live-sample` benchmarks across Claude Sonnet, OpenAI `gpt-4o-mini`, Gemini Flash-Lite, and local Ollama (`qwen2.5:7b`) on held-out contractor spreadsheets.
