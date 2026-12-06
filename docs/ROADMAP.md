# Amber Computer — Roadmap (Post-Submission Extensions)

> [!NOTE]
> Everything listed under **Round 2 Plan** below is **planned future work** beyond the implemented Round 1 codebase (which already ships deterministic searchable-PDF extraction via `amber/documents.py`, RFC-2822 `.eml` outbox export, the Swiss Amber Cockpit UI `amber/ui.py`, and optional specialist MCP stdio routing via `specialists_mcp.py`). See [`README.md`](../README.md) and [`CHANGELOG.md`](../CHANGELOG.md) for verified current capabilities.

## Round 2 Plan

1. **Scanned Drawing OCR & Vision Submittal Extraction (Track 3):**
   Add multimodal VLM / OCR pipelines for rasterized electrical one-line diagrams, scanned equipment schedules, and Rev 0 vs Rev 1 cloud-markup deltas with bounding-box page coordinates.
2. **Jobsite Receiving-Photo & Delivery Reconciliation:**
   Match camera photos of damaged switchgear/crates and handwritten packing slips against open `(po_id, line)` rows and stage receiving mutations behind foreman approval.
3. **Live Enterprise ERP, Mailbox & Procore Connectors via MCP:**
   Replace simulated `inbox.jsonl` / `sent.jsonl` / `.eml` adapters and CSV exports with authenticated Microsoft Graph / Gmail API watchers, Primavera P6 / MS Project schedules, Procore submittal webhooks, and signed Slack / Teams approval cards backed by the existing SQLite `action_id` gate.
4. **Multi-Provider Live Evaluation Matrix:**
   Run `scripts/eval.py --live-sample` benchmarks across Claude Sonnet, OpenAI `gpt-4o-mini`, Gemini Flash-Lite, and local Ollama (`qwen2.5:7b`) on held-out contractor registers.
