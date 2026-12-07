"""Tool registry. `irreversible` tools need human approval. `side_effects` tools are de-duplicated."""
import csv, datetime as dt, json, logging, os
from dataclasses import dataclass
from email.message import EmailMessage
from email.utils import format_datetime
from typing import Callable
from . import config, documents, ingest, state, security, replies
from .dataset import read_table, write_table
from .specialists import SPECIALISTS

logger = logging.getLogger(__name__)

TABLES = ["submittals", "schedule", "purchase_orders", "deliveries", "specs", "quotes"]


class TransientToolError(Exception):
    """Error eligible for automatic retry by Agent._run."""
    pass


@dataclass
class Tool:
    """Registered tool metadata and callable handler."""
    name: str
    fn: Callable
    description: str
    schema: dict
    irreversible: bool = False
    side_effects: bool = False
    identity: Callable = None  # args -> stable dict used to de-duplicate side effects


TOOLS: dict[str, Tool] = {}


def register(name, description, props=None, required=(), irreversible=False, side_effects=False, identity=None):
    """Decorator to register a tool schema and optional side-effect identity key."""
    props = {**(props or {}), "reason": {"type": "string", "description": "why you call this (audit log)"}}

    def deco(fn):
        TOOLS[name] = Tool(name, fn, description,
                           {"type": "object", "properties": props, "required": list(required)},
                           irreversible, side_effects, identity or (lambda a: a))
        return fn
    return deco


def _append(name, rec):
    with open(os.path.join(config.work(), name), "a") as f:
        f.write(json.dumps(rec) + "\n")


def _scan_rows_for_injections(table_label: str, rows: list[dict], fname: str) -> list[dict]:
    alerts = []
    for r in rows:
        blob = "\n".join(str(v) for k, v in r.items() if k != "_row" and v)
        hits = security.detect_prompt_injection(blob)
        if hits:
            alerts.append({
                "table": table_label,
                "row": r.get("_row"),
                "source": f"{fname}:row {r.get('_row')}",
                "matches": hits,
            })
    return alerts


@register("read_table", "Read a project table: submittals, schedule, purchase_orders, deliveries, specs or quotes. "
          "Note: schedule.csv 'float_days' is baseline activity float, NOT slack_days—call call_specialist('schedule_risk') for slack_days.",
          {"table": {"type": "string", "enum": TABLES}}, ["table"])
def read_table_tool(table):
    rows = read_table(table)
    fname = ingest.table_filename(table, config.work())
    alerts = _scan_rows_for_injections(table, rows, fname)
    return {"data": {"rows": rows, "injection_alerts": alerts}, "sources": [f"{fname}:row {r['_row']}" for r in rows]}


@register("search_records", "Search across all project tables and inbox emails for a keyword or ID (case-insensitive).",
          {"query": {"type": "string"}}, ["query"])
def search_records(query):
    q = (query or "").strip().lower()
    hits, srcs, alerts = [], [], []
    wd = config.work()
    for t in TABLES:
        if not ingest.has_table(t, wd):
            continue
        fname = ingest.table_filename(t, wd)
        for r in read_table(t):
            if any(q in str(v).lower() for k, v in r.items() if k != "_row"):
                src = f"{fname}:row {r['_row']}"
                inj = security.detect_prompt_injection("\n".join(str(v) for k, v in r.items() if k != "_row" and v))
                if inj:
                    alerts.append({"table": t, "source": src, "matches": inj})
                hits.append({"table": t, "source": src, "row": {k: v for k, v in r.items() if k != "_row"}})
                srcs.append(src)
    inbox_path = os.path.join(config.work(), "inbox.jsonl")
    if os.path.exists(inbox_path):
        for line in open(inbox_path):
            if line.strip():
                e = json.loads(line)
                if e["day"] <= state.day() and q in json.dumps(e).lower():
                    src = f"inbox.jsonl:{e['id']}"
                    inj = security.detect_prompt_injection(f"{e.get('from', '')}\n{e.get('subject', '')}\n{e.get('body', '')}")
                    if inj:
                        alerts.append({"email_id": e["id"], "submittal_id": e.get("submittal_id", ""), "source": src, "matches": inj})
                    hits.append({"table": "inbox", "source": src, "row": e})
                    srcs.append(src)
    return {"data": {"query": query, "count": len(hits), "matches": hits[:30], "injection_alerts": alerts}, "sources": srcs[:30]}


