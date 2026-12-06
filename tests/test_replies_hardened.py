"""Unit tests for Phase 2.2 hardened date, phrase, partial-shipment, and conditional-approval parsing."""
from amber import replies


def test_slash_date_disambiguation_and_genuine_ambiguity():
    # Unambiguous MM/DD (day > 12)
    r_mdy = replies.parse_reply(body="Confirmed shipping 12/18/2026.", email_date="2026-12-01", source="inbox.jsonl:R1")
    assert r_mdy["eta"] == "2026-12-18" and r_mdy["ambiguous"] is False and r_mdy["confidence"] >= 0.85

    # Unambiguous DD/MM (first number > 12)
    r_dmy = replies.parse_reply(body="Will deliver 18/12/2026.", email_date="2026-12-01", source="inbox.jsonl:R2")
    assert r_dmy["eta"] == "2026-12-18" and r_dmy["ambiguous"] is False and r_dmy["confidence"] >= 0.85

    # Temporal disambiguation against email_date (2026-12-01): 12/08/2026 -> 2026-12-08 (future) vs 2026-08-12 (past)
    r_ctx = replies.parse_reply(body="Ready by 12/08/2026.", email_date="2026-12-01", source="inbox.jsonl:R3")
    assert r_ctx["eta"] == "2026-12-08" and r_ctx["ambiguous"] is False

    # Genuinely ambiguous 04/05/2026 when email_date is 2026-04-01 (both Apr 5 and May 4 are future!)
    r_amb = replies.parse_reply(body="Expected arrival 04/05/2026.", email_date="2026-04-01", source="inbox.jsonl:R4")
    assert r_amb["kind"] == "ambiguous_slash_date" and r_amb["ambiguous"] is True and r_amb["needs_human"] is True
    assert r_amb["eta"] == "" and r_amb["confidence"] < 0.7
    assert set(r_amb["date_candidates"]) == {"2026-05-04", "2026-04-05"}
    assert r_amb["evidence_span"]["source"] == "inbox.jsonl:R4"


def test_phrases_ranges_partials_and_conditional_approvals():
    # "week of Dec 14"
    r_wk = replies.parse_reply(body="Targeting week of Dec 14 for dispatch.", email_date="2026-12-01")
    assert r_wk["kind"] == "relative_week" and r_wk["candidate_date"] == "2026-12-14"
    assert r_wk["needs_human"] is True and r_wk["confidence"] < 0.7

    # "end of month" / "EOM"
    r_eom = replies.parse_reply(body="Should ship by end of month.", email_date="2026-12-02")
    assert r_eom["kind"] == "end_of_month" and r_eom["candidate_date"] == "2026-12-31"
    assert r_eom["needs_human"] is True and r_eom["confidence"] < 0.7

    # "COB Friday"
    r_cob = replies.parse_reply(body="Submittal package ready COB Friday.", email_date="2026-12-02")
    assert r_cob["kind"] == "relative_weekday" and r_cob["candidate_date"] == "2026-12-04"
    assert r_cob["cob"] is True and r_cob["needs_human"] is True

    # Date range "Dec 9-12" -> later date 2026-12-12 with lower confidence
    r_rng = replies.parse_reply(body="Delivery window Dec 9-12 depending on carrier.", email_date="2026-12-01")
    assert r_rng["kind"] == "date_range" and r_rng["candidate_date"] == "2026-12-12"
    assert r_rng["date_range"] == {"start": "2026-12-09", "end": "2026-12-12"}
    assert r_rng["needs_human"] is True and r_rng["confidence"] < 0.7

    # Partial shipment "8 of 12 now, 4 on Dec 15"
    r_part = replies.parse_reply(body="Shipping 8 of 12 now, 4 on Dec 15.", email_date="2026-12-01")
    assert r_part["kind"] == "partial_with_date"
    assert r_part["candidate_date"] == "2026-12-15"
    assert r_part["quantity"]["shipped_now"] == 8 and r_part["quantity"]["remaining"] == 4
    assert r_part["quantity"]["balance_date"] == "2026-12-15"
    assert r_part["needs_human"] is True and r_part["confidence"] < 0.7

    # Conditional approval "pending your approval of drawing Rev 2"
    r_cond = replies.parse_reply(body="Ready by 2026-12-18 pending your approval of drawing Rev 2.", email_date="2026-12-01")
    assert r_cond["kind"] == "conditional_approval" and "drawing Rev 2" in r_cond["condition"]
    assert r_cond["eta"] == "" and r_cond["candidate_date"] == "2026-12-18"
    assert r_cond["needs_human"] is True and r_cond["confidence"] < 0.7
