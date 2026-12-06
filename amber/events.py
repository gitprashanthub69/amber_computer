"""Simulated time: advances the clock and injects events (vendor replies, schedule slips, outages)."""
import datetime as dt
import json
import os
from . import config, state
from .dataset import read_table, write_table


def advance(n: int = 1) -> int:
    """Advance simulated clock by n days and apply scheduled events from scenario.json if present."""
    sc_path = os.path.join(config.work(), "scenario.json")
    if os.path.exists(sc_path):
        with open(sc_path, encoding="utf-8") as f:
            sc = json.load(f)
    else:
        sc = {"events": []}
    d0 = state.day()
    for d in range(d0 + 1, d0 + n + 1):
        for k, e in enumerate(x for x in sc["events"] if x["day"] == d):
            etype = e["type"]
            if etype == "email":
                subs = read_table("submittals")
                vendor = e.get("from") or next(
                    (r["vendor_email"] for r in subs if r["submittal_id"] == e.get("submittal_id")),
                    "vendor@unknown.example",
                )
                with open(os.path.join(config.work(), "inbox.jsonl"), "a", encoding="utf-8") as f:
                    f.write(json.dumps({
                        "id": f"EM-{d}-{k}",
                        "day": d,
                        "date": config.date_of(d).isoformat(),
                        "from": vendor,
                        "submittal_id": e.get("submittal_id", ""),
                        "subject": e.get("subject", ""),
                        "body": e.get("body", ""),
                    }) + "\n")
            elif etype == "schedule_change":
                rows = read_table("schedule")
                for r in rows:
                    if r["activity_id"] == e["activity_id"]:
                        r["needed_on_site"] = (dt.date.fromisoformat(r["needed_on_site"]) + dt.timedelta(days=e["shift_days"])).isoformat()
                write_table("schedule", rows)
            elif etype == "price_change":
                qrows = read_table("quotes")
                for q in qrows:
                    if q["quote_id"] == e.get("quote_id"):
                        q["price_usd"] = str(int(q["price_usd"]) + int(e.get("delta_usd", 0)))
                        note = e.get("note") or f"Price delta {e.get('delta_usd')}"
                        cur_ex = (q.get("exclusions") or "").strip()
                        q["exclusions"] = note if cur_ex in ("", "None") else f"{cur_ex}; {note}"
                write_table("quotes", qrows)
            elif etype == "approver_leave":
                state.set_meta("approver_on_leave", f"{e.get('approver')} (backup: {e.get('backup', 'none')})")
            elif etype == "fail_tool":
                state.set_meta("fail:" + e["tool"], e["count"])
        state.set_day(d)
    if n > 0:
        prev = int(state.get_meta("events_applied_days") or 0)
        state.set_meta("events_applied_days", str(prev + int(n)))
    return state.day()
