"""Self-contained Swiss black-and-white Amber Cockpit web server & interactive provenance inspector.
Zero external frontend dependencies; single-action human approval only (no bulk/auto-approve)."""
import csv
import html
import json
import os
import re
import urllib.parse
from http.server import BaseHTTPRequestHandler
from . import config, dataset, diff, documents, events, ingest, render, security, state, verifier
from .agent import Agent, SimulatedCrash, export_log, make_planner


def _sent_summary(work_dir: str) -> tuple[int, int, list[str]]:
    sent_path = os.path.join(work_dir, "sent.jsonl")
    sent = []
    if os.path.exists(sent_path):
        with open(sent_path, encoding="utf-8", errors="replace") as f:
            sent = [json.loads(ln) for ln in f if ln.strip()]
    dupes = len(sent) - len({(r.get("to", ""), r.get("subject", "")) for r in sent})
    outbox_dir = os.path.join(work_dir, "outbox")
    emls = sorted(f for f in os.listdir(outbox_dir) if f.lower().endswith(".eml")) if os.path.isdir(outbox_dir) else []
    return len(sent), dupes, emls


def _safe_work_file(rel_or_name: str, work_dir: str) -> str | None:
    if not rel_or_name or not isinstance(rel_or_name, str):
        return None
    raw = rel_or_name.strip().replace("\\", "/")
    if not raw or os.path.isabs(raw) or ".." in raw.split("/"):
        return None
    abs_wd = os.path.abspath(work_dir)
    cand = os.path.abspath(os.path.join(abs_wd, raw))
    if cand.startswith(abs_wd + os.sep) and os.path.isfile(cand):
        return cand
    return None


def resolve_source_citation(cite: str, work_dir: str | None = None, snippet: str = "") -> dict:
    """Resolve a citation string (`file.csv:row N`, `file.pdf:page N`, `inbox.jsonl:ID`) into structured provenance."""
    wd = work_dir or config.work()
    c = (cite or "").strip()
    snip = str(snippet or "").strip()
    norm_snip = re.sub(r"\s+", " ", snip).strip() if snip else ""
    if not c:
        return {"ok": False, "error": "empty citation"}

    # 1. PDF citation (<file>.pdf:page N)
    m_pdf = verifier.PDF_RE.match(c)
    if m_pdf:
        fname = m_pdf.group(1)
        nums = [int(x) for x in re.findall(r"\d+", m_pdf.group(2))]
        pnum = nums[0] if nums else 1
        ok_p, txt_or_err, total_pages = documents.get_pdf_page_text(fname, pnum, wd)
        if not ok_p:
            return {"ok": False, "citation": c, "kind": "pdf", "error": txt_or_err}
        norm_txt = re.sub(r"\s+", " ", txt_or_err).strip()
        return {
            "ok": True,
            "citation": c,
            "kind": "pdf",
            "filename": os.path.basename(documents.resolve_document_path(fname, wd) or fname),
            "page": pnum,
            "total_pages": total_pages,
            "text": txt_or_err,
            "extracted": documents.extract_technical_signals(txt_or_err, source=c),
            "injection_warnings": security.detect_prompt_injection(txt_or_err),
            "highlight_snippet": snip,
            "highlight_matched": bool(norm_snip and norm_snip in norm_txt) if snip else None,
        }

    # 2. Inbox email citation (inbox.jsonl:<id>)
    m_in = verifier.INBOX_RE.match(c)
    if m_in or c == "inbox.jsonl":
        eid = m_in.group(1) if m_in else ""
        path = _safe_work_file("inbox.jsonl", wd)
        if not path:
            return {"ok": False, "citation": c, "kind": "inbox", "error": "inbox.jsonl missing"}
        emails = []
        with open(path, encoding="utf-8", errors="replace") as f:
            for ln in f:
                if ln.strip():
                    em = json.loads(ln)
                    if not eid or str(em.get("id")) == eid:
                        emails.append(em)
        if not emails:
            return {"ok": False, "citation": c, "kind": "inbox", "error": f"email {eid} not found"}
        em = emails[0]
        hits = security.detect_prompt_injection(f"{em.get('subject', '')}\n{em.get('body', '')}")
        em_blob = re.sub(r"\s+", " ", f"{em.get('from', '')}\n{em.get('subject', '')}\n{em.get('body', '')}").strip()
        return {
            "ok": True,
            "citation": c,
            "kind": "inbox",
            "email": em,
            "injection_warnings": hits,
            "highlight_snippet": snip,
            "highlight_matched": bool(norm_snip and norm_snip in em_blob) if snip else None,
        }

    # 3. CSV / XLSX row citation (<file>:row N or <file>:rows A-B)
    m_row = verifier.ROW_RE.match(c) or verifier.ROWS_RE.match(c)
    if m_row:
        fname = m_row.group(1)
        nums = [int(x) for x in re.findall(r"\d+", c.split(":", 1)[1])]
        if "-" in c.split(":", 1)[1] and len(nums) == 2 and nums[1] >= nums[0]:
            targets = list(range(nums[0], nums[1] + 1))
        else:
            targets = nums
        fpath = _safe_work_file(fname, wd)
        if not fpath:
            return {"ok": False, "citation": c, "kind": "table", "error": f"table file not found: {fname}"}
        if fname.lower().endswith(".csv"):
            with open(fpath, encoding="utf-8", errors="replace", newline="") as f:
                raw_rows = list(csv.reader(f))
            headers = raw_rows[0] if raw_rows else []
            body = raw_rows[1:] if len(raw_rows) > 1 else []
        else:
            # Read normalized table / XLSX sheet rows via ingest
            matched_rows = []
            headers = []
            body = []
            for stem in ("purchase_orders", "deliveries", "submittals", "schedule", "specs", "quotes", "history"):
                if ingest.has_table(stem, wd) and ingest.table_filename(stem, wd).lower() == fname.lower():
                    tbl = ingest.load_table(stem, wd)
                    if tbl:
                        headers = [k for k in tbl[0].keys() if k != "_row"]
                        # Reconstruct positional rows padded to actual sheet `_row`
                        max_r = max(r["_row"] for r in tbl)
                        by_r = {r["_row"]: [str(r.get(k, "")) for k in headers] for r in tbl}
                        body = [by_r.get(rn, [""] * len(headers)) for rn in range(2, max_r + 1)]
                    break
                matched_rows = matched_rows  # lint-clean
        if not body:
            return {"ok": False, "citation": c, "kind": "table", "error": f"could not inspect rows for {fname}"}
        min_t, max_t = min(targets), max(targets)
        win_start = max(2, min_t - 2)
        win_end = min(len(body) + 1, max_t + 2)
        rows_out = [
            {"row": rnum, "highlighted": rnum in targets, "cells": body[rnum - 2]}
            for rnum in range(win_start, win_end + 1)
            if 0 <= rnum - 2 < len(body)
        ]
        return {
            "ok": True,
            "citation": c,
            "kind": "table",
            "filename": fname,
            "target_rows": targets,
            "headers": headers,
            "rows": rows_out,
        }

    return {"ok": False, "citation": c, "error": f"unsupported citation format: {c}"}