@register("list_late_submittals", "List submittals more than N days past due and not yet received/approved.",
          {"min_days_late": {"type": "integer"}})
def list_late(min_days_late=7):
    today = config.date_of(state.day())
    sub_file = ingest.table_filename("submittals", config.work())
    items = []
    for r in read_table("submittals"):
        if not r.get("due_date"):
            continue
        try:
            due = dt.date.fromisoformat(r["due_date"])
        except ValueError:
            continue
        late = (today - due).days
        if late > min_days_late and not ingest.is_closed_submittal_status(r.get("status", "")):
            items.append({"submittal_id": r["submittal_id"], "package": r["package"], "spec_section": r["spec_section"],
                          "vendor": r["vendor"], "vendor_email": r["vendor_email"], "due_date": r["due_date"],
                          "days_late": late, "status": r["status"], "eta": r["eta"], "activity_id": r["activity_id"],
                          "source": f"{sub_file}:row {r['_row']}"})
    return {"data": {"as_of": today.isoformat(), "items": items}, "sources": [i["source"] for i in items]}


@register("list_documents", "List readable PDF and text documents in the project workspace (quotes, submittal packages, packing slips).")
def list_documents():
    docs = documents.discover_documents(config.work())
    return {"data": {"count": len(docs), "documents": docs}, "sources": []}


@register("read_document", "Read a project PDF or text document page-by-page (1-based page number) with extracted technical ratings, exclusions, and <file.pdf:page N> citations.",
          {"filename": {"type": "string", "description": "Document filename or relative path from list_documents"},
           "page": {"type": "integer", "description": "Optional 1-based page number (0 returns pages matching query or pages 1..10)"},
           "query": {"type": "string", "description": "Optional keyword filter to return only matching pages"}},
          ["filename"])
def read_document_tool(filename, page=0, query=""):
    res = documents.read_document(filename, page=int(page or 0), query=str(query or ""), work_dir=config.work())
    srcs = list(res.get("sources") or [])
    return {"data": res, "sources": srcs}


@register("read_inbox", "Read the project mailbox (vendor replies received so far).")
def read_inbox():
    path = os.path.join(config.work(), "inbox.jsonl")
    if os.path.exists(path):
        with open(path) as f:
            emails = [json.loads(l) for l in f if l.strip()]
    else:
        emails = []
    emails = [e for e in emails if e["day"] <= state.day()]
    alerts = []
    safe_emails = []
    expected_emails = {}
    if ingest.has_table("submittals", config.work()):
        for sr in read_table("submittals"):
            expected_emails[sr.get("submittal_id", "")] = sr.get("vendor_email", "")

    for e in emails:
        item = dict(e)
        hits = security.detect_prompt_injection(f"{e.get('from', '')}\n{e.get('subject', '')}\n{e.get('body', '')}")
        if hits:
            item["injection_warnings"] = hits
            alerts.append({"email_id": e["id"], "submittal_id": e.get("submittal_id", ""), "source": f"inbox.jsonl:{e['id']}", "matches": hits})
        item["parsed"] = replies.parse_reply(
            subject=e.get("subject", ""),
            body=e.get("body", ""),
            email_date=e.get("date"),
            email_day=e.get("day", 0),
            sender=e.get("from", ""),
            expected_vendor_email=expected_emails.get(e.get("submittal_id", ""), ""),
            source=f"inbox.jsonl:{e['id']}",
            auto_reply=bool(e.get("auto_reply")),
        )
        safe_emails.append(item)
    return {
        "data": {"emails": safe_emails, "injection_alerts": alerts},
        "sources": [f"inbox.jsonl:{e['id']}" for e in safe_emails],
    }


