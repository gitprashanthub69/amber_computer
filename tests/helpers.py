"""Shared constants and workspace log reader for split Amber tests."""
import json

GOAL = "Chase every submittal more than a week late and tell me which put the schedule at risk"


def sent(ws):
    p = ws / "sent.jsonl"
    if not p.exists():
        return []
    with open(p, encoding="utf-8") as f:
        return [json.loads(ln) for ln in f if ln.strip()]