def build_ui_state(approver: str) -> dict:
    from . import approvals
    state.init()
    wd = config.work()
    cur_day = state.day()
    sent_cnt, dupes, emls = _sent_summary(wd)
    jobs = []
    for j in state.list_jobs():
        rep = j.get("report") or {}
        ver = rep.get("verification") or {}
        jobs.append({
            "id": j["id"],
            "goal": j["goal"],
            "status": j["status"],
            "planner": j["planner"],
            "created_day": j["created_day"],
            "confidence": rep.get("confidence"),
            "verifier_checked": ver.get("checked", 0),
            "verifier_passed": ver.get("passed", 0),
            "verifier_failed": len(ver.get("failed") or []),
            "pending_count": len(state.pending(j["id"])),
        })
    pending = [approvals.approval_context(p) for p in state.pending()]
    chain = state.verify_action_chain(work_dir=wd)
    return {
        "approver": approver,
        "day": cur_day,
        "date": config.date_of(cur_day).isoformat(),
        "provider": config.resolve_provider(),
        "emails_sent": sent_cnt,
        "duplicates": dupes,
        "outbox": emls,
        "audit_chain": chain,
        "documents": documents.discover_documents(wd),
        "ingestion_warnings": ingest.get_human_warnings(wd),
        "jobs": list(reversed(jobs)),
        "pending_approvals": pending,
    }


def build_job_detail(job_id: int) -> dict | None:
    state.init()
    j = state.get_job(job_id)
    if not j:
        return None
    wd = config.work()
    rep = j.get("report") or {}
    brief_data = render.build_brief_data(rep, work_dir=wd) if rep else None
    brief_text = render.render_brief(rep, work_dir=wd) if rep else ""
    return {
        "job": {
            "id": j["id"],
            "goal": j["goal"],
            "status": j["status"],
            "planner": j["planner"],
            "created_day": j["created_day"],
        },
        "plan_steps": state.get_plan(job_id),
        "brief_data": brief_data,
        "brief_text": brief_text,
        "report": rep,
        "what_changed_text": diff.format_what_changed(rep.get("changes_since_last_run")) if rep else "",
        "actions": export_log(job_id),
    }