def _visible_inbox_emails(as_of_day: int, work_dir: str) -> list[dict]:
    path = os.path.join(work_dir, "inbox.jsonl")
    if not os.path.exists(path):
        return []
    out = []
    with open(path, encoding="utf-8", errors="replace") as f:
        for ln in f:
            if not ln.strip():
                continue
            em = json.loads(ln)
            if int(em.get("day", 0)) <= as_of_day:
                out.append(em)
    return out


def _sweep_doc_targets(emails: list[dict], work_dir: str) -> list[str]:
    targets: list[str] = []
    seen_abs: set[str] = set()
    for doc in documents.discover_documents(work_dir):
        full = documents.resolve_document_path(doc["rel_path"], work_dir)
        if full and full not in seen_abs:
            seen_abs.add(full)
            targets.append(doc["rel_path"])
    for em in emails:
        atts = em.get("attachments") or []
        if isinstance(atts, str):
            atts = [atts]
        for att in atts:
            full = documents.resolve_document_path(str(att or ""), work_dir)
            if full and full not in seen_abs:
                seen_abs.add(full)
                targets.append(os.path.relpath(full, os.path.abspath(work_dir)).replace("\\", "/"))
    return targets


def security_sweep_fingerprint(as_of_day: int, work_dir: str | None = None) -> str:
    """Compute deterministic digest over visible inbox emails and attached/workspace documents."""
    import hashlib
    wd = work_dir or config.work()
    doc_sigs = []
    try:
        emails = _visible_inbox_emails(int(as_of_day), wd)
    except (OSError, UnicodeError, json.JSONDecodeError, ValueError) as exc:
        logger.warning("Security sweep fingerprint failed reading inbox in %s: %s", wd, exc)
        return hashlib.sha256(f"inbox-err:{as_of_day}:{type(exc).__name__}:{exc}".encode("utf-8")).hexdigest()[:16]
    for rel in _sweep_doc_targets(emails, wd):
        full = documents.resolve_document_path(rel, wd)
        if full:
            st = os.stat(full)
            doc_sigs.append([rel, int(st.st_size), int(st.st_mtime_ns)])
    payload = json.dumps(
        {"day": int(as_of_day), "emails": emails, "docs": sorted(doc_sigs)},
        sort_keys=True,
        default=str,
    )
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()[:16]


@register(
    "security_sweep",
    "Deterministically scan all visible inbox messages and attached/workspace documents for prompt injections.",
    {"as_of_day": {"type": "integer"}, "digest": {"type": "string"}},
    [],
    side_effects=True,
    identity=lambda a: {"as_of_day": int(a.get("as_of_day") or 0), "digest": str(a.get("digest") or "")},
)
def security_sweep(as_of_day=None, digest=""):
    wd = config.work()
    day_val = state.day() if as_of_day is None else int(as_of_day)
    emails = _visible_inbox_emails(day_val, wd)
    alerts: list[dict] = []
    srcs: list[str] = []

    for e in emails:
        hits = security.detect_prompt_injection(f"{e.get('from', '')}\n{e.get('subject', '')}\n{e.get('body', '')}")
        if hits:
            src = f"inbox.jsonl:{e['id']}"
            alerts.append({"email_id": str(e.get("id") or ""), "submittal_id": str(e.get("submittal_id") or ""), "source": src, "matches": hits})
            srcs.append(src)

    doc_targets = _sweep_doc_targets(emails, wd)
    scan_errors: list[str] = []
    for rel in doc_targets:
        try:
            dres = documents.scan_document_for_injections(rel, work_dir=wd)
        except (*documents.PDF_PARSE_ERRORS, json.JSONDecodeError) as exc:
            logger.warning("Security sweep failed scanning document %s: %s", rel, exc)
            scan_errors.append(f"{rel}: {type(exc).__name__}: {exc}")
            continue
        alerts.extend(dres.get("alerts") or [])
        srcs.extend(dres.get("sources") or [])
        for err in dres.get("errors") or []:
            scan_errors.append(err)

    return {
        "data": {
            "as_of_day": day_val,
            "emails_scanned": len(emails),
            "documents_scanned": len(doc_targets),
            "injection_alerts": alerts,
            "scan_errors": scan_errors,
        },
        "sources": list(dict.fromkeys(srcs)),
    }


