"""Tool registry. `irreversible` tools need human approval. `side_effects` tools are de-duplicated."""
import csv, json, os, datetime as dt
from dataclasses import dataclass
from typing import Callable
from . import config, ingest, state, security, replies
from .dataset import read_table, write_table
from .specialists import SPECIALISTS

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


@register("read_table", "Read a project table: submittals, schedule, purchase_orders, deliveries, specs or quotes. "
          "Note: schedule.csv 'float_days' is baseline activity float, NOT slack_days—call call_specialist('schedule_risk') for slack_days.",
          {"table": {"type": "string", "enum": TABLES}}, ["table"])
def read_table_tool(table):
    rows = read_table(table)
    fname = ingest.table_filename(table, config.work())
    return {"data": {"rows": rows}, "sources": [f"{fname}:row {r['_row']}" for r in rows]}


@register("search_records", "Search across all project tables and inbox emails for a keyword or ID (case-insensitive).",
          {"query": {"type": "string"}}, ["query"])
def search_records(query):
    q = (query or "").strip().lower()
    hits, srcs = [], []
    wd = config.work()
    for t in TABLES:
        if not ingest.has_table(t, wd):
            continue
        fname = ingest.table_filename(t, wd)
        for r in read_table(t):
            if any(q in str(v).lower() for k, v in r.items() if k != "_row"):
                src = f"{fname}:row {r['_row']}"
                hits.append({"table": t, "source": src, "row": {k: v for k, v in r.items() if k != "_row"}})
                srcs.append(src)
    inbox_path = os.path.join(config.work(), "inbox.jsonl")
    if os.path.exists(inbox_path):
        for line in open(inbox_path):
            if line.strip():
                e = json.loads(line)
                if e["day"] <= state.day() and q in json.dumps(e).lower():
                    src = f"inbox.jsonl:{e['id']}"
                    hits.append({"table": "inbox", "source": src, "row": e})
                    srcs.append(src)
    return {"data": {"query": query, "count": len(hits), "matches": hits[:30]}, "sources": srcs[:30]}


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
        hits = security.detect_prompt_injection(f"{e.get('subject', '')}\n{e.get('body', '')}")
        if hits:
            item["injection_warnings"] = hits
            alerts.append({"email_id": e["id"], "submittal_id": e.get("submittal_id", ""), "matches": hits})
        item["parsed"] = replies.parse_reply(
            subject=e.get("subject", ""),
            body=e.get("body", ""),
            email_date=e.get("date"),
            email_day=e.get("day", 0),
            sender=e.get("from", ""),
            expected_vendor_email=expected_emails.get(e.get("submittal_id", ""), ""),
        )
        safe_emails.append(item)
    return {
        "data": {"emails": safe_emails, "injection_alerts": alerts},
        "sources": [f"inbox.jsonl:{e['id']}" for e in safe_emails],
    }


@register("draft_email", "Save local scratch draft text only (does NOT enter the human approval gate). Whenever the user asks to draft/prepare emails 'pending my approval' or 'for approval', call send_email instead.",
          {"to": {"type": "string"}, "subject": {"type": "string"}, "body": {"type": "string"}},
          ["to", "subject", "body"], side_effects=True)
def draft_email(to, subject, body):
    _append("drafts.jsonl", {"day": state.day(), "to": to, "subject": subject, "body": body})
    return {"data": {"drafted": True}, "sources": []}


@register("send_email", "SEND an email to a vendor. Irreversible: needs human approval first.",
          {"to": {"type": "string"}, "subject": {"type": "string"}, "body": {"type": "string"},
           "submittal_id": {"type": "string"}, "round": {"type": "integer", "description": "chase round number"}},
          ["to", "subject", "body"], irreversible=True, side_effects=True,
          identity=lambda a: {"to": a.get("to"), "submittal_id": a.get("submittal_id", ""), "round": a.get("round", 1),
                              **({} if a.get("submittal_id") else {"subject": a.get("subject")})})
def send_email(to, subject, body, submittal_id="", round=1):
    left = int(state.get_meta("fail:send_email", "0"))
    if left > 0:  # injected outage from the simulator
        state.set_meta("fail:send_email", left - 1)
        raise TransientToolError("mail gateway timeout")
    _append("sent.jsonl", {"day": state.day(), "to": to, "subject": subject, "body": body, "submittal_id": submittal_id})
    return {"data": {"sent": True, "to": to}, "sources": []}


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