_HTML_TEMPLATE = """<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>Amber Computer — Operational Cockpit &amp; Human Approval Gate</title>
<style>
  :root {
    --bg: #ffffff;
    --surface: #f7f7f7;
    --ink: #0a0a0a;
    --muted: #666666;
    --line: #d8d8d8;
    --line-strong: #111111;
    --red: #b91c1c;
    --red-bg: #fef2f2;
    --amber: #b45309;
    --amber-bg: #fffbeb;
    --green: #047857;
    --green-bg: #ecfdf5;
    --mono: Consolas, ui-monospace, SFMono-Regular, Menlo, monospace;
    --sans: Inter, system-ui, -apple-system, "Segoe UI", sans-serif;
  }
  * { box-sizing: border-box; }
  body {
    margin: 0;
    background: var(--bg);
    color: var(--ink);
    font-family: var(--sans);
    font-size: 13px;
    line-height: 1.45;
  }
  .topbar {
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    justify-content: space-between;
    gap: 12px;
    padding: 12px 20px;
    border-bottom: 2px solid var(--line-strong);
    background: #ffffff;
  }
  .brand { display: flex; align-items: baseline; gap: 12px; }
  .brand h1 { margin: 0; font-size: 18px; font-weight: 700; letter-spacing: -0.02em; }
  .brand span { font-size: 11px; color: var(--muted); text-transform: uppercase; letter-spacing: 0.08em; }
  .hud { display: flex; flex-wrap: wrap; align-items: center; gap: 8px; font-family: var(--mono); font-size: 12px; }
  .pill {
    display: inline-block;
    padding: 3px 8px;
    border: 1px solid var(--line-strong);
    background: var(--surface);
    font-family: var(--mono);
    font-size: 11px;
    font-weight: 600;
  }
  .pill-green { color: var(--green); border-color: #6ee7b7; background: var(--green-bg); }
  .pill-amber { color: var(--amber); border-color: #fcd34d; background: var(--amber-bg); }
  .pill-red { color: var(--red); border-color: #fca5a5; background: var(--red-bg); }
  .pill-dark { background: #0a0a0a; color: #ffffff; border-color: #0a0a0a; }
  button {
    font-family: var(--sans);
    font-size: 12px;
    font-weight: 600;
    padding: 6px 11px;
    border: 1px solid var(--line-strong);
    background: #ffffff;
    color: var(--ink);
    cursor: pointer;
  }
  button:hover { background: var(--surface); }
  button.primary { background: #0a0a0a; color: #ffffff; }
  button.primary:hover { background: #262626; }
  button.approve { background: var(--green); border-color: var(--green); color: #ffffff; }
  button.reject { background: var(--red); border-color: var(--red); color: #ffffff; }
  button:disabled { opacity: 0.45; cursor: not-allowed; }
  input, select {
    font-family: var(--sans);
    font-size: 12px;
    padding: 6px 8px;
    border: 1px solid var(--line-strong);
    background: #ffffff;
    color: var(--ink);
  }
  .cmdbar {
    padding: 12px 20px;
    border-bottom: 1px solid var(--line);
    background: var(--surface);
    display: flex;
    flex-direction: column;
    gap: 8px;
  }
  .cmdrow { display: flex; flex-wrap: wrap; gap: 8px; align-items: center; }
  .cmdrow input[type=text] { flex: 1 1 380px; }
  .presets { display: flex; flex-wrap: wrap; gap: 6px; align-items: center; }
  .preset-btn { font-size: 11px; padding: 3px 8px; border-color: var(--line); color: var(--muted); }
  .preset-btn:hover { color: var(--ink); border-color: var(--line-strong); }
  .layout {
    display: grid;
    grid-template-columns: 245px minmax(420px, 1fr) 390px;
    height: calc(100vh - 116px);
  }
  @media (max-width: 920px) {
    .layout { grid-template-columns: 1fr; height: auto; }
    .col { max-height: none; }
  }
  .col { padding: 14px 16px; border-right: 1px solid var(--line); overflow-y: auto; }
  .col:last-child { border-right: 0; }
  .sec-title {
    margin: 0 0 8px 0;
    font-size: 11px;
    font-weight: 700;
    text-transform: uppercase;
    letter-spacing: 0.08em;
    color: var(--muted);
    border-bottom: 1px solid var(--line);
    padding-bottom: 4px;
  }
  .job-item, .doc-item {
    border: 1px solid var(--line);
    padding: 8px 10px;
    margin-bottom: 8px;
    cursor: pointer;
    background: #ffffff;
  }
  .job-item.active { border: 1.5px solid var(--line-strong); background: var(--surface); }
  .job-item:hover, .doc-item:hover { border-color: var(--line-strong); }
  .meta-line { font-family: var(--mono); font-size: 11px; color: var(--muted); }
  .tabs { display: flex; gap: 0; border-bottom: 1px solid var(--line-strong); margin-bottom: 12px; }
  .tab {
    padding: 7px 14px;
    border: 1px solid transparent;
    border-bottom: 0;
    background: transparent;
    color: var(--muted);
    font-weight: 600;
  }
  .tab.active {
    background: var(--surface);
    color: var(--ink);
    border-color: var(--line-strong);
    margin-bottom: -1px;
    border-bottom: 1px solid var(--surface);
  }
  .verdict {
    border-left: 4px solid #0a0a0a;
    background: var(--surface);
    padding: 10px 14px;
    font-size: 14px;
    font-weight: 600;
    margin-bottom: 14px;
  }
  .banner {
    padding: 9px 12px;
    margin-bottom: 12px;
    border: 1px solid var(--line-strong);
    background: var(--surface);
    display: flex;
    justify-content: space-between;
    align-items: center;
    gap: 10px;
  }
  .banner-red { border-color: var(--red); background: var(--red-bg); color: var(--red); }
  table { width: 100%; border-collapse: collapse; margin-bottom: 14px; font-size: 12px; }
  th, td { border: 1px solid var(--line); padding: 6px 8px; text-align: left; vertical-align: top; }
  th { background: #0a0a0a; color: #ffffff; font-size: 11px; text-transform: uppercase; letter-spacing: 0.04em; }
  tr.hl td { background: #fef9c3; font-weight: 600; }
  .cite-btn {
    display: inline-block;
    font-family: var(--mono);
    font-size: 11px;
    padding: 1px 6px;
    margin: 2px 3px 0 0;
    border: 1px solid #999999;
    background: #ffffff;
    color: #0a0a0a;
    cursor: pointer;
  }
  .cite-btn:hover { background: #0a0a0a; color: #ffffff; border-color: #0a0a0a; }
  .card {
    border: 1px solid var(--line-strong);
    background: #ffffff;
    padding: 12px;
    margin-bottom: 12px;
  }
  .card h3 { margin: 0 0 6px 0; font-size: 13px; }
  pre {
    background: var(--surface);
    border: 1px solid var(--line);
    padding: 8px 10px;
    font-family: var(--mono);
    font-size: 11px;
    white-space: pre-wrap;
    overflow-x: auto;
    margin: 6px 0;
  }
  .conflict-box {
    border: 1px solid var(--amber);
    background: var(--amber-bg);
    padding: 9px 11px;
    margin-bottom: 8px;
  }
  .row-actions { display: flex; gap: 6px; margin-top: 8px; align-items: center; }
  .row-actions input { flex: 1; }
  .empty { color: var(--muted); font-style: italic; padding: 8px 0; }
</style>
</head>
<body>
<header class="topbar">
  <div class="brand">
    <h1>Amber Computer</h1>
    <span>Track 01 Operational Cockpit &middot; Reviewer: __APPROVER_HTML__</span>
  </div>
  <div class="hud">
    <span class="pill pill-dark" id="hud-day">Day 0 (2026-12-01)</span>
    <span class="pill" id="hud-sent">Emails sent: 0 | duplicates: 0</span>
    <span class="pill pill-green" id="hud-chain">Audit chain: intact</span>
    <span class="pill" id="hud-prov">Planner: auto</span>
    <button onclick="advanceDays(1)">+1d</button>
    <button onclick="advanceDays(3)">+3d</button>
    <button onclick="advanceDays(2)">+2d</button>
    <button onclick="resetWorkspace('')">Reset Project Alpha</button>
    <button onclick="resetWorkspace('data_alt')">Load data_alt</button>
  </div>
</header>

<section class="cmdbar">
  <div class="cmdrow">
    <input type="text" id="goal-input" placeholder="Enter any plain-English construction procurement job...">
    <select id="planner-sel">
      <option value="auto">Planner: auto</option>
      <option value="offline">offline-playbooks</option>
      <option value="llm">llm (live)</option>
    </select>
    <input type="number" id="crash-input" min="0" max="50" placeholder="Kill after N (0=none)" style="width:140px">
    <button class="primary" id="run-btn" onclick="runGoal()">Run Job</button>
    <button id="resume-btn" onclick="resumeSelectedJob()" style="display:none">Resume Job</button>
  </div>
  <div class="presets">
    <span class="meta-line">Quick jobs:</span>
    <button class="preset-btn" onclick="fillGoal('Chase every submittal more than a week late, update the log as vendors reply, and tell me which ones put the schedule at risk')">Chase late submittals</button>
    <button class="preset-btn" onclick="fillGoal('Find everything across submittals, quotes, PDFs, and purchase orders for Voltera Switchgear Co. and flag every schedule or spec risk')">Voltera audit (PDF + CSV)</button>
    <button class="preset-btn" onclick="fillGoal('Evaluate the 480V switchgear vendor quotes against project specs and schedule, catch any specialist conflicts, and recommend who to award or clarify')">Track 1.2 Switchgear quotes</button>
    <button class="preset-btn" onclick="fillGoal('Check deliveries against purchase orders and tell vendors about shortages')">Delivery reconciliation</button>
  </div>
  <div class="presets" style="margin-top:6px;padding-top:6px;border-top:1px dashed var(--line)">
    <span class="meta-line">What-If Simulator:</span>
    <input type="text" id="wi-sub" placeholder="SUB-004 (or blank=all)" style="width:150px;padding:4px 8px;font-size:12px">
    <input type="number" id="wi-slip" value="10" min="-60" max="180" title="Slip days" style="width:82px;padding:4px 8px;font-size:12px">
    <input type="number" id="wi-lead" placeholder="Lead d" min="1" max="365" title="Override lead_time_days" style="width:86px;padding:4px 8px;font-size:12px">
    <button type="button" class="preset-btn" onclick="runWhatIf()">Simulate What-If</button>
    <span id="wi-summary" class="meta-line"></span>
  </div>
</section>

<main class="layout">
  <aside class="col">
    <h2 class="sec-title">Jobs (SQLite State)</h2>
    <div id="jobs-list"><p class="empty">No jobs started yet. Run one above.</p></div>

    <h2 class="sec-title" style="margin-top:18px">Workspace PDFs &amp; Docs</h2>
    <div id="docs-list"><p class="empty">No documents found.</p></div>

    <h2 class="sec-title" style="margin-top:18px">RFC-2822 Outbox (.eml)</h2>
    <div id="outbox-list"><p class="empty">No emails sent yet.</p></div>
  </aside>

  <section class="col">
    <div id="crash-banner" style="display:none" class="banner banner-red"></div>
    <div class="tabs">
      <button class="tab active" data-tab="brief" onclick="switchTab('brief')">Brief &amp; Provenance</button>
      <button class="tab" data-tab="plan" onclick="switchTab('plan')">Plan Steps</button>
      <button class="tab" data-tab="log" onclick="switchTab('log')">Audit Trail</button>
      <button class="tab" data-tab="json" onclick="switchTab('json')">Verified JSON</button>
      <button type="button" class="preset-btn" id="export-brief-btn" style="margin-left:auto;align-self:center" onclick="exportBrief('html')">Export Brief</button>
      <button type="button" class="preset-btn" style="align-self:center;margin-left:4px" onclick="exportBrief('pdf')">PDF</button>
      <button type="button" class="preset-btn" style="align-self:center;margin-left:4px" onclick="exportBrief('md')">MD</button>
    </div>
    <div id="main-stage"><p class="empty">Select a job on the left or run a new job above to inspect verified findings and clickable source citations.</p></div>
  </section>

  <aside class="col">
    <div style="display:flex;justify-content:space-between;align-items:center;border-bottom:1px solid var(--line);padding-bottom:4px;margin-bottom:8px">
      <h2 class="sec-title" style="margin:0;border:0;padding:0">Source Provenance Inspector</h2>
      <button type="button" class="preset-btn" onclick="clearInspector()">Clear</button>
    </div>
    <div id="inspector" style="margin-bottom:16px"><p class="empty">Click any citation pill (e.g. <code>submittals.csv:row 3</code>, <code>.pdf:page 2</code>) or document to inspect.</p></div>

    <h2 class="sec-title">Human Approval Gate (<span id="pend-cnt">0</span> pending)</h2>
    <div id="pending-list"><p class="empty">No pending approvals.</p></div>
  </aside>
</main>

<script>
let STATE = null;
let SELECTED_JOB = null;
let JOB_DETAIL = null;
let ACTIVE_TAB = 'brief';
let LAST_CRASHED_JOB = null;

function esc(s) {
  return String(s ?? '').replace(/&/g,'&amp;').replace(/</g,'&lt;').replace(/>/g,'&gt;').replace(/"/g,'&quot;');
}

async function api(url, opts) {
  const res = await fetch(url, opts);
  const txt = await res.text();
  try { return JSON.parse(txt); } catch { return { ok: false, error: txt }; }
}

function fillGoal(text) {
  document.getElementById('goal-input').value = text;
}

async function refreshAll(selectJobId) {
  STATE = await api('/api/state');
  renderHeader();
  renderSidebar();
  renderPending();
  if (selectJobId) {
    SELECTED_JOB = selectJobId;
  } else if (!SELECTED_JOB && STATE.jobs.length) {
    SELECTED_JOB = STATE.jobs[0].id;
  }
  if (SELECTED_JOB) {
    await loadJob(SELECTED_JOB);
  } else {
    JOB_DETAIL = null;
    renderMain();
  }
}

function renderHeader() {
  document.getElementById('hud-day').textContent = `Day ${STATE.day} (${STATE.date})`;
  const sentEl = document.getElementById('hud-sent');
  sentEl.textContent = `Emails sent: ${STATE.emails_sent} | duplicates: ${STATE.duplicates}`;
  sentEl.className = 'pill ' + (STATE.duplicates === 0 ? 'pill-green' : 'pill-red');
  const chEl = document.getElementById('hud-chain');
  const ch = STATE.audit_chain || {};
  chEl.textContent = ch.status_label || (ch.ok === false ? 'Audit chain: BROKEN' : 'Audit chain: intact');
  chEl.className = 'pill ' + (ch.ok === false ? 'pill-red' : 'pill-green');
  document.getElementById('hud-prov').textContent = `LLM: ${STATE.provider || 'offline-only'}`;
}

function renderSidebar() {
  const jl = document.getElementById('jobs-list');
  if (!STATE.jobs.length) {
    jl.innerHTML = '<p class="empty">No jobs yet.</p>';
  } else {
    jl.innerHTML = STATE.jobs.map(j => {
      const cls = j.id === SELECTED_JOB ? 'job-item active' : 'job-item';
      const stCls = j.status === 'waiting_approval' ? 'pill-amber' : (j.status === 'done' ? 'pill-green' : '');
      const ver = j.verifier_checked ? `${j.verifier_passed}/${j.verifier_checked}` : 'running';
      return `<div class="${cls}" onclick="loadJob(${j.id})">
        <div style="display:flex;justify-content:space-between;align-items:center;gap:6px">
          <b>#${j.id}</b>
          <span class="pill ${stCls}">${esc(j.status)}</span>
        </div>
        <div style="margin:4px 0;font-size:12px">${esc(j.goal.slice(0, 90))}${j.goal.length > 90 ? '...' : ''}</div>
        <div class="meta-line">${esc(j.planner)} &middot; ver ${esc(ver)} &middot; pend ${j.pending_count}</div>
      </div>`;
    }).join('');
  }

  const dl = document.getElementById('docs-list');
  if (!STATE.documents.length) {
    dl.innerHTML = '<p class="empty">No documents in workspace.</p>';
  } else {
    dl.innerHTML = STATE.documents.map(d => {
      const cite = d.format === 'pdf' ? `${d.filename}:page 1` : d.filename;
      return `<div class="doc-item" data-cite="${esc(cite)}">
        <div style="font-weight:600;word-break:break-all">${esc(d.filename)}</div>
        <div class="meta-line">${esc(d.format.toUpperCase())} &middot; ${d.pages} page(s) &middot; ${d.bytes} B</div>
      </div>`;
    }).join('');
  }

  const ol = document.getElementById('outbox-list');
  if (!STATE.outbox.length) {
    ol.innerHTML = '<p class="empty">No .eml files exported yet.</p>';
  } else {
    ol.innerHTML = STATE.outbox.map(fn => `<div class="doc-item" data-outbox="${esc(fn)}">
      <div style="font-family:var(--mono);font-size:11px">${esc(fn)}</div>
    </div>`).join('');
  }
}

function spanLookup(item) {
  const m = {};
  const list = [];
  if (item && item.evidence_span && item.evidence_span.source && item.evidence_span.text) list.push(item.evidence_span);
  if (item && Array.isArray(item.evidence_spans)) {
    for (const sp of item.evidence_spans) if (sp && sp.source && sp.text) list.push(sp);
  }
  for (const sp of list) if (!m[sp.source]) m[sp.source] = sp.text;
  return {map: m, list};
}

function renderCiteButtons(srcStrOrArr, spanMap) {
  const arr = Array.isArray(srcStrOrArr)
    ? srcStrOrArr
    : String(srcStrOrArr || '').split(',').map(x => x.trim()).filter(Boolean);
  if (!arr.length || (arr.length === 1 && arr[0] === '-')) return '<span class="meta-line">-</span>';
  const smap = spanMap || {};
  return arr.map(s => {
    const snip = smap[s] || '';
    const snAttr = snip ? ` data-snippet="${esc(snip)}"` : '';
    return `<button type="button" class="cite-btn" data-cite="${esc(s)}"${snAttr}>${esc(s)}</button>`;
  }).join('');
}

function renderSpanChips(item) {
  const {list} = spanLookup(item);
  if (!list.length) return '';
  return `<div style="margin-top:4px">${list.slice(0, 3).map(sp =>
    `<button type="button" class="cite-btn" data-cite="${esc(sp.source)}" data-snippet="${esc(sp.text)}" title="${esc(sp.text)}" style="background:#fef9c3;border-color:#ca8a04">Span: "${esc(sp.text.slice(0, 42))}${sp.text.length > 42 ? '...' : ''}"</button>`
  ).join(' ')}</div>`;
}

async function loadJob(jobId) {
  SELECTED_JOB = jobId;
  renderSidebar();
  JOB_DETAIL = await api(`/api/job?id=${jobId}`);
  const rbtn = document.getElementById('resume-btn');
  if (JOB_DETAIL && JOB_DETAIL.job && JOB_DETAIL.job.status !== 'done') {
    rbtn.style.display = 'inline-block';
    rbtn.textContent = `Resume Job #${jobId}`;
  } else {
    rbtn.style.display = 'none';
  }
  renderMain();
}

function switchTab(t) {
  ACTIVE_TAB = t;
  document.querySelectorAll('.tab').forEach(el => el.classList.toggle('active', el.dataset.tab === t));
  renderMain();
}

function renderMain() {
  const stage = document.getElementById('main-stage');
  if (!JOB_DETAIL || !JOB_DETAIL.job) {
    stage.innerHTML = '<p class="empty">Select a job or run a plain-English goal above.</p>';
    return;
  }
  const j = JOB_DETAIL.job;
  const rep = JOB_DETAIL.report || {};
  const bd = JOB_DETAIL.brief_data;

  if (ACTIVE_TAB === 'plan') {
    const steps = JOB_DETAIL.plan_steps || [];
    if (!steps.length) { stage.innerHTML = '<p class="empty">No persisted plan steps yet.</p>'; return; }
    stage.innerHTML = `<table><thead><tr><th>Step Key</th><th>Title</th><th>Status</th><th>Day</th><th>Notes</th></tr></thead><tbody>` +
      steps.map(s => `<tr><td><code>${esc(s.step_key)}</code></td><td>${esc(s.title)}</td><td><span class="pill">${esc(s.status)}</span></td><td>${s.updated_day}</td><td>${esc(s.notes)}</td></tr>`).join('') +
      `</tbody></table>`;
    return;
  }
  if (ACTIVE_TAB === 'log') {
    const acts = JOB_DETAIL.actions || [];
    stage.innerHTML = `<table><thead><tr><th>ID</th><th>Day</th><th>Tool</th><th>Status</th><th>Reason / Decision</th><th>Sources</th></tr></thead><tbody>` +
      acts.map(a => {
        const stCls = a.status === 'done' ? 'pill-green' : (a.status === 'rejected' ? 'pill-red' : 'pill-amber');
        const noteParts = [a.reason];
        if (a.approved_by) noteParts.push(`by ${a.approved_by}: ${a.comment || ''}`);
        if (a.notes) noteParts.push(a.notes.trim());
        return `<tr><td class="meta-line">#${a.id}</td><td class="meta-line">d${a.day ?? a.sim_day ?? 0}</td><td><code>${esc(a.tool)}</code></td><td><span class="pill ${stCls}">${esc(a.status)}</span></td><td>${esc(noteParts.filter(Boolean).join(' | '))}</td><td>${renderCiteButtons(a.sources || [])}</td></tr>`;
      }).join('') + `</tbody></table>`;
    return;
  }
  if (ACTIVE_TAB === 'json') {
    stage.innerHTML = `<pre>${esc(JSON.stringify(rep, null, 2))}</pre>`;
    return;
  }

  // Brief & Provenance tab
  if (!bd) {
    stage.innerHTML = `<div class="banner"><div><b>Job #${j.id}</b> is <code>${esc(j.status)}</code> (no final report saved yet — click Resume above to finish from SQLite state).</div></div>`;
    return;
  }
  const ver = rep.verification || {};
  const verCls = (ver.failed && ver.failed.length) ? 'pill-red' : 'pill-green';
  let out = `<div style="display:flex;flex-wrap:wrap;gap:8px;align-items:center;margin-bottom:10px">
    <span class="pill pill-dark">Job #${j.id}</span>
    <span class="pill">Planner: ${esc(bd.planner)}</span>
    <span class="pill">Conf: ${esc(bd.confidence)}</span>
    <span class="pill ${verCls}">${esc(bd.verifier)}</span>
  </div>
  <div class="verdict">${esc(bd.verdict)}</div>`;

  if (rep.security_alerts && rep.security_alerts.length) {
    out += `<div class="banner banner-red"><div><b>SECURITY ALERT:</b> Untrusted instruction injection blocked &amp; flagged (` +
      rep.security_alerts.map(a => esc(a.email_id || a.source || 'alert')).join(', ') +
      `). ` + renderCiteButtons(rep.security_alerts.map(a => a.email_id ? `inbox.jsonl:${a.email_id}` : (a.source || '')).filter(Boolean)) +
      `</div></div>`;
  }

  if (rep.conflicts && rep.conflicts.length) {
    out += `<h3 class="sec-title">Track 1.2 Specialist Conflicts</h3>` +
      rep.conflicts.map(c => `<div class="conflict-box">
        <div><b>${esc(c.type || 'conflict')}</b> &middot; ${esc(c.quote_id || '')} ${esc(c.vendor || '')} (conf ${esc(c.confidence)})</div>
        <div style="margin:4px 0">${esc(c.detail || c.why || '')}</div>
        <div>${renderCiteButtons(c.sources || [], spanLookup(c).map)}</div>
        ${renderSpanChips(c)}
      </div>`).join('');
  }

  out += `<h3 class="sec-title">Do Today (Click any source to inspect)</h3>` +
    `<table><thead><tr><th>#</th><th>Item</th><th>Why</th><th>Owner</th><th>Gate</th><th>Sources</th><th>Conf</th></tr></thead><tbody>` +
    (bd.do_today.length ? bd.do_today.map(r => `<tr>
      <td class="meta-line">${r.rank}</td>
      <td><b>${esc(r.item)}</b></td>
      <td>${esc(r.why)}</td>
      <td>${esc(r.owner)}</td>
      <td class="meta-line">${esc(r.action_id)}</td>
      <td>${renderCiteButtons(r.sources)}</td>
      <td class="meta-line">${esc(r.confidence)}</td>
    </tr>`).join('') : `<tr><td colspan="7" class="empty">Nothing actionable today.</td></tr>`) +
    `</tbody></table>`;

  if (bd.risks && bd.risks.length) {
    out += `<h3 class="sec-title">Schedule Risks</h3>
    <table><thead><tr><th>Severity</th><th>Item</th><th>Days vs Needed</th><th>Float Left</th><th>Sources</th><th>Conf</th></tr></thead><tbody>` +
    bd.risks.slice(0, 15).map(r => {
      const lv = r.level === 'delays_activity' ? '<span class="pill pill-red">RED delays</span>' :
                 (r.level === 'consumes_float' ? '<span class="pill pill-amber">AMBER float</span>' : `<span class="pill">${esc(r.level)}</span>`);
      const fl = (typeof r.activity_baseline_float_days === 'number' && typeof r.slack_days === 'number')
        ? (r.slack_days >= 0 ? `${r.activity_baseline_float_days}d` : `${r.activity_baseline_float_days + r.slack_days}d`)
        : 'n/a';
      return `<tr><td>${lv}</td><td>${esc(r.submittal_id)} ${esc(r.package || '')}</td><td class="meta-line">${r.slack_days}d</td><td class="meta-line">${fl}</td><td>${renderCiteButtons(r.sources || [])}</td><td class="meta-line">${esc(r.confidence)}</td></tr>`;
    }).join('') + `</tbody></table>`;
  }

  if (rep.findings && rep.findings.length) {
    out += `<h3 class="sec-title">Verified Findings</h3>
    <table><thead><tr><th>Item</th><th>Detail</th><th>Sources</th><th>Conf</th></tr></thead><tbody>` +
    rep.findings.map(f => `<tr><td><b>${esc(f.item || '')}</b></td><td>${esc(f.detail || '')}${renderSpanChips(f)}</td><td>${renderCiteButtons(f.sources || [], spanLookup(f).map)}</td><td class="meta-line">${esc(f.confidence)}</td></tr>`).join('') +
    `</tbody></table>`;
  }

  if (rep.shortages && rep.shortages.length) {
    out += `<h3 class="sec-title">Delivery Shortages</h3>
    <table><thead><tr><th>PO / Line</th><th>Item</th><th>Ordered</th><th>Received</th><th>Short By</th><th>Sources</th></tr></thead><tbody>` +
    rep.shortages.map(s => `<tr><td><b>${esc(s.po_id)} line ${esc(s.line)}</b></td><td>${esc(s.item)}</td><td class="meta-line">${s.ordered}</td><td class="meta-line">${s.received}</td><td class="meta-line" style="color:var(--red);font-weight:700">${s.short_by}</td><td>${renderCiteButtons(s.sources || [])}</td></tr>`).join('') +
    `</tbody></table>`;
  }

  out += `<h3 class="sec-title">What Changed</h3><pre>${esc(bd.what_changed_lines.join('\\n'))}</pre>`;
  if (rep.needs_human && rep.needs_human.length) {
    out += `<h3 class="sec-title">Needs Human Decision (${rep.needs_human.length})</h3><ul>` +
      rep.needs_human.map(h => `<li>${esc(h)}</li>`).join('') + `</ul>`;
  }
  stage.innerHTML = out;
}

function renderPending() {
  const cnt = document.getElementById('pend-cnt');
  const box = document.getElementById('pending-list');
  const items = STATE.pending_approvals || [];
  cnt.textContent = String(items.length);
  if (!items.length) {
    box.innerHTML = '<p class="empty">No pending approvals. All irreversible actions are gated.</p>';
    return;
  }
  box.innerHTML = items.map(c => `<div class="card">
    <div style="display:flex;justify-content:space-between;align-items:center">
      <h3>Action #${c.action_id} &middot; Job #${c.job_id}</h3>
      <span class="pill pill-amber">${esc(c.tool)}</span>
    </div>
    <div class="meta-line" style="margin:4px 0">
      <b>To:</b> ${esc(c.recipient)}<br>
      <b>Subject:</b> ${esc(c.subject)}<br>
      <b>Reason:</b> ${esc(c.reason)}<br>
      ${c.lateness_status ? `<b>Late:</b> ${esc(c.lateness_status)} &middot; ` : ''}<b>Risk conf:</b> ${esc(c.confidence)}
    </div>
    <div style="margin:4px 0">${renderCiteButtons(c.sources || [])}</div>
    <pre>${esc(c.body)}</pre>
    <div class="row-actions">
      <input type="text" id="cmt-${c.action_id}" placeholder="Decision comment...">
      <button class="approve" onclick="decide(${c.action_id}, 'approve')">Approve &amp; Send</button>
      <button class="reject" onclick="decide(${c.action_id}, 'reject')">Reject</button>
    </div>
  </div>`).join('');
}

function exportBrief(fmt) {
  if (!SELECTED_JOB) { alert('Select a job first.'); return; }
  window.open(`/api/brief?job=${encodeURIComponent(SELECTED_JOB)}&format=${encodeURIComponent(fmt)}`, '_blank');
}

async function runWhatIf() {
  const rawId = document.getElementById('wi-sub').value.trim().toUpperCase();
  const slip = parseInt(document.getElementById('wi-slip').value || '0', 10) || 0;
  const leadRaw = document.getElementById('wi-lead').value.trim();
  const payload = {
    submittal_id: rawId.startsWith('ACT-') ? '' : rawId,
    activity_id: rawId.startsWith('ACT-') ? rawId : '',
    slip_days: slip,
  };
  if (leadRaw) payload.lead_time_days = parseInt(leadRaw, 10);
  const res = await api('/api/whatif', {
    method: 'POST',
    headers: {'Content-Type': 'application/json'},
    body: JSON.stringify(payload),
  });
  if (!res.ok) { alert(res.error || 'What-If failed'); return; }
  const wi = res.result;
  document.getElementById('wi-summary').textContent = wi.summary || '';
  const el = document.getElementById('inspector');
  const rows = (wi.items || []).slice(0, 12).map(it => {
    const b = it.before || {}, af = it.after || {};
    const tag = it.turned_red ? '<span class="pill pill-red">NEW RED</span>' : (it.turned_amber ? '<span class="pill pill-amber">NEW AMBER</span>' : `<span class="pill">${esc(af.level || '')}</span>`);
    return `<tr><td><b>${esc(it.submittal_id)}</b></td><td>${esc(b.level)} (${esc(b.slack_days)}d, fl=${esc(b.float_left_days)})</td><td>${esc(af.level)} (${esc(af.slack_days)}d, fl=${esc(af.float_left_days)}) ${tag}</td><td>${renderCiteButtons(it.sources || [])}</td></tr>`;
  }).join('');
  el.innerHTML = `<div class="card">
    <div style="font-weight:700;margin-bottom:6px">What-If Schedule Simulation</div>
    <div class="meta-line" style="margin-bottom:8px">${esc(wi.summary)}</div>
    <table><thead><tr><th>Submittal</th><th>Before</th><th>After</th><th>Sources</th></tr></thead><tbody>${rows}</tbody></table>
  </div>`;
}

async function runGoal() {
  const goal = document.getElementById('goal-input').value.trim();
  if (!goal) { alert('Enter a job goal first.'); return; }
  const planner = document.getElementById('planner-sel').value;
  const crashAfter = parseInt(document.getElementById('crash-input').value || '0', 10) || 0;
  const btn = document.getElementById('run-btn');
  btn.disabled = true; btn.textContent = 'Running...';
  document.getElementById('crash-banner').style.display = 'none';
  try {
    const res = await api('/api/run', {
      method: 'POST',
      headers: {'Content-Type': 'application/json'},
      body: JSON.stringify({goal, planner, crash_after: crashAfter}),
    });
    if (res.crashed) {
      LAST_CRASHED_JOB = res.job_id;
      const b = document.getElementById('crash-banner');
      b.style.display = 'flex';
      b.innerHTML = `<div><b>SIMULATED CRASH ON JOB #${res.job_id}:</b> ${esc(res.message)}. SQLite saved partial actions &amp; plan steps.</div>` +
        `<button class="primary" onclick="resumeJob(${res.job_id})">Resume Fresh Agent (0 Dupes)</button>`;
    }
    await refreshAll(res.job_id);
  } finally {
    btn.disabled = false; btn.textContent = 'Run Job';
  }
}

async function resumeSelectedJob() {
  if (SELECTED_JOB) await resumeJob(SELECTED_JOB);
}

async function resumeJob(jobId) {
  const planner = document.getElementById('planner-sel').value;
  const btn = document.getElementById('resume-btn');
  btn.disabled = true;
  document.getElementById('crash-banner').style.display = 'none';
  try {
    const res = await api('/api/run', {
      method: 'POST',
      headers: {'Content-Type': 'application/json'},
      body: JSON.stringify({job_id: jobId, planner}),
    });
    await refreshAll(res.job_id || jobId);
  } finally {
    btn.disabled = false;
  }
}

async function decide(actionId, decision) {
  const cmt = (document.getElementById(`cmt-${actionId}`) || {}).value || '';
  await api('/api/decide', {
    method: 'POST',
    headers: {'Content-Type': 'application/json'},
    body: JSON.stringify({action_id: actionId, decision, comment: cmt}),
  });
  await refreshAll(SELECTED_JOB);
}

async function advanceDays(days) {
  await api('/api/advance', {
    method: 'POST',
    headers: {'Content-Type': 'application/json'},
    body: JSON.stringify({days}),
  });
  await refreshAll(SELECTED_JOB);
}

async function resetWorkspace(dataDir) {
  document.getElementById('crash-banner').style.display = 'none';
  SELECTED_JOB = null;
  await api('/api/reset', {
    method: 'POST',
    headers: {'Content-Type': 'application/json'},
    body: JSON.stringify({data_dir: dataDir}),
  });
  document.getElementById('inspector').innerHTML = '<p class="empty">Workspace reset. Click any citation or document to inspect.</p>';
  await refreshAll(null);
}

function clearInspector() {
  document.getElementById('inspector').innerHTML = '<p class="empty">Click any citation pill or workspace document to inspect its source.</p>';
}

function highlightPreText(rawText, snippet) {
  const txt = String(rawText || '');
  const snip = String(snippet || '').trim();
  if (!snip) return esc(txt);
  const parts = snip.split(/\\s+/).filter(Boolean).map(p => p.replace(/[.*+?^${}()|[\\]\\\\]/g, '\\\\$&'));
  if (!parts.length) return esc(txt);
  const rx = new RegExp(parts.join('\\\\s+'));
  const m = rx.exec(txt);
  if (!m) return esc(txt);
  return esc(txt.slice(0, m.index)) +
    `<mark style="background:#fef08a;padding:1px 3px;font-weight:700">${esc(m[0])}</mark>` +
    esc(txt.slice(m.index + m[0].length));
}

async function inspectSource(cite, snippet) {
  const el = document.getElementById('inspector');
  el.scrollIntoView({behavior: 'smooth', block: 'nearest'});
  let url = '/api/source?cite=' + encodeURIComponent(cite);
  if (snippet) url += '&snippet=' + encodeURIComponent(snippet);
  const res = await api(url);
  if (!res.ok) {
    el.innerHTML = `<div class="banner banner-red">${esc(res.error || 'Failed to load source')}</div>`;
    return;
  }
  const snipBanner = res.highlight_snippet
    ? (res.highlight_matched
        ? `<div class="banner" style="background:#fef9c3;border-color:#ca8a04;color:#713f12">Verified evidence span highlighted: "${esc(res.highlight_snippet)}"</div>`
        : `<div class="banner banner-red">Evidence span NOT matched verbatim in source: "${esc(res.highlight_snippet)}"</div>`)
    : '';
  if (res.kind === 'pdf') {
    let nav = '';
    for (let p = 1; p <= res.total_pages; p++) {
      const cls = p === res.page ? 'pill pill-dark' : 'cite-btn';
      nav += `<button class="${cls}" data-cite="${esc(res.filename + ':page ' + p)}">Page ${p}</button> `;
    }
    const sig = res.extracted || {};
    const badges = [
      ...(sig.kaic_ratings || []).slice(0, 3),
      ...(sig.enclosures || []).slice(0, 2),
      ...(sig.lead_times_days || []).slice(0, 2).map(d => d + 'd lead'),
      ...(sig.prices_usd || []).slice(0, 2).map(p => '$' + p.toLocaleString()),
    ].map(x => `<span class="pill">${esc(x)}</span>`).join(' ');
    const inj = (res.injection_warnings && res.injection_warnings.length)
      ? `<div class="banner banner-red">Prompt injection flagged: ${esc(res.injection_warnings.join(', '))}</div>` : '';
    el.innerHTML = `<div class="card">
      <div style="font-weight:700">${esc(res.filename)} &middot; Page ${res.page} of ${res.total_pages}</div>
      <div style="margin:6px 0">${nav}</div>
      ${inj}${snipBanner}
      <div style="margin:6px 0">${badges}</div>
      <pre>${highlightPreText(res.text, res.highlight_snippet)}</pre>
    </div>`;
    return;
  }
  if (res.kind === 'inbox') {
    const em = res.email || {};
    const inj = (res.injection_warnings && res.injection_warnings.length)
      ? `<div class="banner banner-red">BLOCKED INJECTION PATTERNS: ${esc(res.injection_warnings.join(', '))}</div>` : '';
    el.innerHTML = `<div class="card">
      <div style="font-weight:700">Email ${esc(em.id)} &middot; Day ${esc(em.day)} (${esc(em.date)})</div>
      <div class="meta-line">From: ${esc(em.from || '')} &middot; Submittal: ${esc(em.submittal_id || '')}</div>
      <div><b>Subject:</b> ${esc(em.subject || '')}</div>
      ${inj}${snipBanner}
      <pre>${highlightPreText(em.body || '', res.highlight_snippet)}</pre>
    </div>`;
    return;
  }
  if (res.kind === 'table') {
    const ths = (res.headers || []).map(h => `<th>${esc(h)}</th>`).join('');
    const trs = (res.rows || []).map(r =>
      `<tr class="${r.highlighted ? 'hl' : ''}"><td class="meta-line">${r.row}</td>${r.cells.map(c => `<td>${esc(c)}</td>`).join('')}</tr>`
    ).join('');
    el.innerHTML = `<div class="card">
      <div style="font-weight:700;margin-bottom:6px">${esc(res.filename)} (highlighted row: ${esc((res.target_rows || []).join(', '))})</div>
      <div style="overflow-x:auto"><table><thead><tr><th>Row</th>${ths}</tr></thead><tbody>${trs}</tbody></table></div>
    </div>`;
  }
}

async function inspectOutbox(fname) {
  const el = document.getElementById('inspector');
  const res = await api('/api/outbox?file=' + encodeURIComponent(fname));
  if (!res.ok) {
    el.innerHTML = `<div class="banner banner-red">${esc(res.error || 'Not found')}</div>`;
    return;
  }
  el.innerHTML = `<div class="card">
    <div style="font-weight:700;margin-bottom:6px">RFC-2822 Outbox Message: ${esc(res.file)}</div>
    <pre>${esc(res.content)}</pre>
  </div>`;
}

document.addEventListener('click', (ev) => {
  const cEl = ev.target.closest('[data-cite]');
  if (cEl) { inspectSource(cEl.dataset.cite, cEl.dataset.snippet || ''); return; }
  const oEl = ev.target.closest('[data-outbox]');
  if (oEl) { inspectOutbox(oEl.dataset.outbox); }
});

refreshAll(null);
</script>
</body>
</html>
"""


