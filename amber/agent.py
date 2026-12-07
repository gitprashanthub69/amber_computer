"""Agent loop: plan -> execute (guarded) -> observe -> verify -> repeat. State lives in SQLite, so any run can resume."""
import csv
import json
import logging
import os
import re
import sqlite3
import xml.etree.ElementTree as ET
import zipfile
from . import config, state, verifier, diff, ingest, workflows, tools, scope as scope_mod
from .dataset import read_table
from .tools import TOOLS, TransientToolError
from .planner import LLMPlanner, OfflinePlanner

logger = logging.getLogger(__name__)


_SOURCE_COVERAGE_RULES = (
    {
        "source": "submittals_schedule",
        "patterns": (r"\bsubmittals?\b", r"\bschedules?\b", r"\bfloat\b", r"\bslack\b"),
        "required_files": ("submittals", "schedule"),
        "satisfied_by_tools": (),
        "satisfied_by_specialists": ("schedule_risk",),
        "run_tool": "call_specialist",
        "specialist": "schedule_risk",
    },
    {
        "source": "specs",
        "patterns": (r"\bspecs?\b", r"\bspecifications?\b", r"\bcompliance\b", r"\bdeviations?\b"),
        "required_files": ("specs", "quotes"),
        "satisfied_by_tools": (),
        "satisfied_by_specialists": ("spec_compliance",),
        "run_tool": "call_specialist",
        "specialist": "spec_compliance",
    },
    {
        "source": "quotes",
        "patterns": (r"\bquotes?\b", r"\bbids?\b", r"\bpricing\b"),
        "required_files": ("quotes",),
        "satisfied_by_tools": (),
        "satisfied_by_specialists": ("bid_and_lead_time",),
        "run_tool": "call_specialist",
        "specialist": "bid_and_lead_time",
    },
    {
        "source": "purchase_orders_deliveries",
        "patterns": (
            r"\bpurchase orders?\b", r"\bpos?\b", r"\bdeliver(?:y|ies)\b",
            r"\bshortages?\b", r"\bshortfalls?\b", r"\bbackorder\w*\b",
            r"\bundelivered\b", r"\bpartial\s+deliver", r"\breceiv(?:ing|ed)\b",
            r"\bpacking\s+slips?\b",
        ),
        "required_files": ("purchase_orders", "deliveries"),
        "satisfied_by_tools": (),
        "satisfied_by_specialists": ("delivery_shortfall",),
        "run_tool": "call_specialist",
        "specialist": "delivery_shortfall",
    },
    {
        "source": "inbox",
        "patterns": (r"\binbox\b", r"\bemails?\b", r"\bmailbox\b", r"\breplies\b"),
        "required_files": ("inbox.jsonl",),
        "satisfied_by_tools": ("read_inbox", "chase_late_submittals"),
        "satisfied_by_specialists": (),
        "run_tool": "read_inbox",
        "specialist": None,
    },
)


def _has_nonempty_data(stem: str, work_dir: str) -> bool:
    if stem == "inbox.jsonl":
        p = os.path.join(work_dir, "inbox.jsonl")
        return os.path.exists(p) and os.path.getsize(p) > 0
    if ingest.has_table(stem, work_dir):
        try:
            return len(read_table(stem)) > 0
        except (OSError, ValueError, TypeError, csv.Error, zipfile.BadZipFile, ET.ParseError, json.JSONDecodeError) as exc:
            logger.warning("Failed reading table %s in %s: %s", stem, work_dir, exc)
            ingest.record_human_warning(work_dir, f"table:{stem}", f"Failed reading {stem}: {type(exc).__name__}: {exc}")
            return False
    return False


class SimulatedCrash(Exception):
    """Injected crash used to demonstrate restart-safe resumption from SQLite state."""
    pass


def make_planner(kind: str = "auto"):
    """Instantiate LLMPlanner (for configured provider) or OfflinePlanner fallback."""
    if kind == "auto":
        prov = config.resolve_provider()
        return LLMPlanner(provider=prov) if prov else OfflinePlanner()
    if kind == "llm":
        return LLMPlanner(provider=config.resolve_provider() or "anthropic")
    return OfflinePlanner()


