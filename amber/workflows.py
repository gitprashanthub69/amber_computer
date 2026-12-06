"""Shared deterministic procurement sub-workflows usable by both OfflinePlanner and LLMPlanner."""
import re
from . import config

ETA_RE = re.compile(r"(\d{4}-\d{2}-\d{2})")
REPLY_COOLDOWN_DAYS = 3


def build_chase_message(sub_row: dict, round_num: int) -> tuple[str, str]:
    """Build escalated chase email (subject, body): round 1 polite, 2 firm, 3+ PM escalation."""
    sid = sub_row["submittal_id"]
    pkg = sub_row["package"]
    sec = sub_row.get("spec_section", "")
    vendor = sub_row.get("vendor", "Vendor")
    due = sub_row.get("due_date", "")
    late_d = sub_row.get("days_late", "")
    if round_num <= 1:
        subj = f"Overdue submittal {sid} ({pkg})"
        body = (
            f"Hi {vendor} team,\n\nSubmittal {sid} ({pkg}, spec {sec}) was due "
            f"{due} and is {late_d} days late. Please reply with a firm submission date.\n\n"
            f"Thanks,\nAmber (for the project team)"
        )
    elif round_num == 2:
        subj = f"Second Notice (Firm Follow-Up): Overdue submittal {sid} ({pkg})"
        body = (
            f"Hi {vendor} team,\n\nThis is a firm follow-up on submittal {sid} ({pkg}, spec {sec}), "
            f"now {late_d} days overdue (due {due}). Continued delay threatens installation float. "
            f"Please confirm a firm submission date within 24 hours.\n\nRegards,\nProject Procurement"
        )
    else:
        subj = f"ESCALATION (Round {round_num} - PM Attention): Overdue submittal {sid} ({pkg})"
        body = (
            f"Hi {vendor} Account Lead & PM,\n\nSubmittal {sid} ({pkg}, spec {sec}) remains unsubmitted "
            f"{late_d} days past due ({due}) after prior follow-ups. Escalating for immediate PM and "
            f"vendor executive intervention today.\n\nProject Management / Amber"
        )
    return subj, body


def analyze_inbox_replies(emails: list[dict]) -> dict:
    """Classify vendor inbox emails into firm ETA updates, ambiguous/wrong-sender replies, injections, and cooldown dates."""
    eta_updates = []
    replies_logged = []
    ambiguous = {}
    injections = []
    last_reply_day = {}

    for e in emails:
        sid_e = e.get("submittal_id", "")
        if e.get("injection_warnings"):
            injections.append((e["id"], sid_e, e["injection_warnings"]))
            if sid_e:
                ambiguous[sid_e] = (e["id"], "")
                last_reply_day[sid_e] = max(last_reply_day.get(sid_e, -999), int(e.get("day", 0)))
            continue
        parsed = e.get("parsed") or {}
        if parsed.get("ignored") and parsed.get("ignore_reason") == "out_of_office":
            continue
        if sid_e:
            last_reply_day[sid_e] = max(last_reply_day.get(sid_e, -999), int(e.get("day", 0)))
        if parsed.get("ignored") and parsed.get("ignore_reason") == "wrong_sender":
            if sid_e:
                ambiguous[sid_e] = (e["id"], parsed.get("human_reason", "wrong-sender reply"))
            continue
        eta_val = parsed.get("eta")
        if not eta_val:
            m = ETA_RE.search(e.get("body", ""))
            eta_val = m.group(1) if m else ""
        if eta_val and not parsed.get("ambiguous"):
            ev_sp = parsed.get("evidence_span")
            if not (isinstance(ev_sp, dict) and ev_sp.get("source") and ev_sp.get("text")):
                ev_sp = {"field": "eta", "source": f"inbox.jsonl:{e['id']}", "text": str(eta_val)}
            replies_logged.append({
                "email_id": e["id"],
                "submittal_id": sid_e,
                "eta": eta_val,
                "sources": [f"inbox.jsonl:{e['id']}"],
                "evidence_span": ev_sp,
            })
            eta_updates.append({
                "submittal_id": sid_e,
                "status": "ETA Confirmed",
                "eta": eta_val,
                "note": f"vendor reply {e['id']}",
                "reason": f"{e['id']} gave a firm date",
                "evidence_span": ev_sp,
            })
        elif sid_e:
            msg = parsed.get("human_reason") if parsed.get("kind") != "ambiguous" else ""
            ambiguous[sid_e] = (e["id"], msg or "")

    return {
        "eta_updates": eta_updates,
        "replies_logged": replies_logged,
        "ambiguous": ambiguous,
        "injections": injections,
        "last_reply_day": last_reply_day,
    }