def make_cockpit_handler(approver: str | None = None):
    """Build stdlib BaseHTTPRequestHandler serving the Swiss Amber Cockpit and single-action approvals."""
    from . import approvals
    who = approver or approvals.default_approver()

    class CockpitHandler(BaseHTTPRequestHandler):
        def log_message(self, format, *args):
            return

        def _send_bytes(self, status: int, content_type: str, data: bytes):
            self.send_response(status)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def _send_json(self, status: int, obj: dict | list):
            self._send_bytes(status, "application/json; charset=utf-8", json.dumps(obj, default=str).encode("utf-8"))

        def _read_json_body(self) -> dict:
            length = int(self.headers.get("Content-Length", "0") or 0)
            raw = self.rfile.read(length).decode("utf-8") if length > 0 else "{}"
            return json.loads(raw) if raw.strip() else {}

        def do_GET(self):
            parsed = urllib.parse.urlparse(self.path)
            qs = urllib.parse.parse_qs(parsed.query)
            if parsed.path == "/":
                page = _HTML_TEMPLATE.replace("__APPROVER_HTML__", html.escape(who)).encode("utf-8")
                self._send_bytes(200, "text/html; charset=utf-8", page)
                return
            if parsed.path == "/api/state":
                self._send_json(200, build_ui_state(who))
                return
            if parsed.path == "/api/job":
                try:
                    jid = int((qs.get("id") or ["0"])[0])
                except ValueError:
                    self._send_json(400, {"ok": False, "error": "invalid job id"})
                    return
                det = build_job_detail(jid)
                if det is None:
                    self._send_json(404, {"ok": False, "error": "job not found"})
                    return
                self._send_json(200, det)
                return
            if parsed.path == "/api/source":
                cite = (qs.get("cite") or [""])[0]
                snippet = (qs.get("snippet") or [""])[0]
                self._send_json(200, resolve_source_citation(cite, config.work(), snippet=snippet))
                return
            if parsed.path == "/api/outbox":
                fname = (qs.get("file") or [""])[0]
                path = _safe_work_file(f"outbox/{os.path.basename(fname)}", config.work())
                if not path:
                    self._send_json(404, {"ok": False, "error": "outbox file not found"})
                    return
                txt = open(path, encoding="utf-8", errors="replace").read()
                self._send_json(200, {"ok": True, "file": os.path.basename(path), "content": txt})
                return
            if parsed.path == "/api/brief":
                from . import render as rnd_mod
                import tempfile
                try:
                    jid = int((qs.get("job") or ["0"])[0])
                except ValueError:
                    self._send_json(400, {"ok": False, "error": "invalid job id"})
                    return
                fmt = str((qs.get("format") or ["html"])[0]).lower()
                if fmt not in ("html", "md", "pdf"):
                    self._send_json(400, {"ok": False, "error": f"unsupported format {fmt!r}"})
                    return
                j = state.get_job(jid)
                if not j or not j.get("report"):
                    self._send_json(404, {"ok": False, "error": f"report not found for job {jid}"})
                    return
                rep = j["report"]
                if fmt == "html":
                    data = rnd_mod.render_brief_html(rep, work_dir=config.work()).encode("utf-8")
                    self._send_bytes(200, "text/html; charset=utf-8", data)
                elif fmt == "md":
                    data = rnd_mod.render_brief_markdown(rep, work_dir=config.work()).encode("utf-8")
                    self._send_bytes(200, "text/markdown; charset=utf-8", data)
                else:
                    fd, tmp_pdf = tempfile.mkstemp(suffix=".pdf")
                    os.close(fd)
                    try:
                        rnd_mod.render_brief_pdf(rep, tmp_pdf, work_dir=config.work())
                        pdf_bytes = open(tmp_pdf, "rb").read()
                    finally:
                        if os.path.exists(tmp_pdf):
                            os.remove(tmp_pdf)
                    self._send_bytes(200, "application/pdf", pdf_bytes)
                return
            self._send_json(404, {"ok": False, "error": "not found"})

        def do_POST(self):
            state.init()
            parsed = urllib.parse.urlparse(self.path)
            if parsed.path == "/decide":
                length = int(self.headers.get("Content-Length", "0") or 0)
                raw = self.rfile.read(length).decode("utf-8")
                form = urllib.parse.parse_qs(raw)
                aid = int(form.get("action_id", ["0"])[0])
                decision = form.get("decision", [""])[0]
                comment = form.get("comment", [""])[0].strip()
                if aid and decision in ("approve", "reject"):
                    Agent().decide(aid, decision == "approve", who=who, comment=comment or f"{decision} via web-ui")
                self.send_response(303)
                self.send_header("Location", "/")
                self.end_headers()
                return

            try:
                body = self._read_json_body()
            except Exception as exc:
                self._send_json(400, {"ok": False, "error": f"invalid JSON: {exc}"})
                return

            if parsed.path == "/api/decide":
                aid = int(body.get("action_id") or 0)
                decision = str(body.get("decision") or "").lower()
                comment = str(body.get("comment") or "").strip()
                if not aid or decision not in ("approve", "reject"):
                    self._send_json(400, {"ok": False, "error": "requires action_id and single decision approve|reject"})
                    return
                res = Agent().decide(aid, decision == "approve", who=who, comment=comment or f"{decision} via web-ui")
                self._send_json(200, {"ok": True, "result": res})
                return

            if parsed.path == "/api/advance":
                days = max(1, min(30, int(body.get("days") or 1)))
                new_day = events.advance(days)
                self._send_json(200, {"ok": True, "day": new_day, "date": config.date_of(new_day).isoformat()})
                return

            if parsed.path == "/api/whatif":
                from . import specialists as sp_mod
                res = sp_mod.what_if_schedule(body or {})
                self._send_json(200, {"ok": True, "result": res})
                return

            if parsed.path == "/api/reset":
                d_dir = str(body.get("data_dir") or "").strip() or None
                if d_dir:
                    cand = os.path.abspath(os.path.join(config.ROOT, d_dir))
                    if not cand.startswith(os.path.abspath(config.ROOT) + os.sep) or not os.path.isdir(cand):
                        self._send_json(400, {"ok": False, "error": f"invalid data_dir {d_dir!r}"})
                        return
                    d_dir = cand
                dataset.reset_workspace(data_dir=d_dir)
                state.init()
                self._send_json(200, {"ok": True, "day": state.day()})
                return

            if parsed.path == "/api/run":
                from functools import partial
                planner_kind = str(body.get("planner") or "auto")
                if planner_kind not in ("auto", "offline", "llm"):
                    planner_kind = "auto"
                crash_raw = body.get("crash_after")
                crash_after = int(crash_raw) if crash_raw and int(crash_raw) > 0 else None
                job_id = int(body.get("job_id") or 0)
                goal = str(body.get("goal") or "").strip()
                ag = Agent(partial(make_planner, planner_kind), crash_after=crash_after)
                if not job_id:
                    if not goal:
                        self._send_json(400, {"ok": False, "error": "goal is required for new job"})
                        return
                    job_id = ag.start_job(goal)
                try:
                    rep = ag.run(job_id)
                    self._send_json(200, {"ok": True, "crashed": False, "job_id": job_id, "report": rep})
                except SimulatedCrash as exc:
                    self._send_json(200, {"ok": True, "crashed": True, "job_id": job_id, "message": str(exc)})
                return

            self._send_json(404, {"ok": False, "error": "unknown endpoint"})

    return CockpitHandler