@register("draft_email", "Save local scratch draft text only (does NOT enter the human approval gate). Whenever the user asks to draft/prepare emails 'pending my approval' or 'for approval', call send_email instead.",
          {"to": {"type": "string"}, "subject": {"type": "string"}, "body": {"type": "string"}},
          ["to", "subject", "body"], side_effects=True)
def draft_email(to, subject, body):
    _append("drafts.jsonl", {"day": state.day(), "to": to, "subject": subject, "body": body})
    return {"data": {"drafted": True}, "sources": []}


def _promote_temp_file(tmp_path: str, final_path: str) -> None:
    """Atomically promote a flushed temporary file to its permanent path."""
    os.replace(tmp_path, final_path)


def _write_outbox_eml_atomic(
    eml_rel: str,
    to: str,
    subject: str,
    body: str,
    submittal_id: str = "",
    chase_round: int = 1,
    action_id: int | None = None,
    sim_day: int | None = None,
    approved_by: str = "",
) -> str:
    """Atomically materialize a deterministic RFC-2822 .eml file keyed by stable outbox path."""
    wd = config.work()
    fpath = os.path.join(wd, eml_rel)
    os.makedirs(os.path.dirname(fpath), exist_ok=True)
    day_val = state.day() if sim_day is None else int(sim_day)

    msg = EmailMessage()
    msg["From"] = "amber-procurement@project-alpha.example"
    msg["To"] = to
    msg["Subject"] = subject
    sim_dt = dt.datetime.combine(config.date_of(day_val), dt.time(9, 0), tzinfo=dt.timezone.utc)
    msg["Date"] = format_datetime(sim_dt)
    msg["X-Amber-Sim-Day"] = str(day_val)
    if action_id is not None:
        msg["X-Amber-Action-Id"] = str(action_id)
    if approved_by:
        msg["X-Amber-Approved-By"] = str(approved_by)
    if submittal_id:
        msg["X-Amber-Submittal-ID"] = str(submittal_id)
    msg["X-Amber-Chase-Round"] = str(int(chase_round or 1))
    msg.set_content(body, subtype="plain", charset="utf-8")

    tmp_path = fpath + ".tmp"
    with open(tmp_path, "wb") as f:
        f.write(bytes(msg))
        f.flush()
        os.fsync(f.fileno())
    _promote_temp_file(tmp_path, fpath)
    return eml_rel


def _sent_contains(action_id: int | None = None, idem: str | None = None, to: str = "", subject: str = "") -> bool:
    wd = config.work()
    path = os.path.join(wd, "sent.jsonl")
    if not os.path.exists(path):
        return False
    with open(path, encoding="utf-8", errors="replace") as f:
        for lineno, ln in enumerate(f, 1):
            if not ln.strip():
                continue
            try:
                rec = json.loads(ln)
            except json.JSONDecodeError as exc:
                logger.warning("Corrupt JSON line %d in %s: %s", lineno, path, exc)
                ingest.record_human_warning(wd, "outbox", f"Corrupt sent.jsonl line {lineno} ({exc}); inspect delivery log")
                continue
            if action_id is not None and rec.get("action_id") == action_id:
                return True
            if idem and rec.get("idem") == idem:
                return True
            if action_id is None and rec.get("to") == to and rec.get("subject") == subject:
                return True
    return False


