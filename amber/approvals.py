"""Interactive CLI approval screen and lightweight stdlib local approval web UI.
No bulk or auto-approval is ever permitted; every irreversible action requires an explicit human decision."""
import getpass
import html
import os
import socket
import sys
import urllib.parse
from http.server import BaseHTTPRequestHandler, HTTPServer
from . import config, state, specialists
from .agent import Agent
from .dataset import _slug, read_table


def approval_context(action: dict) -> dict:
    """Resolve recipient, subject, full body, sources, and confidence for a pending irreversible action."""
    args = action.get("args") or {}
    work_dir = config.work()
    sources = list(action.get("sources") or [])
    conf = None
    sid = args.get("submittal_id", "")
    to = args.get("to", "")
    lateness_status = None

    if sid and os.path.exists(os.path.join(work_dir, "submittals.csv")):
        for r in read_table("submittals"):
            if r["submittal_id"] == sid:
                src = f"submittals.csv:row {r['_row']}"
                if src not in sources:
                    sources.append(src)
                due = (r.get("due_date") or "").strip()
                st = (r.get("status") or "").strip()
                if due and st not in ("Received", "Approved"):
                    try:
                        if config.day_of(due) < state.day():
                            lateness_status = "certain (date-based)"
                    except Exception:
                        pass
                break
        sr = specialists.schedule_risk({"submittal_ids": [sid]})["items"]
        if sr:
            conf = sr[0].get("confidence")
            for s in sr[0].get("sources") or []:
                if s not in sources:
                    sources.append(s)

    if not sources and to and os.path.exists(os.path.join(work_dir, "quotes.csv")):
        for q in read_table("quotes"):
            if q.get("vendor_email") == to:
                sources.append(f"quotes.csv:row {q['_row']}")
                conf = 0.5 if q.get("witness_test_docs") == "Missing" else 0.55

    if not sources and to and os.path.exists(os.path.join(work_dir, "purchase_orders.csv")):
        dom = to.split("@")[-1].split(".")[0].lower()
        for po in read_table("purchase_orders"):
            if _slug(po["vendor"]) == dom:
                sources.append(f"purchase_orders.csv:row {po['_row']}")
                conf = 0.95

    if not sources:
        for a in state.list_actions(action["job_id"]):
            if a["status"] == "done" and a.get("sources"):
                sources.extend(a["sources"][:3])
                break
    if conf is None:
        conf = 0.65

    return {
        "action_id": action["id"],
        "job_id": action["job_id"],
        "tool": action["tool"],
        "recipient": to,
        "subject": args.get("subject", ""),
        "body": args.get("body", ""),
        "reason": action.get("reason", ""),
        "sources": list(dict.fromkeys(sources)),
        "lateness_status": lateness_status,
        "risk_confidence": conf,
        "confidence": conf,
    }


def format_pending_card(ctx: dict) -> str:
    """Format a pending irreversible action for terminal display."""
    from . import render
    return render.render_approval_card(ctx)


def default_approver() -> str:
    """Return default human reviewer identity from AMBER_APPROVER or OS user."""
    return os.environ.get("AMBER_APPROVER") or getpass.getuser() or "cli-pm"


def run_interactive_approvals(job_id: int | None = None, approver: str | None = None,
                              input_fn=input, output_fn=print) -> list[dict]:
    """Interactive CLI review loop: a=approve, r=reject (with comment), s=skip."""
    from . import render
    render.ensure_utf8_stdio()
    who = approver or default_approver()
    rows = state.pending(job_id)
    if not rows:
        output_fn("No pending approvals.")
        return []
    decisions = []
    ag = Agent()
    for p in rows:
        ctx = approval_context(p)
        output_fn(format_pending_card(ctx))
        choice = input_fn("Decision [a=approve, r=reject, s=skip]: ").strip().lower()
        if choice == "a":
            res = ag.decide(p["id"], True, who=who, comment="approved via cli")
            output_fn(f"-> Approved #{p['id']} by {who}: status={res.get('status')}")
            decisions.append({"action_id": p["id"], "decision": "approved", "who": who, "result": res})
        elif choice == "r":
            comment = input_fn("Rejection comment: ").strip() or "rejected via cli"
            res = ag.decide(p["id"], False, who=who, comment=comment)
            output_fn(f"-> Rejected #{p['id']} by {who}: comment={comment!r}")
            decisions.append({"action_id": p["id"], "decision": "rejected", "who": who, "comment": comment, "result": res})
        else:
            output_fn(f"-> Skipped #{p['id']} (remains pending_approval)")
            decisions.append({"action_id": p["id"], "decision": "skipped", "who": who})
    return decisions