class Agent:
    """Long-horizon procurement agent with idempotent side effects, human approval gate, and verification."""

    def __init__(self, planner_factory=make_planner, crash_after=None, max_steps=30):
        self.factory, self.crash_after, self.max_steps = planner_factory, crash_after, max_steps
        self.planner = None

    # ---- jobs
    def start_job(self, goal):
        state.init()
        p = self.factory()
        return state.create_job(goal, p.name)

    def digest(self, job_id):
        """Build a lossless, structured resume summary from SQLite state (plan, actions, comments, prior report)."""
        parts = []
        plan = state.get_plan(job_id)
        if plan:
            parts.append("Saved plan steps:")
            for s in plan:
                note = f" ({s['notes']})" if s["notes"] else ""
                parts.append(f"  - {s['step_key']} [{s['status']}]: {s['title']}{note}")
        rows = state.list_actions(job_id)
        if rows:
            kept = [a for a in rows if a["tool"] not in ("read_inbox", "read_table", "search_records", "verify_report", "security_sweep", "read_document", "list_documents")]
            tail_reads = [a for a in rows[-8:] if a["tool"] in ("read_inbox", "read_table", "search_records", "read_document", "list_documents")]
            shown = sorted({a["id"]: a for a in (kept[-30:] + tail_reads)}.values(), key=lambda x: x["id"])
            parts.append(f"Saved actions ({len(rows)} total; showing {len(shown)} key/recent):")
            for a in shown:
                line = f"  #{a['id']} day{a['sim_day']} {a['tool']} {json.dumps(a['args'])[:140]} -> {a['status']}"
                if a["approved_by"] or a["comment"]:
                    line += f" [decision by {a['approved_by']}: {a['comment']}]"
                if a["notes"]:
                    line += f" [notes: {a['notes'].strip()}]"
                res = a.get("result")
                if isinstance(res, dict):
                    if a["tool"] == "list_late_submittals" and isinstance(res.get("items"), list):
                        ids = [it.get("submittal_id") for it in res["items"]]
                        line += f" [late_ids: {ids}]"
                    elif a["tool"] == "read_inbox" and isinstance(res.get("emails"), list):
                        ems = [(e.get("id"), e.get("submittal_id")) for e in res["emails"]]
                        line += f" [emails: {ems}]"
                    elif a["tool"] == "read_document" and isinstance(res.get("returned_pages"), list):
                        line += f" [doc={res.get('filename')} pages={res.get('returned_pages')}]"
                    elif a["tool"] == "call_specialist" and isinstance(res.get("items"), list):
                        line += f" [items: {len(res['items'])}]"
                    elif a["tool"] == "chase_late_submittals" and isinstance(res, dict):
                        line += f" [late={res.get('late_submittals')}, chased={len(res.get('chased') or [])}, pending={len(res.get('awaiting_approval') or [])}]"
                parts.append(line)
        job = state.get_job(job_id)
        if job and job.get("report"):
            rep = job["report"]
            parts.append(f"Prior report (day {rep.get('as_of_day')}): {rep.get('summary', '')}")
            if rep.get("needs_human"):
                parts.append("Prior needs_human: " + "; ".join(str(x) for x in rep["needs_human"][:6]))
        return "\n".join(parts)

    def _retry_failed_actions(self, job_id):
        """Automatically recover approved incomplete outbox actions or transient failures on resume."""
        queued_aids = {
            int(ob["action_id"])
            for ob in state.list_outbox(job_id)
            if ob.get("status") == "queued"
        }
        for a in state.list_actions(job_id):
            if a["status"] not in ("failed", "approved") and int(a["id"]) not in queued_aids:
                continue
            spec = TOOLS.get(a["tool"])
            if spec and (not spec.irreversible or a["approved"]):
                tag = "auto-retried" if a["status"] == "failed" else "reconciled incomplete outbox"
                state.add_note(a["id"], f"{tag} on day {state.day()} resume")
                self._run(a, spec)

    def run(self, job_id):
        state.update_job(job_id, status="running")
        self._retry_failed_actions(job_id)
        job = state.get_job(job_id)
        prev_report = job.get("report")
        snap_raw = state.get_meta(f"last_run:{job_id}")
        snap = json.loads(snap_raw) if snap_raw else {}
        self.planner = self.factory()
        self.planner.start(job["goal"], self.digest(job_id), state.day())
        report, executed = None, 0

        def _bump():
            nonlocal executed
            executed += 1
            if self.crash_after and executed >= self.crash_after:
                raise SimulatedCrash(f"simulated crash after {executed} actions")

        try:
            for _ in range(self.max_steps):
                kind, payload = self.planner.next()
                if kind == "finish":
                    report = payload
                    break
                results = []
                for c in payload:
                    if c["name"] == "chase_late_submittals":
                        r = self._exec_chase_workflow(job_id, c, check_crash=_bump)
                    else:
                        r = self.execute(job_id, c)
                        if not r.get("duplicate"):
                            _bump()
                    results.append(r)
                self.planner.observe(results)
        finally:
            self._save_job_usage(job_id)
        report = report or {"summary": "step limit reached", "needs_human": ["job did not finish"]}
        self._ensure_source_coverage(job_id, job, report)
        self._run_security_sweep(job_id)
        final = self._build_final_report(job_id, job, report)
        self._verify_and_log(job_id, final)
        all_actions = state.list_actions(job_id)
        final["changes_since_last_run"] = diff.compute_report_diff(
            prev_report,
            final,
            all_actions,
            prev_max_action_id=int(snap.get("max_action_id", 0)),
            prev_etas=snap.get("etas"),
        )
        curr_etas = diff._eta_map(final, all_actions, None)
        max_aid = max((a["id"] for a in all_actions), default=0)
        state.set_meta(f"last_run:{job_id}", json.dumps({"max_action_id": max_aid, "etas": curr_etas}))
        pend = final["pending_approvals"]
        state.update_job(job_id, status="waiting_approval" if pend else "done", report=final)
        return final

    def _run_security_sweep(self, job_id):
        """Deterministically scan all visible inbox messages and attached/workspace documents before final report build."""
        cur_day = state.day()
        wd = config.work()
        fp = tools.security_sweep_fingerprint(cur_day, wd)
        self.execute(
            job_id,
            {"name": "security_sweep", "args": {"as_of_day": cur_day, "digest": fp}, "reason": "security sweep"},
        )

    def _verify_and_log(self, job_id, final):
        """Run deterministic verifier on the final report and log the run in SQLite actions."""
        res = verifier.verify_report(final)
        act, _ = state.new_action(
            job_id,
            "verify_report",
            {"job_id": job_id, "as_of_day": final.get("as_of_day", state.day())},
            "verify citations, recomputed specialist numbers, and confidence/source completeness",
            key_args=None,
        )
        state.update_action(act["id"], status="done", result=res["verification"], sources=res["valid_sources"])
        final["action_counts"]["done"] = final["action_counts"].get("done", 0) + 1

    def _save_job_usage(self, job_id):
        u = getattr(self.planner, "usage", None)
        if not isinstance(u, dict) or not u.get("calls"):
            return
        raw = state.get_meta(f"usage:{job_id}")
        acc = json.loads(raw) if raw else {"provider": u.get("provider"), "model": u.get("model"),
                                           "calls": 0, "input_tokens": 0, "output_tokens": 0,
                                           "estimated_cost_usd": 0.0, "wall_seconds": 0.0}
        acc["provider"] = u.get("provider")
        acc["model"] = u.get("model")
        acc["calls"] += u.get("calls", 0)
        acc["input_tokens"] += u.get("input_tokens", 0)
        acc["output_tokens"] += u.get("output_tokens", 0)
        acc["wall_seconds"] = round(acc["wall_seconds"] + u.get("wall_seconds", 0.0), 3)
        acc["estimated_cost_usd"] = round(acc["estimated_cost_usd"] + u.get("estimated_cost_usd", 0.0), 6)
        state.set_meta(f"usage:{job_id}", json.dumps(acc))

    def _resolve_job_scope(self, job_id, job, report, idx):
        raw_scope = report.get("scope") if isinstance(report.get("scope"), dict) else None
        if raw_scope is None or not scope_mod.is_scoped(raw_scope):
            meta_scope = state.get_meta(f"scope:{job_id}")
            if meta_scope:
                try:
                    raw_scope = json.loads(meta_scope)
                except json.JSONDecodeError as exc:
                    logger.warning("Corrupt scope metadata for job %s: %s", job_id, exc)
                    ingest.record_human_warning(config.work(), "scope", f"Corrupt saved scope metadata for job {job_id}: {exc}")
                    raw_scope = None
        job_scope = scope_mod.normalize_scope(raw_scope, idx)
        if not scope_mod.is_scoped(job_scope):
            job_scope = scope_mod.extract_scope_from_goal(job.get("goal", ""), idx)
        return job_scope

    def _ensure_source_coverage(self, job_id, job, report):
        """Compare data sources named/implied in the goal against completed tools and run missing specialists."""
        goal_low = (job.get("goal") or "").lower()
        if not goal_low:
            return
        wd = config.work()
        idx = scope_mod.build_entity_index(wd)
        job_scope = self._resolve_job_scope(job_id, job, report, idx)
        scoped = scope_mod.is_scoped(job_scope)

        actions = state.list_actions(job_id)
        done_tools = {a["tool"] for a in actions if a["status"] == "done"}
        done_specialists = {
            (a.get("args") or {}).get("name")
            for a in actions
            if a["status"] == "done" and a["tool"] == "call_specialist"
        }

        for rule in _SOURCE_COVERAGE_RULES:
            force_shortfall = (
                rule.get("specialist") == "delivery_shortfall"
                and bool(report.get("shortages"))
                and "delivery_shortfall" not in done_specialists
            )
            if not force_shortfall and not any(re.search(pat, goal_low) for pat in rule["patterns"]):
                continue
            if not all(_has_nonempty_data(req, wd) for req in rule["required_files"]):
                continue
            if any(t in done_tools for t in rule["satisfied_by_tools"]):
                continue
            if any(sp in done_specialists for sp in rule["satisfied_by_specialists"]):
                continue

            sp_name = rule.get("specialist")
            if rule["run_tool"] == "read_inbox":
                self.execute(job_id, {"name": "read_inbox", "args": {}, "reason": "coverage check"})
                done_tools.add("read_inbox")
                continue

            if sp_name == "schedule_risk":
                if scoped:
                    sids = sorted({
                        sid for sid in list(idx["sub_vendor"].keys()) + list(job_scope.get("submittal_ids") or [])
                        if scope_mod.item_in_scope({"submittal_id": sid}, job_scope, idx)
                    })
                    if not sids:
                        continue
                    sp_input = {"submittal_ids": sids}
                else:
                    sp_input = {}
            elif sp_name in ("spec_compliance", "bid_and_lead_time"):
                if scoped:
                    qids = sorted({
                        qid for qid in list(idx["quote_vendor"].keys()) + list(job_scope.get("quote_ids") or [])
                        if scope_mod.item_in_scope({"quote_id": qid}, job_scope, idx)
                    })
                    if not qids:
                        continue
                    pkgs = sorted({idx["quote_pkg"][q] for q in qids if q in idx["quote_pkg"]})
                    if sp_name == "spec_compliance":
                        sp_input = {"package_id": pkgs[0] if len(pkgs) == 1 else "", "quote_ids": qids}
                    else:
                        sp_input = {"package_id": pkgs[0] if len(pkgs) == 1 else ""}
                else:
                    sp_input = {"package_id": ""}
            elif sp_name == "delivery_shortfall":
                if scoped and (job_scope.get("vendors") or job_scope.get("po_ids")):
                    pos = [
                        po for po in list(idx["po_vendor"].keys()) + list(job_scope.get("po_ids") or [])
                        if scope_mod.item_in_scope({"po_id": po}, job_scope, idx)
                    ]
                    if not pos:
                        continue
                sp_input = {}
            else:
                sp_input = {}

            self.execute(
                job_id,
                {"name": "call_specialist", "args": {"name": sp_name, "input": sp_input}, "reason": "coverage check"},
            )
            done_specialists.add(sp_name)

    def _build_final_report(self, job_id, job, report):
        actions = state.list_actions(job_id)
        pend = state.pending(job_id)
        counts = {}
        emails_sent_job = 0
        for a in actions:
            counts[a["status"]] = counts.get(a["status"], 0) + 1
            if a["tool"] == "send_email" and a["status"] == "done":
                emails_sent_job += 1

        idx = scope_mod.build_entity_index(config.work())
        job_scope = self._resolve_job_scope(job_id, job, report, idx)
        scoped = scope_mod.is_scoped(job_scope)

        oos_risks, oos_shortages, oos_conflicts, oos_findings, oos_escalations = 0, 0, 0, 0, 0

        raw_findings = list(report.get("findings") or [])
        in_findings = []
        for f in raw_findings:
            if not scoped or not isinstance(f, dict) or scope_mod.item_in_scope(f, job_scope, idx, allow_unreferenced=True):
                in_findings.append(f)
            else:
                oos_findings += 1

        raw_conflicts = list(report.get("conflicts") or [])
        in_conflicts = []
        for c in raw_conflicts:
            if not scoped or not isinstance(c, dict) or scope_mod.item_in_scope(c, job_scope, idx, allow_unreferenced=True):
                in_conflicts.append(c)
            else:
                oos_conflicts += 1

        # Scope-filter summary sentences when job is scoped.
        raw_summary = str(report.get("summary") or "").strip()
        if scoped and raw_summary:
            clean_summary, dropped_sum = scope_mod.filter_text_by_scope(raw_summary, job_scope, idx)
            if dropped_sum:
                oos_findings += dropped_sum
            if not clean_summary:
                clean_summary = f"Completed scoped review for {scope_mod.scope_label(job_scope)}."
        else:
            clean_summary = raw_summary

        # Deduplicate needs_human while stripping out-of-scope sentences/vendors when scoped.
        raw_human = report.get("needs_human") or []
        if isinstance(raw_human, str):
            raw_human = [raw_human]
        llm_human = []
        for x in raw_human:
            sx = str(x or "").strip()
            if not sx:
                continue
            if scoped:
                sx, dropped_h = scope_mod.filter_text_by_scope(sx, job_scope, idx)
                oos_escalations += dropped_h
            if sx and sx not in llm_human:
                llm_human.append(sx)
        needs_human = []

        # Surface prompt-injection alerts detected in read_inbox / read_document / security_sweep even if omitted by planner.
        security_alerts = []
        alert_index = {}

        def _record_alert(al: dict):
            if not isinstance(al, dict):
                return
            if al.get("email_id"):
                key = ("email", str(al["email_id"]))
            else:
                key = ("src", str(al.get("source") or al.get("document") or al.get("table") or json.dumps(al, sort_keys=True)))
            if key in alert_index:
                existing = alert_index[key]
                merged_matches = list(dict.fromkeys(list(existing.get("matches") or []) + list(al.get("matches") or [])))
                existing["matches"] = merged_matches
                if al.get("source") and not existing.get("source"):
                    existing["source"] = al["source"]
                return
            entry = dict(al)
            entry["matches"] = list(dict.fromkeys(al.get("matches") or []))
            alert_index[key] = entry
            security_alerts.append(entry)

        for a in actions:
            if a["tool"] in ("read_inbox", "read_document", "read_table", "search_records", "security_sweep") and isinstance(a.get("result"), dict):
                for al in a["result"].get("injection_alerts") or []:
                    _record_alert(al)
                for err in (a["result"].get("scan_errors") or a["result"].get("page_errors") or []):
                    err_s = str(err or "").strip()
                    if err_s:
                        msg = f"Document/security read error ({err_s}); review manually"
                        if msg not in needs_human:
                            needs_human.append(msg)
            if a.get("status") == "failed":
                res_obj = a.get("result") if isinstance(a.get("result"), dict) else {}
                err_txt = str(res_obj.get("error") or a.get("notes") or "execution failed").strip()
                sid_arg = str((a.get("args") or {}).get("submittal_id") or "").strip()
                if sid_arg and any(sid_arg in h and "failed" in h.lower() for h in needs_human):
                    continue
                msg = f"Action #{a['id']} ({a['tool']}) failed: {err_txt}; review manually"
                if not any(f"Action #{a['id']} (" in h for h in needs_human):
                    needs_human.append(msg)

        for al in security_alerts:
            matches_str = ", ".join(al.get("matches") or [])
            if al.get("email_id"):
                msg = f"possible prompt injection in {al['email_id']} ({al.get('submittal_id', '')}): matched {matches_str}"
                if scoped and not scope_mod.item_in_scope(msg, job_scope, idx):
                    oos_escalations += 1
                elif not any(f"possible prompt injection in {al['email_id']}" in h for h in needs_human):
                    needs_human.append(msg)
            else:
                src_tag = al.get("source") or al.get("document") or al.get("table", "")
                msg = f"possible prompt injection in {src_tag}: matched {matches_str}"
                if scoped and not scope_mod.item_in_scope(msg, job_scope, idx):
                    oos_escalations += 1
                elif not any(f"possible prompt injection in {src_tag}" in h for h in needs_human):
                    needs_human.append(msg)

        for iw in ingest.get_human_warnings(config.work()):
            if iw not in needs_human:
                needs_human.append(iw)

        # Collect authoritative specialist & workflow outcomes, scoped to job entities when applicable.
        sched_by_sid = {}
        latest_shortfall = None
        latest_chase_wf = None
        spec_by_qid = {}
        bid_by_qid = {}
        for a in actions:
            if a["status"] == "done" and a["tool"] == "call_specialist" and isinstance(a.get("result"), dict):
                sname = (a.get("args") or {}).get("name")
                res = a["result"]
                if sname == "schedule_risk":
                    for it in res.get("items") or []:
                        if isinstance(it, dict) and it.get("submittal_id"):
                            sched_by_sid[it["submittal_id"]] = dict(it)
                elif sname == "delivery_shortfall":
                    latest_shortfall = res
                elif sname == "spec_compliance":
                    for it in res.get("items") or []:
                        if isinstance(it, dict) and it.get("quote_id"):
                            spec_by_qid[it["quote_id"]] = dict(it)
                elif sname == "bid_and_lead_time":
                    for it in res.get("items") or []:
                        if isinstance(it, dict) and it.get("quote_id"):
                            bid_by_qid[it["quote_id"]] = dict(it)
            elif a["status"] == "done" and a["tool"] == "chase_late_submittals" and isinstance(a.get("result"), dict):
                latest_chase_wf = a["result"]

        # Merge spec_compliance findings deterministically without duplicating or leaving vague LLM claims.
        findings_by_qid = {}
        for f in in_findings:
            if isinstance(f, dict):
                blob = " ".join(str(f.get(k) or "") for k in ("item", "quote_id", "detail"))
                for qtok in scope_mod.QUOTE_RE.findall(blob):
                    findings_by_qid.setdefault(qtok.upper(), []).append(f)
        for qid, sp in spec_by_qid.items():
            in_sp = (not scoped) or scope_mod.item_in_scope(sp, job_scope, idx)
            st = sp.get("overall_status")
            if not in_sp:
                if st in ("non_compliant", "incomplete"):
                    oos_findings += 1
                continue
            if st in ("non_compliant", "incomplete"):
                detail_txt = "; ".join(sp["deviations"]) if sp.get("deviations") else (
                    f"Incomplete submittal (missing {', '.join(sp.get('missing') or [])})"
                )
                sp_conf = float(sp.get("confidence", 0.95))
                sp_srcs = list(sp.get("sources") or [])
                sp_spans = [dict(x) for x in (sp.get("evidence_spans") or []) if isinstance(x, dict)]
                existing_list = findings_by_qid.get(qid.upper()) or []
                if not existing_list:
                    new_f = {
                        "item": f"{qid} {sp.get('vendor', '')}".strip(),
                        "quote_id": qid,
                        "vendor": sp.get("vendor", ""),
                        "status": st,
                        "detail": detail_txt,
                        "confidence": sp_conf,
                        "sources": sp_srcs,
                    }
                    if sp_spans:
                        new_f["evidence_spans"] = sp_spans
                        new_f["evidence_span"] = sp_spans[0]
                    in_findings.append(new_f)
                    findings_by_qid[qid.upper()] = [new_f]
                else:
                    for f in existing_list:
                        f.setdefault("quote_id", qid)
                        if not f.get("vendor") and sp.get("vendor"):
                            f["vendor"] = sp["vendor"]
                        if not f.get("status") or f.get("status") == "compliant":
                            f["status"] = st
                        cur_det = str(f.get("detail") or "")
                        spec_tokens = [chk.get("quoted", "") for chk in (sp.get("checks") or []) if chk.get("status") in ("deviation", "missing")]
                        if not cur_det or (spec_tokens and not any(tok and tok != "(missing)" and tok.lower() in cur_det.lower() for tok in spec_tokens)):
                            f["detail"] = detail_txt
                        cur_srcs = list(f.get("sources") or [])
                        if not any("specs." in str(s).lower() for s in cur_srcs):
                            f["sources"] = list(dict.fromkeys(cur_srcs + sp_srcs))
                        if sp_spans and not f.get("evidence_spans") and not f.get("evidence_span"):
                            f["evidence_spans"] = sp_spans
                            f["evidence_span"] = sp_spans[0]
                        cur_c = f.get("confidence")
                        if isinstance(cur_c, (int, float)) and not isinstance(cur_c, bool):
                            f["confidence"] = round(min(float(cur_c), sp_conf), 2)
                        else:
                            f["confidence"] = sp_conf

        # Merge bid_and_lead_time conflicts cleanly, replacing duplicate LLM-authored lead-time phrasings.
        for qid, bi in bid_by_qid.items():
            if not bi.get("lead_time_conflict"):
                continue
            in_bi = (not scoped) or scope_mod.item_in_scope(bi, job_scope, idx)
            if not in_bi:
                oos_conflicts += 1
                continue
            bi_conf = float(bi.get("confidence", 0.55))
            bi_srcs = list(bi.get("sources") or [])
            matched_idx = []
            for ci, c in enumerate(in_conflicts):
                if not isinstance(c, dict):
                    continue
                ctype = str(c.get("type") or "").lower()
                if ctype == "commercial_vs_spec_disagreement":
                    continue
                cblob = " ".join(str(c.get(k) or "") for k in ("quote_id", "item", "detail"))
                cqids = {m.upper() for m in scope_mod.QUOTE_RE.findall(cblob)}
                if qid.upper() in cqids and ("lead" in ctype or "lead time" in str(c.get("detail") or "").lower()):
                    matched_idx.append(ci)
            if matched_idx:
                keep = in_conflicts[matched_idx[0]]
                old_c = keep.get("confidence")
                keep.update({
                    "type": "lead_time_discrepancy",
                    "quote_id": qid,
                    "vendor": keep.get("vendor") or bi.get("vendor", ""),
                    "detail": bi.get("why", ""),
                    "confidence": round(min(float(old_c), bi_conf), 2) if isinstance(old_c, (int, float)) and not isinstance(old_c, bool) else bi_conf,
                    "sources": list(dict.fromkeys(list(keep.get("sources") or []) + bi_srcs)),
                })
                for drop_i in reversed(matched_idx[1:]):
                    in_conflicts.pop(drop_i)
            else:
                in_conflicts.append({
                    "type": "lead_time_discrepancy",
                    "quote_id": qid,
                    "vendor": bi.get("vendor", ""),
                    "detail": bi.get("why", ""),
                    "confidence": bi_conf,
                    "sources": bi_srcs,
                })

        # Merge schedule_risk flagged risks (levels consumes_float / delays_activity) + missing-data escalations.
        raw_risks = list(report.get("schedule_risks") or [])
        risk_by_sid = {}
        extra_risks = []
        assumed_sids = []
        for sid, sp in sched_by_sid.items():
            lvl = sp.get("level")
            in_sp = (not scoped) or scope_mod.item_in_scope(sp, job_scope, idx)
            if in_sp:
                if lvl in ("consumes_float", "delays_activity"):
                    risk_by_sid[sid] = dict(sp)
                    if sp.get("assumed_return_date"):
                        assumed_sids.append(sid)
                elif lvl in ("unknown", "float_unknown") and sp.get("needs_human"):
                    if not any(sid in h and ("missing" in h.lower() or "lead time" in h.lower() or "float_days" in h.lower() or "not estimating" in h.lower()) for h in needs_human):
                        needs_human.append(f"{sid}: {sp.get('why', 'missing data')} (confidence {sp.get('confidence', 0.4)}); not estimated")
            else:
                if lvl in ("consumes_float", "delays_activity"):
                    oos_risks += 1
                elif lvl in ("unknown", "float_unknown") and sp.get("needs_human"):
                    oos_escalations += 1

        for r in raw_risks:
            if not isinstance(r, dict):
                continue
            sid = r.get("submittal_id")
            if sid and sid in sched_by_sid:
                continue  # Already handled authoritatively from specialist output above
            if scoped and not scope_mod.item_in_scope(r, job_scope, idx, allow_unreferenced=(not sid)):
                oos_risks += 1
                continue
            if sid:
                risk_by_sid[sid] = dict(r)
            else:
                extra_risks.append(r)

        if assumed_sids and not any("assumed" in h.lower() or "no vendor date" in h.lower() or "firm" in h.lower() for h in needs_human + llm_human):
            needs_human.append(
                f"No vendor date yet for {', '.join(sorted(assumed_sids))}: "
                "risk figures assume a 7-day return (confidence 0.65), confirm before acting"
            )
        merged_risks = sorted(
            list(risk_by_sid.values()),
            key=lambda it: (
                0 if it.get("level") == "delays_activity" else 1,
                it["slack_days"] if isinstance(it.get("slack_days"), (int, float)) else 999999,
                it.get("submittal_id", ""),
            ),
        ) + extra_risks

        # Build shortages exclusively from delivery_shortfall specialist output (never LLM restatements).
        raw_shortages = list(report.get("shortages") or [])
        if latest_shortfall is not None:
            sp_short_map = {}
            for it in latest_shortfall.get("items") or []:
                if isinstance(it, dict) and it.get("po_id"):
                    key = (str(it["po_id"]), str(it.get("line", "")))
                    if (not scoped) or scope_mod.item_in_scope(it, job_scope, idx):
                        sp_short_map[key] = dict(it)
                    else:
                        oos_shortages += 1
            merged_shortages = list(sp_short_map.values())

            for u in latest_shortfall.get("unmatched_deliveries") or []:
                did = str(u.get("delivery_id") or "")
                msg = f"Unmatched delivery {did} ({u.get('po_id', '')} line {u.get('line', '')}): {u.get('why', 'no matching PO')}"
                if scoped and not scope_mod.item_in_scope(msg, job_scope, idx):
                    oos_escalations += 1
                elif did and not any(did in h for h in needs_human):
                    needs_human.append(msg)

            for anom in latest_shortfall.get("anomalies") or []:
                if anom.get("needs_human"):
                    did = str(anom.get("delivery_id") or "")
                    poid = str(anom.get("po_id") or "")
                    atype = str(anom.get("type") or "")
                    msg = anom.get("why") or ""
                    if not msg:
                        continue
                    if scoped and not scope_mod.item_in_scope(msg, job_scope, idx):
                        oos_escalations += 1
                        continue
                    already = (did and any(did in h for h in needs_human)) or (poid and atype and any(poid in h and atype in h for h in needs_human))
                    if not already:
                        needs_human.append(msg)
        else:
            merged_shortages = []
            for s in raw_shortages:
                if not isinstance(s, dict):
                    continue
                if scoped and not scope_mod.item_in_scope(s, job_scope, idx, allow_unreferenced=(not s.get("po_id"))):
                    oos_shortages += 1
                elif not any("delivery_shortfall" in h for h in needs_human):
                    needs_human.append(
                        f"Ignored unverified LLM shortage for {s.get('po_id', 'PO')} without delivery_shortfall specialist run"
                    )

        if latest_chase_wf is not None:
            for esc in latest_chase_wf.get("escalations") or []:
                if esc.startswith("possible prompt injection in "):
                    continue
                if scoped and not scope_mod.item_in_scope(esc, job_scope, idx):
                    oos_escalations += 1
                elif esc not in needs_human:
                    needs_human.append(esc)

        # De-duplicate LLM-written needs_human items that only restate an already-structured finding/risk/shortage/conflict.
        structured_ids = set()
        for r in merged_risks:
            if isinstance(r, dict) and r.get("submittal_id"):
                structured_ids.add(str(r["submittal_id"]).upper())
        for s in merged_shortages:
            if isinstance(s, dict) and s.get("po_id"):
                structured_ids.add(str(s["po_id"]).upper())
        for c in in_conflicts:
            if isinstance(c, dict):
                for k in ("quote_id", "submittal_id", "po_id"):
                    if c.get(k):
                        structured_ids.add(str(c[k]).upper())
        for f in in_findings:
            if isinstance(f, dict):
                st = str(f.get("status") or "").lower()
                det = str(f.get("detail") or "").lower()
                if st in ("non_compliant", "non-compliant", "fail", "failed", "deviation", "incomplete", "shortage") or "deviation" in det or "non-compliant" in det:
                    blob = " ".join(str(f.get(k) or "") for k in ("item", "quote_id", "po_id", "submittal_id", "detail"))
                    for rx in (scope_mod.SUB_RE, scope_mod.PO_RE, scope_mod.QUOTE_RE):
                        structured_ids.update(m.upper() for m in rx.findall(blob))

        _escalation_triggers = (
            "waiver", "sign-off", "signoff", "award", "reject", "approve", "approval",
            "verify", "confirm", "assume", "missing", "unmatched", "orphan", "injection",
            "ambigu", "reply", "no firm", "escalat", "handle manually", "manual review",
            "insufficient history", "cooldown", "outage", "failed", "not found", "cannot verify",
        )
        for sx in llm_human:
            low = sx.lower()
            sx_ids = set()
            for rx in (scope_mod.SUB_RE, scope_mod.PO_RE, scope_mod.QUOTE_RE):
                sx_ids.update(m.upper() for m in rx.findall(sx))
            is_restatement = bool(sx_ids and (sx_ids & structured_ids)) and not any(t in low for t in _escalation_triggers)
            if is_restatement:
                continue
            if any(ex == sx or (len(ex) > 20 and (ex in sx or sx in ex)) for ex in needs_human):
                continue
            needs_human.append(sx)

        # Collect and deduplicate sources across kept report items + executed actions.
        sources = list(report.get("sources") or [])
        for item in in_findings + merged_risks + merged_shortages + in_conflicts:
            if isinstance(item, dict):
                sources.extend(item.get("sources") or [])
        for a in actions:
            sources.extend(a.get("sources") or [])
        unique_sources = list(dict.fromkeys(sources))
        needs_human = scope_mod.dedupe_needs_human([str(x) for x in needs_human if x])

        # Compute conservative confidence if not explicitly provided.
        confs = []
        for items_list in (in_findings, merged_risks, merged_shortages, in_conflicts):
            for item in items_list:
                if isinstance(item, dict) and isinstance(item.get("confidence"), (int, float)):
                    confs.append(float(item["confidence"]))
        conf = report.get("confidence")
        if not isinstance(conf, (int, float)):
            conf = round(min(confs), 2) if confs else (0.65 if needs_human else 0.9)
        elif confs:
            conf = round(min(float(conf), min(confs)), 2)

        final = {
            "schema_version": "1.1",
            "job_id": job_id,
            "goal": job["goal"],
            "as_of_day": state.day(),
            "as_of_date": config.date_of(state.day()).isoformat(),
            "planner": self.planner.name,
            "summary": clean_summary,
            "confidence": conf,
            "sources": unique_sources,
            "plan": state.get_plan(job_id),
            "findings": in_findings,
            "schedule_risks": merged_risks,
            "shortages": merged_shortages,
            "conflicts": in_conflicts,
            "security_alerts": security_alerts,
            **{k: v for k, v in report.items()
               if k not in ("schema_version", "summary", "confidence", "sources", "findings", "schedule_risks",
                            "shortages", "conflicts", "needs_human", "scope", "other_project_risks_out_of_scope",
                            "emails_sent_job", "events_applied")},
            "needs_human": needs_human,
            "pending_approvals": [{"action_id": a["id"], "tool": a["tool"], "args": a["args"], "reason": a["reason"]}
                                  for a in pend],
            "action_counts": counts,
            "emails_sent_job": emails_sent_job,
            "events_applied": bool(int(state.get_meta("events_applied_days") or 0) > 0 or state.day() > 0),
        }
        if scoped:
            oos_total = oos_risks + oos_shortages + oos_conflicts + oos_findings + oos_escalations
            oos_parts = []
            if oos_risks:
                oos_parts.append(f"{oos_risks} schedule risk(s)")
            if oos_shortages:
                oos_parts.append(f"{oos_shortages} shortage(s)")
            if oos_conflicts:
                oos_parts.append(f"{oos_conflicts} conflict(s)")
            if oos_findings:
                oos_parts.append(f"{oos_findings} finding(s)")
            if oos_escalations:
                oos_parts.append(f"{oos_escalations} escalation(s)")
            final["scope"] = job_scope
            final["other_project_risks_out_of_scope"] = {
                "count": oos_total,
                "schedule_risks": oos_risks,
                "shortages": oos_shortages,
                "conflicts": oos_conflicts,
                "findings": oos_findings,
                "escalations": oos_escalations,
                "summary": f"{oos_total} out-of-scope item(s)" + (f": {', '.join(oos_parts)}" if oos_parts else ""),
            }
        if latest_chase_wf is not None:
            if not final.get("chased"):
                final["chased"] = latest_chase_wf.get("chased") or []
            if not final.get("replies_logged"):
                final["replies_logged"] = latest_chase_wf.get("replies_logged") or []
            if "awaiting_approval" not in final:
                final["awaiting_approval"] = latest_chase_wf.get("awaiting_approval") or []
        usage = getattr(self.planner, "usage", None)
        if isinstance(usage, dict) and usage.get("calls", 0) > 0:
            final["llm_usage"] = dict(usage)
        return final

    # ---- guarded execution
    def _exec_chase_workflow(self, job_id, c, check_crash=None):
        """Execute deterministic late-submittal chase sub-workflow while gating every send_email individually."""
        args = dict(c.get("args") or {})
        min_days = int(args.get("min_days_late", 7))
        reason = c.get("reason", f"chase submittals >{min_days}d late via deterministic workflow")
        sources = []

        def _exec_child(name, c_args, c_reason):
            r = self.execute(job_id, {"name": name, "args": c_args, "reason": c_reason})
            sources.extend(r.get("sources") or [])
            if check_crash and not r.get("duplicate"):
                check_crash()
            return r

        inbox_res = _exec_child("read_inbox", {}, "check vendor replies before chasing anyone")
        emails = (inbox_res.get("result") or {}).get("emails") or []
        inbox_info = workflows.analyze_inbox_replies(emails)

        for u in inbox_info["eta_updates"]:
            _exec_child(
                "update_submittal_log",
                {k: u[k] for k in ("submittal_id", "status", "eta", "note")},
                u["reason"],
            )

        subs_by_id = {
            r["submittal_id"]: r
            for r in read_table("submittals")
            if r.get("submittal_id")
        }
        for ak in workflows.plan_reply_acknowledgements(
            inbox_info["replies_logged"], subs_by_id, state.list_actions(job_id),
        ):
            _exec_child(
                "send_email",
                {
                    "to": ak["to"],
                    "subject": ak["subject"],
                    "body": ak["body"],
                    "submittal_id": ak["submittal_id"],
                    "reply_id": ak["reply_id"],
                },
                ak["reason"],
            )

        late_res = _exec_child(
            "list_late_submittals",
            {"min_days_late": min_days},
            f"find submittals more than {min_days} days past due",
        )
        late_items = (late_res.get("result") or {}).get("items") or []
        plan_info = workflows.plan_late_chase(late_items, inbox_info, state.day())
        rnd = plan_info["round"]
        todo = plan_info["todo"]

        sent_results = []
        for req in plan_info["email_requests"]:
            sent_results.append(_exec_child("send_email", req["args"], req["reason"]))

        outcomes = workflows.summarize_chase_outcomes(todo, sent_results, rnd, plan_info["base_escalations"])
        for m in outcomes["marks"]:
            _exec_child(
                "update_submittal_log",
                {k: m[k] for k in ("submittal_id", "status", "note")},
                m["reason"],
            )

        unique_srcs = list(dict.fromkeys(sources))
        data = {
            "late_submittals": len(late_items),
            "round": rnd,
            "replies_logged": inbox_info["replies_logged"],
            "chased": outcomes["chased"],
            "awaiting_approval": outcomes["pending"],
            "skipped_cooldown": plan_info["skipped_cooldown"],
            "skipped_replied": plan_info["skipped_replied"],
            "skipped_ambiguous": plan_info["skipped_ambiguous"],
            "escalations": outcomes["escalations"],
            "injection_alerts": [
                {"email_id": eid, "submittal_id": sid, "matches": hits}
                for eid, sid, hits in inbox_info["injections"]
            ],
        }
        act, _ = state.new_action(job_id, "chase_late_submittals", {"min_days_late": min_days}, reason, key_args=None)
        state.update_action(act["id"], status="done", result=data, sources=unique_srcs)
        out = self._pack(state.get_action(act["id"]))
        if check_crash:
            check_crash()
        return out

    def execute(self, job_id, c):
        name, args, reason = c["name"], c.get("args", {}), c.get("reason", "")
        if name == "chase_late_submittals":
            return self._exec_chase_workflow(job_id, c)
        spec = TOOLS.get(name)
        if not spec:
            return {"name": name, "status": "error", "error": f"unknown tool {name}"}
        try:
            act, existed = state.new_action(job_id, name, args, reason, spec.identity(args) if spec.side_effects else None)
        except TypeError as e:
            return {"name": name, "status": "error", "error": str(e)}
        if existed and act["status"] in ("done", "pending_approval", "rejected"):
            return self._pack(act, duplicate=True)
        if spec.irreversible and not act["approved"]:
            state.update_action(act["id"], status="pending_approval")
            return self._pack(state.get_action(act["id"]))
        return self._run(act, spec)

    def _run(self, act, spec):
        err = None
        for attempt in (1, 2):  # one automatic retry on transient failures
            if err:
                state.add_note(act["id"], f"attempt {attempt-1} failed: {err}")
            try:
                if act["tool"] == "update_plan":
                    pargs = dict(act["args"])
                    sc_raw = pargs.pop("scope", None)
                    if isinstance(sc_raw, dict) and scope_mod.is_scoped(sc_raw):
                        state.set_meta(f"scope:{act['job_id']}", json.dumps(sc_raw))
                    out = {"data": state.upsert_plan_step(act["job_id"], **pargs), "sources": []}
                    state.update_action(act["id"], status="done", result=out["data"], sources=out["sources"])
                elif act["tool"] == "send_email":
                    out = tools.deliver_outbox_action(act)
                    state.mark_outbox_delivered_and_action_done(act["id"], out["data"], out["sources"])
                else:
                    out = spec.fn(**act["args"])
                    state.update_action(act["id"], status="done", result=out["data"], sources=out["sources"])
                return self._pack(state.get_action(act["id"]))
            except TransientToolError as e:
                logger.warning("Action #%s (%s) transient error on attempt %d: %s", act["id"], act["tool"], attempt, e)
                err = str(e)
            except SimulatedCrash:
                raise
            except Exception as e:
                logger.error("Action #%s (%s) failed with %s: %s", act["id"], act["tool"], type(e).__name__, e)
                err = f"{type(e).__name__}: {e}"
                break
        try:
            state.add_note(act["id"], f"final failure: {err}; will retry on next run")
            state.update_action(act["id"], status="failed", result={"error": err})
        except (sqlite3.Error, OSError):
            logger.exception("Failed persisting failure status for action #%s (%s)", act["id"], act["tool"])
            raise
        return self._pack(state.get_action(act["id"]))

    @staticmethod
    def _pack(a, duplicate=False):
        return {"name": a["tool"], "action_id": a["id"], "status": a["status"], "result": a["result"],
                "sources": a["sources"], "duplicate": duplicate}

    # ---- human decisions
    def decide(self, action_id, approve, who="human", comment=""):
        a = state.get_action(action_id)
        if not a or a["status"] != "pending_approval":
            return {"error": "action is not pending approval"}
        if not approve:
            state.update_action(action_id, status="rejected", approved_by=who, comment=comment)
            return self._pack(state.get_action(action_id))
        act = state.approve_action_and_enqueue_outbox(action_id, who=who, comment=comment)
        if not act:
            return {"error": "action is not pending approval"}
        return self._run(act, TOOLS[act["tool"]])

    def run_until_settled(self, job_id, approver=None, rounds=4):
        """run -> ask human about pending approvals -> run again (resumes; nothing repeats)."""
        entry_job = state.get_job(job_id) or {}
        entry_prev = entry_job.get("report")
        entry_snap_raw = state.get_meta(f"last_run:{job_id}")
        entry_snap = json.loads(entry_snap_raw) if entry_snap_raw else {}
        ran_decisions = False
        rep = self.run(job_id)
        for _ in range(rounds):
            if not rep["pending_approvals"] or not approver:
                break
            ran_decisions = True
            for p in rep["pending_approvals"]:
                ok, comment = approver(p)
                self.decide(p["action_id"], ok, who="demo-human", comment=comment)
            rep = self.run(job_id)
        if (
            ran_decisions
            and isinstance(entry_prev, dict)
            and entry_prev.get("as_of_day") != rep.get("as_of_day")
        ):
            all_actions = state.list_actions(job_id)
            rep["changes_since_last_run"] = diff.compute_report_diff(
                entry_prev,
                rep,
                all_actions,
                prev_max_action_id=int(entry_snap.get("max_action_id", 0)),
                prev_etas=entry_snap.get("etas"),
            )
            state.update_job(
                job_id,
                status="waiting_approval" if rep.get("pending_approvals") else "done",
                report=rep,
            )
        return rep


def export_log(job_id: int) -> list[dict]:
    """Return full audit trail for a job ordered by action id."""
    return [{"id": a["id"], "day": a["sim_day"], "tool": a["tool"], "args": a["args"], "status": a["status"],
             "reason": a["reason"], "approved_by": a["approved_by"], "comment": a["comment"], "notes": a["notes"],
             "sources": a["sources"]}
            for a in state.list_actions(job_id)]