def _append_sent_once(record: dict) -> bool:
    """Append to sent.jsonl idempotently keyed by action_id/idem so retries never duplicate."""
    if _sent_contains(
        action_id=record.get("action_id"),
        idem=record.get("idem"),
        to=record.get("to", ""),
        subject=record.get("subject", ""),
    ):
        return False
    path = os.path.join(config.work(), "sent.jsonl")
    with open(path, "a", encoding="utf-8") as f:
        f.write(json.dumps(record) + "\n")
        f.flush()
        os.fsync(f.fileno())
    return True


def deliver_outbox_action(act: dict) -> dict:
    """Execute or crash-reconcile a SQLite-persisted approved send_email outbox action."""
    ob = state.ensure_outbox_entry(act)
    aid = int(ob["action_id"])
    to = ob["recipient"]
    subject = ob["subject"]
    body = ob["body"]
    submittal_id = ob.get("submittal_id") or ""
    chase_round = int(ob.get("chase_round") or 1)
    eml_rel = ob["eml_file"]

    already_materialized = (ob.get("status") == "exported") or _sent_contains(action_id=aid, idem=ob.get("idem"))
    if not already_materialized:
        left = int(state.get_meta("fail:send_email", "0"))
        if left > 0:  # injected outage from the simulator
            state.set_meta("fail:send_email", left - 1)
            raise TransientToolError("mail gateway timeout")

    _write_outbox_eml_atomic(
        eml_rel,
        to=to,
        subject=subject,
        body=body,
        submittal_id=submittal_id,
        chase_round=chase_round,
        action_id=aid,
        sim_day=ob.get("sim_day"),
        approved_by=ob.get("approved_by") or "",
    )
    _append_sent_once({
        "action_id": aid,
        "idem": ob["idem"],
        "day": state.day(),
        "to": to,
        "subject": subject,
        "body": body,
        "submittal_id": submittal_id,
        "eml_file": eml_rel,
    })
    return {
        "data": {"sent": True, "to": to, "eml_file": eml_rel, "action_id": aid, "reconciled": bool(already_materialized)},
        "sources": [],
    }


@register("send_email", "SEND an email to a vendor. Irreversible: needs human approval first.",
          {"to": {"type": "string"}, "subject": {"type": "string"}, "body": {"type": "string"},
           "submittal_id": {"type": "string"}, "round": {"type": "integer", "description": "chase round number"},
           "reply_id": {"type": "string", "description": "optional vendor reply email id acknowledged"}},
          ["to", "subject", "body"], irreversible=True, side_effects=True,
          identity=lambda a: {
              "to": a.get("to"),
              "submittal_id": a.get("submittal_id", ""),
              "round": a.get("round", 1),
              **({"reply_id": a["reply_id"]} if a.get("reply_id") else {}),
              **({} if a.get("submittal_id") else {"subject": a.get("subject")}),
          })
def send_email(to, subject, body, submittal_id="", round=1, reply_id=""):
    # Direct standalone path (outside Agent._run); deterministic hash key prevents duplicate .eml writes.
    idem = state.idem_key("send_email", {"to": to, "submittal_id": submittal_id, "round": round, "subject": subject})
    if not _sent_contains(idem=idem, to=to, subject=subject):
        left = int(state.get_meta("fail:send_email", "0"))
        if left > 0:
            state.set_meta("fail:send_email", left - 1)
            raise TransientToolError("mail gateway timeout")
    eml_rel = f"outbox/direct_{idem[:12]}.eml"
    _write_outbox_eml_atomic(eml_rel, to=to, subject=subject, body=body, submittal_id=submittal_id, chase_round=round)
    _append_sent_once({"idem": idem, "day": state.day(), "to": to, "subject": subject,
                       "body": body, "submittal_id": submittal_id, "eml_file": eml_rel})
    return {"data": {"sent": True, "to": to, "eml_file": eml_rel}, "sources": []}