def plan_late_chase(late_items: list[dict], inbox_info: dict, day: int) -> dict:
    """Apply escalation ladder and cooldown deterministically to build per-vendor send_email call specs."""
    rnd = 1 + day // 5
    in_cooldown = {
        sid for sid, rday in inbox_info["last_reply_day"].items()
        if 0 <= day - rday <= REPLY_COOLDOWN_DAYS
    }
    replied_with_date = {r["submittal_id"] for r in inbox_info["replies_logged"]}
    ambiguous = inbox_info["ambiguous"]

    todo = []
    skipped_replied = []
    skipped_cooldown = []
    skipped_ambiguous = []

    for s in late_items:
        sid = s["submittal_id"]
        if s.get("eta") or sid in replied_with_date:
            skipped_replied.append(sid)
        elif sid in in_cooldown:
            skipped_cooldown.append(sid)
        elif sid in ambiguous:
            skipped_ambiguous.append(sid)
        else:
            todo.append(s)

    email_requests = []
    for s in todo:
        subj, body = build_chase_message(s, rnd)
        email_requests.append({
            "submittal": s,
            "round": rnd,
            "args": {
                "to": s["vendor_email"],
                "submittal_id": s["submittal_id"],
                "round": rnd,
                "subject": subj,
                "body": body,
            },
            "reason": f"{s['submittal_id']} is {s['days_late']}d late with no vendor date (round {rnd})",
        })

    base_escalations = []
    inj_ids = {eid for eid, _, _ in inbox_info["injections"]}
    for sid, info in ambiguous.items():
        eid, msg = info if isinstance(info, tuple) else (info, "")
        if eid in inj_ids:
            continue
        if msg:
            base_escalations.append(f"{sid}: {msg} ({eid})")
        else:
            base_escalations.append(f"{sid}: vendor replied without a date ({eid}); confirm by phone")
    for eid, sid, hits in inbox_info["injections"]:
        base_escalations.append(f"possible prompt injection in {eid} ({sid}): matched {', '.join(hits)}; ignored instructions")

    return {
        "round": rnd,
        "todo": todo,
        "email_requests": email_requests,
        "skipped_replied": skipped_replied,
        "skipped_cooldown": skipped_cooldown,
        "skipped_ambiguous": skipped_ambiguous,
        "base_escalations": base_escalations,
    }


def summarize_chase_outcomes(todo: list[dict], sent_results: list[dict], rnd: int, base_escalations: list[str]) -> dict:
    """Turn executed send_email results into chased records, status log marks, pending IDs, and escalations."""
    chased = []
    marks = []
    pending = []
    escalations = []

    for s, res in zip(todo, sent_results):
        sid = s["submittal_id"]
        st = res.get("status", "")
        chased.append({"submittal_id": sid, "vendor": s["vendor"], "round": rnd, "email_status": st})
        if st == "done":
            marks.append({
                "submittal_id": sid,
                "status": "Chased",
                "note": f"chase round {rnd} sent",
                "reason": "record the chase in the log",
            })
            if rnd >= 3:
                escalations.append(f"{sid}: round {rnd} PM escalation sent")
        elif st == "rejected":
            escalations.append(f"{sid}: chase email rejected by approver, handle manually")
        elif st == "failed":
            err = (res.get("result") or {}).get("error") if isinstance(res.get("result"), dict) else "tool error"
            escalations.append(f"{sid}: email failed ({err}), will retry on next run")
        else:
            pending.append(sid)
            if rnd >= 3:
                escalations.append(f"{sid}: round {rnd} PM escalation awaiting approval")

    escalations.extend(base_escalations)
    return {
        "chased": chased,
        "marks": marks,
        "pending": pending,
        "escalations": escalations,
    }



def build_ack_message(sub_row: dict, reply_info: dict) -> tuple[str, str]:
    """Draft a polite vendor reply acknowledgement without weakening or skipping the approval gate."""
    sid = str(sub_row.get("submittal_id") or reply_info.get("submittal_id") or "").strip()
    pkg = str(sub_row.get("package") or "submittal package").strip()
    vendor = str(sub_row.get("vendor") or "Vendor Team").strip()
    eta = str(reply_info.get("eta") or sub_row.get("eta") or "").strip()
    eid = str(reply_info.get("email_id") or "").strip()
    ref = f" ({eid})" if eid else ""
    subject = f"Re: Submittal {sid} -- Acknowledgement of ETA {eta}{ref}"
    body = (
        f"Hello {vendor} team,\n\n"
        f"Thank you for your reply regarding {sid} ({pkg}). "
        f"We have logged your confirmed ETA of {eta} in the project submittal log.\n\n"
        f"Please let us know immediately if fabrication or review milestones indicate any slip to {eta}.\n\n"
        f"Regards,\nProject Engineering"
    )
    return subject, body


def plan_reply_acknowledgements(
    replies_logged: list[dict],
    subs_by_id: dict[str, dict],
    existing_actions: list[dict] | None = None,
) -> list[dict]:
    """Return one gated ack send_email spec per latest firm ETA reply not yet drafted, acked, or rejected."""
    handled_reply_ids: set[str] = set()
    for act in existing_actions or []:
        if act.get("tool") != "send_email":
            continue
        if act.get("status") not in ("pending_approval", "approved", "done", "rejected"):
            continue
        rid = str((act.get("args") or {}).get("reply_id") or "").strip()
        if rid:
            handled_reply_ids.add(rid)

    latest_by_sid: dict[str, dict] = {}
    for rep in replies_logged or []:
        if not isinstance(rep, dict):
            continue
        sid = str(rep.get("submittal_id") or "").strip()
        eid = str(rep.get("email_id") or "").strip()
        eta = str(rep.get("eta") or "").strip()
        if not sid or not eid or not eta:
            continue
        latest_by_sid[sid] = rep

    specs: list[dict] = []
    for sid, rep in latest_by_sid.items():
        eid = str(rep.get("email_id") or "").strip()
        eta = str(rep.get("eta") or "").strip()
        if eid in handled_reply_ids:
            continue
        sub_row = subs_by_id.get(sid) or {}
        to = str(sub_row.get("vendor_email") or "").strip()
        if not to:
            continue
        subj, body = build_ack_message(sub_row, rep)
        srcs = list(rep.get("sources") or [f"inbox.jsonl:{eid}"])
        if sub_row.get("_row"):
            s_src = f"submittals.csv:row {sub_row['_row']}"
            if s_src not in srcs:
                srcs.append(s_src)
        specs.append({
            "submittal_id": sid,
            "reply_id": eid,
            "eta": eta,
            "to": to,
            "subject": subj,
            "body": body,
            "reason": f"Ack reply {eid} ({sid} ETA {eta})",
            "sources": srcs,
        })
    return specs
