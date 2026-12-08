"""Unit tests for `scripts/check_consistency.py` extraction and comparison logic."""
import builtins
import os
import sys

import pytest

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


def _seed_fake_repo(tmp_path, monkeypatch):
    docs = tmp_path / "docs"
    docs.mkdir(parents=True, exist_ok=True)
    (docs / "EVAL.md").write_text(
        "| Offline (`offline-playbooks`) | 20 | 1.00/1.00 | 1.00/1.00 | 1.00/1.00 | 1.00 | 1.00 | 0 | $0.0000 | 7.8s |\n"
        "| Live LLM (`gemini-3.1-flash-lite`, total $0.2145) | 20 | 1.00/1.00 | 1.00/0.99 | 0.86/1.00 | 0.98 | 1.00 | 0 | $0.0107 | 134.4s |\n"
        "| Offline Held-Out (`offline-playbooks`) | 20 | 1.00/1.00 | 1.00/1.00 | 1.00/1.00 | 1.00 | 1.00 | 0 | $0.0000 | 11.9s |\n"
        "| Live LLM Held-Out (`gemini-3.1-flash-lite`, total $0.2569) | 20 | 1.00 / 1.00 | 1.00 / 1.00 | 1.00 / 1.00 | 1.00 | 1.00 | 0 | $0.0128 | 100.2s |\n",
        encoding="utf-8",
    )
    (docs / "CALIBRATION.md").write_text(
        "- **Offline Suite (`offline-playbooks`):** `20` scenarios, `465` item predictions, **Brier score = `0.0688`**\n"
        "- **Live LLM Suite (`gemini-3.5-flash-lite`, total `$0.1113`):** `5` scenarios, `109` item predictions, **Brier score = `0.0653`**\n",
        encoding="utf-8",
    )
    (tmp_path / "README.md").write_text(
        "0 fabricated citations across 80 eval runs\n"
        "- **Test suite (`111` total\n"
        "`mcp_server.py` 8 tools + `specialists_mcp.py` 6 specialist tools\n"
        "`18` workspace emails across Jobs, `0` dupes, `Audit chain: intact (158 rows)`\n"
        "20-Scenario Held-Out Eval (`Seeds 20..39`, 20 seeds, avg (`$0.2569` total)\n"
        "Live Brier `0.0653` (`109` preds); Offline Brier `0.0688`\n"
        "tests/ # 111 automated tests (104 fast + 7 @pytest.mark.slow\n",
        encoding="utf-8",
    )
    (docs / "JUDGE_GUIDE.md").write_text(
        "`0` fabricated citations across all `80` eval runs\n"
        "empirical Brier `0.0688` offline / `0.0653` live\n"
        "`111` automated tests\n",
        encoding="utf-8",
    )
    (docs / "VERIFICATION.md").write_text(
        "python -m pytest -q tests`):** **`111 passed`** (`104 passed, 7 deselected\n"
        "Emails actually sent: 15; duplicates: 0` (`18` workspace emails Audit chain: intact (158 rows)\n"
        "**`8` orchestrator tools** + **`6` specialist tools**\n",
        encoding="utf-8",
    )
    monkeypatch.setattr(cc, "ROOT", str(tmp_path))
    monkeypatch.setattr(cc, "measure_pytest_counts", lambda _root=None: {"total": 111, "fast": 104, "slow": 7})
    monkeypatch.setattr(cc, "measure_mcp_tool_counts", lambda _root=None: {"orchestrator_tools": 8, "specialist_tools": 6})
    monkeypatch.setattr(
        cc,
        "measure_offline_demo",
        lambda _root=None: {
            "emails_actually_sent": 15,
            "workspace_total": 18,
            "duplicates": 0,
            "verifier_all_passed": True,
            "audit_chain_rows": 158,
        },
    )
    return docs / "Amber_Computer_Pitch.pptx"


def _write_fixture_pptx(path, lines: list[str]):
    pptx = pytest.importorskip("pptx")
    prs = pptx.Presentation()
    slide = prs.slides.add_slide(prs.slide_layouts[6])
    tb = slide.shapes.add_textbox(pptx.util.Inches(0.5), pptx.util.Inches(0.5), pptx.util.Inches(9), pptx.util.Inches(5))
    tf = tb.text_frame
    tf.text = lines[0]
    for ln in lines[1:]:
        p = tf.add_paragraph()
        p.text = ln
    prs.save(str(path))


def test_missing_python_pptx_prints_skip_warning_and_respects_require_deck(tmp_path, monkeypatch, capsys):
    pptx_path = _seed_fake_repo(tmp_path, monkeypatch)
    pptx_path.write_bytes(b"placeholder-pptx")

    real_import = builtins.__import__

    def fake_import(name, *args, **kwargs):
        if name == "pptx":
            raise ImportError("No module named 'pptx'")
        return real_import(name, *args, **kwargs)

    monkeypatch.setattr(builtins, "__import__", fake_import)

    rc_default = cc.main([])
    out_default = capsys.readouterr().out
    assert rc_default == 0
    assert "DECK CHECK SKIPPED:" in out_default
    assert "13/13 PASS, 0 MISMATCH" in out_default

    rc_required = cc.main(["--require-deck"])
    out_required = capsys.readouterr().out
    assert rc_required == 1
    assert "DECK CHECK SKIPPED:" in out_required


def test_fixture_pptx_matching_claims_passes(tmp_path, monkeypatch, capsys):
    pptx_path = _seed_fake_repo(tmp_path, monkeypatch)
    _write_fixture_pptx(
        pptx_path,
        [
            "111 | tests passing",
            "20 / 20 | live held-out scenarios",
            "0 | fabricated citations",
            "Held-out live run: 20 scenarios, $0.2569 total. Offline demo: 15 emails sent, 0 duplicates, 8 MCP tools and 6 specialist tools.",
            "Calibration Brier: live 0.0653 / offline 0.0688",
        ],
    )

    rc = cc.main(["--require-deck"])
    out = capsys.readouterr().out
    assert rc == 0
    assert "DECK CHECK SKIPPED:" not in out
    assert "20/20 PASS, 0 MISMATCH" in out


def test_fixture_pptx_wrong_test_count_reports_mismatch(tmp_path, monkeypatch, capsys):
    pptx_path = _seed_fake_repo(tmp_path, monkeypatch)
    _write_fixture_pptx(
        pptx_path,
        [
            "99 | tests passing",
            "20 / 20 | live held-out scenarios",
            "0 | fabricated citations",
            "Held-out live run: 20 scenarios, $0.2569 total. Offline demo: 15 emails sent, 0 duplicates, 8 MCP tools and 6 specialist tools.",
            "Calibration Brier: live 0.0653 / offline 0.0688",
        ],
    )

    rc = cc.main([])
    out = capsys.readouterr().out
    assert rc == 1
    assert "Tests passing (Deck Slide 9)" in out
    assert "MISMATCH" in out