def _update_csv_rows_in_place(csv_path: str, sid: str, new_status: str, new_eta: str, new_notes: str) -> bool:
    if not os.path.exists(csv_path):
        return False
    with open(csv_path, encoding="utf-8", errors="replace", newline="") as f:
        raw_rows = list(csv.reader(f))
    if not raw_rows:
        return False
    headers = list(raw_rows[0])
    h_map, _, _ = ingest.map_headers(headers, "submittals")
    rev = {v: i for i, h in enumerate(headers) if (v := h_map.get(h))}
    sid_col = rev.get("submittal_id")
    if sid_col is None:
        return False
    for col in ("status", "eta", "notes"):
        if col not in rev:
            if (col == "eta" and not new_eta) or (col == "notes" and not new_notes):
                continue
            headers.append(col)
            rev[col] = len(headers) - 1
    body = []
    updated = False
    for row in raw_rows[1:]:
        vals = list(row)
        is_blank = not any(str(v or "").strip() for v in vals)
        if not is_blank and len(vals) < len(headers):
            vals.extend([""] * (len(headers) - len(vals)))
        if not is_blank and len(vals) > sid_col and vals[sid_col].strip() == sid:
            if "status" in rev:
                vals[rev["status"]] = new_status
            if new_eta and "eta" in rev:
                vals[rev["eta"]] = new_eta
            if new_notes and "notes" in rev:
                vals[rev["notes"]] = new_notes
            updated = True
        body.append(vals)
    if not updated:
        return False
    with open(csv_path, "w", encoding="utf-8", newline="") as f:
        w = csv.writer(f)
        w.writerow(headers)
        w.writerows(body)
    return True


@register("update_submittal_log", "Update a submittal row (status, eta, note). Previous values are logged so it can be undone.",
          {"submittal_id": {"type": "string"}, "status": {"type": "string"},
           "eta": {"type": "string", "description": "Firm YYYY-MM-DD date ONLY if explicitly stated by vendor; leave empty if no firm date"},
           "note": {"type": "string"}},
          ["submittal_id", "status"], side_effects=True)
def update_log(submittal_id, status, eta="", note=""):
    wd = config.work()
    sub_file = ingest.table_filename("submittals", wd)
    rows = read_table("submittals")
    for r in rows:
        if r["submittal_id"] == submittal_id:
            before = {k: r[k] for k in ("status", "eta", "notes")}
            new_notes = (r["notes"] + " | " if r["notes"] else "") + note if note else r["notes"]
            r["status"] = status
            if eta:
                r["eta"] = eta
            r["notes"] = new_notes
            csv_path = os.path.join(wd, "submittals.csv")
            if not _update_csv_rows_in_place(csv_path, submittal_id, r["status"], r["eta"], r["notes"]):
                write_table("submittals", rows)
                sub_file = "submittals.csv"
            return {"data": {"submittal_id": submittal_id, "before": before,
                             "after": {k: r[k] for k in ("status", "eta", "notes")}},
                    "sources": [f"{sub_file}:row {r['_row']}"]}
    raise ValueError(f"unknown submittal {submittal_id}")


@register("update_plan", "Record or update a step in the persistent multi-day job plan stored in SQLite.",
          {"step_key": {"type": "string"}, "title": {"type": "string"},
           "status": {"type": "string", "enum": list(state.PLAN_STATUSES)},
           "notes": {"type": "string"},
           "scope": {"type": "object",
                     "description": "Optional target scope if job is filtered to specific vendors, package_ids, submittal_ids, or po_ids; omit for project-wide jobs.",
                     "properties": {
                         "vendors": {"type": "array", "items": {"type": "string"}},
                         "package_ids": {"type": "array", "items": {"type": "string"}},
                         "submittal_ids": {"type": "array", "items": {"type": "string"}},
                         "po_ids": {"type": "array", "items": {"type": "string"}},
                         "quote_ids": {"type": "array", "items": {"type": "string"}},
                     }}},
          ["step_key", "title", "status"])