def make_approval_handler(approver: str | None = None):
    """Build a stdlib BaseHTTPRequestHandler class for local single-action human approvals."""
    who = approver or default_approver()

    class ApprovalHandler(BaseHTTPRequestHandler):
        def log_message(self, format, *args):
            return

        def do_GET(self):
            state.init()
            cards = []
            for p in state.pending():
                c = approval_context(p)
                srcs = html.escape(", ".join(c["sources"]) or "(none)")
                cards.append(
                    f"<div class='card'>"
                    f"<h3>Action #{c['action_id']} (Job #{c['job_id']}) &mdash; {html.escape(c['tool'])}</h3>"
                    f"<p><b>To:</b> {html.escape(c['recipient'])}<br>"
                    f"<b>Subject:</b> {html.escape(c['subject'])}<br>"
                    f"<b>Reason:</b> {html.escape(c['reason'])}<br>"
                    + (f"<b>Late:</b> {html.escape(c['lateness_status'])} | " if c.get("lateness_status") else "")
                    + f"<b>Risk conf:</b> {c['confidence']} | <b>Sources:</b> {srcs}</p>"
                    f"<pre>{html.escape(c['body'])}</pre>"
                    f"<form method='post' action='/decide'>"
                    f"<input type='hidden' name='action_id' value='{c['action_id']}'>"
                    f"<input type='text' name='comment' placeholder='Optional approval/rejection comment' style='width:60%;padding:6px'>"
                    f" <button type='submit' name='decision' value='approve' style='background:#059669;color:#fff;padding:6px 12px;border:0'>Approve &amp; Send</button>"
                    f" <button type='submit' name='decision' value='reject' style='background:#dc2626;color:#fff;padding:6px 12px;border:0'>Reject</button>"
                    f"</form></div>"
                )
            body_html = "".join(cards) if cards else "<p>No pending approvals.</p>"
            page = (
                "<!doctype html><html><head><meta charset='utf-8'><title>Amber Approvals</title>"
                "<style>body{font-family:system-ui,sans-serif;max-width:900px;margin:24px auto;background:#f8fafc;color:#0f172a}"
                ".card{background:#fff;border:1px solid #cbd5e1;border-radius:8px;padding:16px;margin-bottom:16px}"
                "pre{background:#f1f5f9;padding:10px;border-radius:6px;white-space:pre-wrap}</style></head>"
                f"<body><h1>Amber Computer &mdash; Human Approval Gate</h1><p>Reviewer: <b>{html.escape(who)}</b></p>{body_html}</body></html>"
            ).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(page)))
            self.end_headers()
            self.wfile.write(page)

        def do_POST(self):
            state.init()
            length = int(self.headers.get("Content-Length", "0"))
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

    return ApprovalHandler


class _ApprovalsHTTPServer(HTTPServer):
    allow_reuse_address = os.name != "nt"

    def server_bind(self):
        if os.name == "nt" and hasattr(socket, "SO_EXCLUSIVEADDRUSE"):
            self.socket.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        super().server_bind()


def serve_approvals_ui(host: str = "127.0.0.1", port: int = 8765, approver: str | None = None):
    """Run lightweight local stdlib approval web server."""
    try:
        srv = _ApprovalsHTTPServer((host, port), make_approval_handler(approver))
    except OSError as exc:
        print(f"Port {port} busy; try --port {port + 1}", file=sys.stderr)
        raise SystemExit(1) from exc
    print(f"Amber approval UI running at http://{host}:{port} (Ctrl+C to stop)")
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        srv.server_close()
