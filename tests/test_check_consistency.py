"""Unit tests for `scripts/check_consistency.py` extraction and comparison logic."""
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from scripts import check_consistency as cc


def test_parsers_extract_counts_demo_eval_and_calibration():
    assert cc.parse_pytest_collected_count("108 tests collected in 0.42s\n") == 108
    assert cc.parse_pytest_collected_count("101/108 tests collected (7 deselected) in 1.01s\n") == 101
    assert cc.parse_pytest_collected_count("tests/a.py::test_x\ntests/b.py::test_y\n") == 2

    demo_sample = """
Day 0 (2026-12-01) | VERIFIED 34/34
Audit chain: intact (47 rows)
Emails actually sent: 15; duplicates: 0
Day 5 (2026-12-06) | VERIFIED 22/22
Emails sent this job: 2 | workspace total: 18 | duplicates: 0
Actions: done=29 pending=0 rejected=0 | Audit chain: intact (158 rows)
"""
    d = cc.parse_demo_output(demo_sample)
    assert d["emails_actually_sent"] == 15
    assert d["workspace_total"] == 18
    assert d["duplicates"] == 0
    assert d["verifier_all_passed"] is True
    assert d["audit_chain_rows"] == 158

    eval_sample = """
| Offline (`offline-playbooks`) | 20 | 1.00 / 1.00 | 1.00 / 1.00 | 1.00 / 1.00 | 1.00 | 1.00 | 0 | $0.0000 | 7.83s |
| Live LLM (`gemini-3.1-flash-lite`, total $0.2145) | 20 | 1.00 / 1.00 | 1.00 / 0.99 | 0.86 / 1.00 | 0.98 | 1.00 | 0 | $0.0107 | 134.46s |
| Offline Held-Out (`offline-playbooks`) | 20 | 1.00 / 1.00 | 1.00 / 1.00 | 1.00 / 1.00 | 1.00 | 1.00 | 0 | $0.0000 | 11.97s |
| Live LLM Held-Out (`gemini-3.1-flash-lite`, total $0.2569) | 20 | 1.00 / 1.00 | 1.00 / 1.00 | 1.00 / 1.00 | 1.00 | 1.00 | 0 | $0.0128 | 100.18s |
"""
    ev = cc.parse_eval_md(eval_sample)
    assert ev["total_eval_runs"] == 80
    assert ev["total_fabricated_citations"] == 0
    assert ev["held_out_scenarios"] == 20
    assert ev["held_out_live_total_cost"] == 0.2569

    cal_sample = """
- **Offline Suite (`offline-playbooks`):** `20` scenarios, `465` item predictions, **Brier score = `0.0688`**
- **Live LLM Suite (`gemini-3.5-flash-lite`, total `$0.1113`):** `5` scenarios, `109` item predictions, **Brier score = `0.0653`**
"""
    cal = cc.parse_calibration_md(cal_sample)
    assert cal["offline_brier"] == 0.0688
    assert cal["live_brier"] == 0.0653
    assert cal["live_predictions"] == 109


def test_compare_claims_detects_matches_and_deck_mismatches():
    truth = {
        "tests": {"total": 108, "fast": 101, "slow": 7},
        "mcp": {"orchestrator_tools": 8, "specialist_tools": 6},
        "demo": {"emails_actually_sent": 15, "workspace_total": 18, "duplicates": 0, "audit_chain_rows": 158},
        "eval": {
            "total_eval_runs": 80,
            "total_fabricated_citations": 0,
            "held_out_scenarios": 20,
            "held_out_live_total_cost": 0.2569,
            "held_out_live_fab_cites": 0,
        },
        "calibration": {"offline_brier": 0.0688, "live_brier": 0.0653},
    }
    readme = """
0 fabricated citations across 80 eval runs
- **Test suite (`108` total
`mcp_server.py` 8 tools + `specialists_mcp.py` 6 specialist tools
`18` workspace emails across Jobs, `0` dupes, `Audit chain: intact (158 rows)`
20-Scenario Held-Out Eval (`Seeds 20..39`, 20 seeds, avg (`$0.2569` total)
Live Brier `0.0653` (`109` preds); Offline Brier `0.0688`
tests/ # 108 automated tests (101 fast + 7 @pytest.mark.slow
"""
    judge = """
`0` fabricated citations across all `80` eval runs
empirical Brier `0.0688` offline / `0.0653` live
`108` automated tests
"""
    verif = """
python -m pytest -q tests`):** **`108 passed`** (`101 passed, 7 deselected
Emails actually sent: 15; duplicates: 0` (`18` workspace emails Audit chain: intact (158 rows)
**`8` orchestrator tools** + **`6` specialist tools**
"""
    rows_clean = cc.compare_claims(truth, readme, judge, verif, deck_text=None)
    assert all(r["status"] == "PASS" for r in rows_clean), rows_clean

    stale_deck = """
55 | tests passing
20 / 20 | live held-out scenarios
0 | fabricated citations
Held-out live run: 20 scenarios, $0.35 total. Offline demo: 12 emails sent, 0 duplicates, 8 MCP tools.
Specialists run in-process, not as separate servers
"""
    rows_deck = cc.compare_claims(truth, readme, judge, verif, deck_text=stale_deck)
    by_claim = {r["claim"]: r for r in rows_deck}
    assert by_claim["Tests passing (Deck Slide 9)"]["status"] == "MISMATCH"
    assert by_claim["Held-out live cost (Deck Slide 9)"]["status"] == "MISMATCH"
    assert by_claim["Offline demo emails sent (Deck Slides 7 & 9)"]["status"] == "MISMATCH"
    assert by_claim["Calibration Brier (Deck)"]["status"] == "MISMATCH"
    assert by_claim["Held-out scenario count (Deck Slide 9)"]["status"] == "PASS"