def update_plan_tool(step_key, title, status, notes="", scope=None):
    raise RuntimeError("update_plan must be executed via Agent.execute so job_id is bound")


def _run_async_coro(coro):
    import asyncio, concurrent.futures
    try:
        asyncio.get_running_loop()
    except RuntimeError:
        return asyncio.run(coro)
    with concurrent.futures.ThreadPoolExecutor(max_workers=1) as pool:
        return pool.submit(lambda: asyncio.run(coro)).result()


def _call_specialist_over_mcp(name: str, args: dict) -> dict:
    """Invoke a specialist tool via specialists_mcp.py over real MCP JSON-RPC stdio."""
    import sys
    from mcp import ClientSession, StdioServerParameters
    from mcp.client.stdio import stdio_client

    script_path = os.path.join(config.ROOT, "specialists_mcp.py")
    env = {**os.environ, "AMBER_WORK": config.work()}

    async def _invoke():
        params = StdioServerParameters(command=sys.executable, args=[script_path], env=env)
        async with stdio_client(params) as (read, write):
            async with ClientSession(read, write) as session:
                await session.initialize()
                res = await session.call_tool(name, dict(args or {}))
                return json.loads(res.content[0].text)

    return _run_async_coro(_invoke())


@register("call_specialist", "Call a deterministic specialist agent (use schedule_risk with input={} for ALL open submittals, or scope with submittal_ids/package_id; slack_days = float remaining, negative means late). Available: " + "; ".join(
    f"{k}(takes {v['takes']}, returns {v['returns']})" for k, v in SPECIALISTS.items()),
          {"name": {"type": "string", "enum": list(SPECIALISTS)},
           "input": {"type": "object",
                     "description": "Specialist input object (pass {} to schedule_risk to assess all open submittals)",
                     "properties": {
                         "submittal_ids": {"type": "array", "items": {"type": "string"}},
                         "package_id": {"type": "string"},
                         "quote_ids": {"type": "array", "items": {"type": "string"}},
                         "budget_usd": {"type": "integer"},
                         "use_working_days": {"type": "boolean"},
                     }}},
          ["name", "input"])
def call_specialist(name, input):
    if name not in SPECIALISTS:
        raise ValueError(f"unknown specialist {name!r}")
    use_mcp = os.environ.get("AMBER_SPECIALISTS_MCP", "").strip().lower() in ("1", "true", "yes")
    if use_mcp:
        out = _call_specialist_over_mcp(name, input or {})
        out["transport"] = "mcp-stdio"
    else:
        out = SPECIALISTS[name]["fn"](input)
    srcs = [s for it in out.get("items", []) + out.get("unmatched_deliveries", []) for s in it.get("sources", [])]
    return {"data": out, "sources": sorted(set(srcs))}


@register("verify_report", "Verify report citations, recomputed specialist numbers, confidence, and sources.",
          {"job_id": {"type": "integer"}, "as_of_day": {"type": "integer"}}, ["job_id"])
def verify_report_tool(job_id, as_of_day=0):
    raise RuntimeError("verify_report must be executed via Agent._verify_and_log")


@register(
    "chase_late_submittals",
    "Run the deterministic late-submittal chase workflow: inspects vendor inbox for firm ETAs and prompt "
    "injections, finds submittals >min_days_late late, applies the 3-round escalation ladder and 3-day cooldown, "
    "drafts follow-ups, and queues individual send_email actions in the human approval gate (never auto-sent). "
    "Use this when chasing overdue submittals.",
    {"min_days_late": {"type": "integer", "description": "Minimum days past due (default 7)"}},
)
def chase_late_submittals_tool(min_days_late=7):
    raise RuntimeError("chase_late_submittals must be executed via Agent._exec_chase_workflow")
