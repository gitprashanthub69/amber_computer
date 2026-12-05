"""Simulated time: advances the clock and injects events (vendor replies, schedule slips, outages)."""
import datetime as dt
import json
import os
from . import config, state
from .dataset import read_table, write_table


def advance(n: int = 1) -> int:
    """Advance simulated clock by n days and apply scheduled events from scenario.json."""
    with open(os.path.join(config.work(), "scenario.json")) as f:
        sc = json.load(f)
    d0 = state.day()
    for d in range(d0 + 1, d0 + n + 1):
        for k, e in enumerate(x for x in sc["events"] if x["day"] == d):
            if e["type"] == "email":
                vendor = next(r["vendor_email"] for r in read_table("submittals") if r["submittal_id"] == e["submittal_id"])
                with open(os.path.join(config.work(), "inbox.jsonl"), "a") as f:
                    f.write(json.dumps({"id": f"EM-{d}-{k}", "day": d, "from": vendor, "submittal_id": e["submittal_id"],
                                        "subject": e["subject"], "body": e["body"]}) + "\n")
            elif e["type"] == "schedule_change":
                rows = read_table("schedule")
                for r in rows:
                    if r["activity_id"] == e["activity_id"]:
                        r["needed_on_site"] = (dt.date.fromisoformat(r["needed_on_site"]) + dt.timedelta(days=e["shift_days"])).isoformat()
                write_table("schedule", rows)
            elif e["type"] == "fail_tool":
                state.set_meta("fail:" + e["tool"], e["count"])
        state.set_day(d)
    return state.day()
