"""Read-only consistency checker comparing computed codebase/run truth against README, docs, and pitch deck.

Usage:
  python scripts/check_consistency.py             # Check README, docs/*.md, and docs/Amber_Computer_Pitch.pptx
  python scripts/check_consistency.py --repo-only # Check only repo markdown docs (exit 0 when repo matches truth)
  python scripts/check_consistency.py --json      # Emit structured JSON report
"""
from __future__ import annotations

import argparse
import asyncio
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def parse_pytest_collected_count(output: str) -> int:
    """Parse selected test count from `pytest --collect-only -q` output."""
    m_sel = re.search(r"(\d+)\s*/\s*\d+\s+(?:tests?|items?)\s+collected", output or "", re.I)
    if m_sel:
        return int(m_sel.group(1))
    m = re.search(r"(\d+)\s+(?:tests?|items?)\s+collected", output or "", re.I)
    if m:
        return int(m.group(1))
    nodes = [
        ln.strip()
        for ln in (output or "").splitlines()
        if ln.strip() and "::" in ln and not ln.strip().startswith(("=", "-"))
    ]
    return len(nodes)


def measure_pytest_counts(root: str = ROOT) -> dict[str, int]:
    """Compute full and `-m 'not slow'` test counts via `pytest --collect-only -q`."""
    p_all = subprocess.run(
        [sys.executable, "-m", "pytest", "--collect-only", "-q", "tests"],
        cwd=root,
        capture_output=True,
        text=True,
        check=True,
    )
    total = parse_pytest_collected_count(p_all.stdout + "\n" + p_all.stderr)

    p_fast = subprocess.run(
        [sys.executable, "-m", "pytest", "--collect-only", "-q", "-m", "not slow", "tests"],
        cwd=root,
        capture_output=True,
        text=True,
        check=True,
    )
    fast = parse_pytest_collected_count(p_fast.stdout + "\n" + p_fast.stderr)
    return {"total": total, "fast": fast, "slow": max(0, total - fast)}


def measure_mcp_tool_counts(root: str = ROOT) -> dict[str, int]:
    """Connect over stdio to both MCP servers and query real `list_tools` counts."""
    from mcp import ClientSession, StdioServerParameters
    from mcp.client.stdio import stdio_client

    async def _probe() -> dict[str, int]:
        counts: dict[str, int] = {}
        with tempfile.TemporaryDirectory(prefix="amber_cons_mcp_") as tmp_ws:
            env = {**os.environ, "AMBER_WORK": tmp_ws}
            for key, script in (("orchestrator_tools", "mcp_server.py"), ("specialist_tools", "specialists_mcp.py")):
                params = StdioServerParameters(command=sys.executable, args=[os.path.join(root, script)], env=env)
                async with stdio_client(params) as (r, w):
                    async with ClientSession(r, w) as sess:
                        await sess.initialize()
                        res = await sess.list_tools()
                        counts[key] = len(res.tools)
        return counts

    return asyncio.run(_probe())


def parse_demo_output(text: str) -> dict:
    """Extract emails sent, workspace total, duplicates, verifier ratios, and audit-chain rows."""
    m_sent = re.search(r"Emails actually sent:\s*(\d+);\s*duplicates:\s*(\d+)", text)
    emails_actually_sent = int(m_sent.group(1)) if m_sent else None
    duplicates = int(m_sent.group(2)) if m_sent else None

    ws_matches = re.findall(r"workspace total:\s*(\d+)\s*\|\s*duplicates:\s*(\d+)", text)
    workspace_total = int(ws_matches[-1][0]) if ws_matches else None
    ws_dupes_all_zero = all(int(d) == 0 for _, d in ws_matches)

    verifiers = [(int(p), int(c)) for p, c in re.findall(r"VERIFIED\s+(\d+)/(\d+)", text)]
    verifier_all_passed = bool(verifiers) and all(p == c for p, c in verifiers)

    chain_rows = [int(x) for x in re.findall(r"Audit chain:\s*intact\s*\((\d+)\s+rows\)", text)]
    audit_chain_rows = chain_rows[-1] if chain_rows else None

    return {
        "emails_actually_sent": emails_actually_sent,
        "workspace_total": workspace_total,
        "duplicates": duplicates if ws_dupes_all_zero else 1,
        "verifier_blocks": len(verifiers),
        "verifier_all_passed": verifier_all_passed,
        "audit_chain_rows": audit_chain_rows,
    }


def measure_offline_demo(root: str = ROOT) -> dict:
    """Run `run_demo.py --planner offline` in an isolated temp workspace and parse output."""
    with tempfile.TemporaryDirectory(prefix="amber_cons_demo_") as tmp_dir:
        ws_dir = os.path.join(tmp_dir, "workspace")
        out_dir = os.path.join(tmp_dir, "outputs")
        env = {**os.environ, "AMBER_WORK": ws_dir, "PYTHONIOENCODING": "utf-8", "PYTHONUTF8": "1"}
        p = subprocess.run(
            [sys.executable, os.path.join(root, "run_demo.py"), "--planner", "offline", "--out-dir", out_dir],
            cwd=root,
            env=env,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            check=True,
        )
        gt_eval_parent = os.path.join(os.path.dirname(tmp_dir), ".amber_eval")
        if os.path.isdir(gt_eval_parent):
            for entry in os.listdir(gt_eval_parent):
                if entry == os.path.basename(ws_dir):
                    shutil.rmtree(os.path.join(gt_eval_parent, entry), ignore_errors=True)
        return parse_demo_output(p.stdout + "\n" + p.stderr)


def parse_eval_md(text: str) -> dict:
    """Parse held-out and dev metrics, fabricated citations, and cost from `docs/EVAL.md`."""
    dev_off = re.search(r"\|\s*Offline\s*\(`offline-playbooks`\)\s*\|\s*(\d+)\s*\|.*?\|\s*(\d+)\s*\|", text)
    dev_live = re.search(r"\|\s*Live LLM\s*\([^)]*total\s*\$([\d.]+)\)\s*\|\s*(\d+)\s*\|.*?\|\s*(\d+)\s*\|\s*\$([\d.]+)\s*\|", text)
    ho_off = re.search(r"\|\s*Offline Held-Out\s*\([^)]*\)\s*\|\s*(\d+)\s*\|.*?\|\s*(\d+)\s*\|", text)
    ho_live = re.search(
        r"\|\s*Live LLM Held-Out\s*\([^)]*total\s*\$([\d.]+)\)\s*\|\s*(\d+)\s*\|\s*([\d./\s]+)\|\s*([\d./\s]+)\|\s*([\d./\s]+)\|\s*([\d.]+)\s*\|\s*([\d.]+)\s*\|\s*(\d+)\s*\|\s*\$([\d.]+)\s*\|\s*([\d.]+)s",
        text,
    )
    total_eval_runs = (
        (int(dev_off.group(1)) if dev_off else 0)
        + (int(dev_live.group(2)) if dev_live else 0)
        + (int(ho_off.group(1)) if ho_off else 0)
        + (int(ho_live.group(2)) if ho_live else 0)
    )
    fab_sum = (
        (int(dev_off.group(2)) if dev_off else 0)
        + (int(dev_live.group(3)) if dev_live else 0)
        + (int(ho_off.group(2)) if ho_off else 0)
        + (int(ho_live.group(8)) if ho_live else 0)
    )

    return {
        "total_eval_runs": total_eval_runs,
        "total_fabricated_citations": fab_sum,
        "held_out_scenarios": int(ho_live.group(2)) if ho_live else None,
        "held_out_live_total_cost": float(ho_live.group(1)) if ho_live else None,
        "held_out_live_avg_cost": float(ho_live.group(9)) if ho_live else None,
        "held_out_live_avg_time": float(ho_live.group(10)) if ho_live else None,
        "held_out_live_late_pr": ho_live.group(3).strip() if ho_live else "",
        "held_out_live_risk_pr": ho_live.group(4).strip() if ho_live else "",
        "held_out_live_short_pr": ho_live.group(5).strip() if ho_live else "",
        "held_out_live_abstain": float(ho_live.group(6)) if ho_live else None,
        "held_out_live_inj_recall": float(ho_live.group(7)) if ho_live else None,
        "held_out_live_fab_cites": int(ho_live.group(8)) if ho_live else None,
        "dev_live_total_cost": float(dev_live.group(1)) if dev_live else None,
    }


def parse_calibration_md(text: str) -> dict:
    """Parse offline and live Brier scores, scenario counts, prediction counts, and cost from `docs/CALIBRATION.md`."""
    m_off = re.search(
        r"Offline Suite\s*\([^)]*\):\*{0,2}\s*`(\d+)`\s*scenarios,\s*`(\d+)`\s*item predictions.*?Brier score\s*=\s*`([\d.]+)`",
        text,
        re.I,
    )
    m_live = re.search(
        r"Live LLM Suite\s*\([^)]*total\s*`\$([\d.]+)`\):\*{0,2}\s*`(\d+)`\s*scenarios,\s*`(\d+)`\s*item predictions.*?Brier score\s*=\s*`([\d.]+)`",
        text,
        re.I,
    )
    return {
        "offline_scenarios": int(m_off.group(1)) if m_off else None,
        "offline_predictions": int(m_off.group(2)) if m_off else None,
        "offline_brier": float(m_off.group(3)) if m_off else None,
        "live_cost_usd": float(m_live.group(1)) if m_live else None,
        "live_scenarios": int(m_live.group(2)) if m_live else None,
        "live_predictions": int(m_live.group(3)) if m_live else None,
        "live_brier": float(m_live.group(4)) if m_live else None,
    }


def extract_pptx_text(pptx_path: str) -> str:
    """Extract all slide shape and table text from a `.pptx` deck using `python-pptx`."""
    from pptx import Presentation

    prs = Presentation(pptx_path)
    chunks: list[str] = []
    for idx, slide in enumerate(prs.slides, 1):
        lines: list[str] = [f"--- SLIDE {idx} ---"]
        for sh in slide.shapes:
            if sh.has_text_frame:
                t = sh.text_frame.text.strip().replace("\n", " | ")
                if t:
                    lines.append(t)
            if sh.has_table:
                for row in sh.table.rows:
                    rt = " || ".join(c.text.strip().replace("\n", " ") for c in row.cells)
                    if rt.strip():
                        lines.append(rt)
        chunks.append("\n".join(lines))
    return "\n".join(chunks)


def _row(claim: str, source: str, expected, found, status: str) -> dict:
    return {
        "claim": claim,
        "source": source,
        "expected": str(expected),
        "found": str(found),
        "status": status,
    }


def compare_claims(
    truth: dict,
    readme_text: str,
    judge_text: str,
    verif_text: str,
    deck_text: str | None = None,
) -> list[dict]:
    """Compare computed ground truth metrics against README, docs, and optional pitch deck text."""
    rows: list[dict] = []
    tests_total = truth["tests"]["total"]
    tests_fast = truth["tests"]["fast"]
    tests_slow = truth["tests"]["slow"]
    orch_tools = truth["mcp"]["orchestrator_tools"]
    spec_tools = truth["mcp"]["specialist_tools"]
    demo = truth["demo"]
    ev = truth["eval"]
    cal = truth["calibration"]

    # --- README.md checks ---
    m_rm_total = re.search(r"Test suite \(`(\d+)` total", readme_text)
    val = int(m_rm_total.group(1)) if m_rm_total else None
    rows.append(_row("Total test count", "README.md (How to Run)", tests_total, val, "PASS" if val == tests_total else "MISMATCH"))

    m_rm_tree = re.search(r"tests/\s+#\s*(\d+)\s+automated tests\s*\((\d+)\s+fast\s*\+\s*(\d+)\s+@pytest\.mark\.slow", readme_text)
    if m_rm_tree:
        t_tot, t_f, t_s = int(m_rm_tree.group(1)), int(m_rm_tree.group(2)), int(m_rm_tree.group(3))
        rows.append(_row("Fast/slow test breakdown", "README.md (Layout)", f"{tests_total} ({tests_fast}+{tests_slow})", f"{t_tot} ({t_f}+{t_s})", "PASS" if (t_tot, t_f, t_s) == (tests_total, tests_fast, tests_slow) else "MISMATCH"))
    else:
        rows.append(_row("Fast/slow test breakdown", "README.md (Layout)", f"{tests_total} ({tests_fast}+{tests_slow})", "missing", "MISMATCH"))

    m_rm_mcp = re.search(r"mcp_server\.py`\s+(\d+)\s+tools\s*\+\s*`specialists_mcp\.py`\s+(\d+)\s+specialist tools", readme_text)
    if m_rm_mcp:
        mo, ms = int(m_rm_mcp.group(1)), int(m_rm_mcp.group(2))
        rows.append(_row("MCP tool counts", "README.md (How to Run)", f"{orch_tools} + {spec_tools}", f"{mo} + {ms}", "PASS" if (mo, ms) == (orch_tools, spec_tools) else "MISMATCH"))
    else:
        rows.append(_row("MCP tool counts", "README.md (How to Run)", f"{orch_tools} + {spec_tools}", "missing", "MISMATCH"))

    m_rm_demo = re.search(r"`(\d+)` workspace emails across Jobs.*?`(\d+)` dupes.*?Audit chain: intact \((\d+) rows\)", readme_text)
    if m_rm_demo:
        d_ws, d_du, d_ch = int(m_rm_demo.group(1)), int(m_rm_demo.group(2)), int(m_rm_demo.group(3))
        exp = f"{demo['workspace_total']} emails, {demo['duplicates']} dupes, {demo['audit_chain_rows']} rows"
        fnd = f"{d_ws} emails, {d_du} dupes, {d_ch} rows"
        rows.append(_row("Offline demo summary", "README.md (Models table)", exp, fnd, "PASS" if exp == fnd else "MISMATCH"))
    else:
        rows.append(_row("Offline demo summary", "README.md (Models table)", f"{demo['workspace_total']} emails / {demo['audit_chain_rows']} rows", "missing", "MISMATCH"))

    m_rm_fab = re.search(r"(\d+) fabricated citations across (\d+) eval runs", readme_text)
    if m_rm_fab:
        fc, ec = int(m_rm_fab.group(1)), int(m_rm_fab.group(2))
        rows.append(_row("Zero fabricated cites across evals", "README.md (Hero)", f"{ev['total_fabricated_citations']} / {ev['total_eval_runs']}", f"{fc} / {ec}", "PASS" if (fc, ec) == (ev["total_fabricated_citations"], ev["total_eval_runs"]) else "MISMATCH"))
    else:
        rows.append(_row("Zero fabricated cites across evals", "README.md (Hero)", f"{ev['total_fabricated_citations']} / {ev['total_eval_runs']}", "missing", "MISMATCH"))

    m_rm_ho = re.search(r"Held-Out Eval \(`Seeds 20\.\.39`.*?`(\d+)` seeds.*?avg \(`\$([\d.]+)` total\)", readme_text)
    if not m_rm_ho:
        m_rm_ho_alt = re.search(r"20-Scenario Held-Out Eval.*?(\d+) seeds.*?avg \(`\$([\d.]+)` total\)", readme_text)
        m_rm_ho = m_rm_ho_alt
    if m_rm_ho:
        n_s, tot_usd = int(m_rm_ho.group(1)), float(m_rm_ho.group(2))
        ok_ho = (n_s == ev["held_out_scenarios"]) and abs(tot_usd - (ev["held_out_live_total_cost"] or 0.0)) < 1e-4
        rows.append(_row("Held-out live scenarios & cost", "README.md (Models table)", f"{ev['held_out_scenarios']} / ${ev['held_out_live_total_cost']:.4f}", f"{n_s} / ${tot_usd:.4f}", "PASS" if ok_ho else "MISMATCH"))
    else:
        rows.append(_row("Held-out live scenarios & cost", "README.md (Models table)", f"{ev['held_out_scenarios']} / ${ev['held_out_live_total_cost']:.4f}", "missing", "MISMATCH"))

    m_rm_brier = re.search(r"Live Brier `([\d.]+)` \(`\d+` preds\);\s*Offline Brier `([\d.]+)`", readme_text)
    if m_rm_brier:
        lb, ob = float(m_rm_brier.group(1)), float(m_rm_brier.group(2))
        ok_b = abs(lb - (cal["live_brier"] or 0.0)) < 1e-4 and abs(ob - (cal["offline_brier"] or 0.0)) < 1e-4
        rows.append(_row("Calibration Brier (live/offline)", "README.md (Models table)", f"{cal['live_brier']:.4f} / {cal['offline_brier']:.4f}", f"{lb:.4f} / {ob:.4f}", "PASS" if ok_b else "MISMATCH"))
    else:
        rows.append(_row("Calibration Brier (live/offline)", "README.md (Models table)", f"{cal['live_brier']:.4f} / {cal['offline_brier']:.4f}", "missing", "MISMATCH"))

    # --- docs/JUDGE_GUIDE.md checks ---
    m_jg_tests = re.search(r"`(\d+)` automated tests", judge_text)
    val_jg_tests = int(m_jg_tests.group(1)) if m_jg_tests else None
    rows.append(_row("Total test count", "docs/JUDGE_GUIDE.md", tests_total, val_jg_tests, "PASS" if val_jg_tests == tests_total else "MISMATCH"))

    m_jg_eval = re.search(r"`0` fabricated citations across all `(\d+)` eval runs", judge_text)
    val_jg_eval = int(m_jg_eval.group(1)) if m_jg_eval else None
    rows.append(_row("Eval run total", "docs/JUDGE_GUIDE.md", ev["total_eval_runs"], val_jg_eval, "PASS" if val_jg_eval == ev["total_eval_runs"] else "MISMATCH"))

    m_jg_brier = re.search(r"empirical Brier `([\d.]+)` offline / `([\d.]+)` live", judge_text)
    if m_jg_brier:
        job_ob, job_lb = float(m_jg_brier.group(1)), float(m_jg_brier.group(2))
        ok_jb = abs(job_ob - (cal["offline_brier"] or 0.0)) < 1e-4 and abs(job_lb - (cal["live_brier"] or 0.0)) < 1e-4
        rows.append(_row("Calibration Brier (offline/live)", "docs/JUDGE_GUIDE.md", f"{cal['offline_brier']:.4f} / {cal['live_brier']:.4f}", f"{job_ob:.4f} / {job_lb:.4f}", "PASS" if ok_jb else "MISMATCH"))
    else:
        rows.append(_row("Calibration Brier (offline/live)", "docs/JUDGE_GUIDE.md", f"{cal['offline_brier']:.4f} / {cal['live_brier']:.4f}", "missing", "MISMATCH"))

    # --- docs/VERIFICATION.md checks ---
    m_vr_tests = re.search(r"python -m pytest -q tests`\):\*\* \*\*`(\d+) passed`\*\*.*?`(\d+) passed, (\d+) deselected", verif_text)
    if m_vr_tests:
        vt, vf, vs = int(m_vr_tests.group(1)), int(m_vr_tests.group(2)), int(m_vr_tests.group(3))
        rows.append(_row("Full/fast/slow test counts", "docs/VERIFICATION.md", f"{tests_total} ({tests_fast}/{tests_slow})", f"{vt} ({vf}/{vs})", "PASS" if (vt, vf, vs) == (tests_total, tests_fast, tests_slow) else "MISMATCH"))
    else:
        rows.append(_row("Full/fast/slow test counts", "docs/VERIFICATION.md", f"{tests_total} ({tests_fast}/{tests_slow})", "missing", "MISMATCH"))

    m_vr_demo = re.search(r"Emails actually sent: (\d+); duplicates: (\d+)` \(`(\d+)` workspace emails.*?Audit chain: intact \((\d+) rows\)", verif_text)
    if m_vr_demo:
        ve, vd, vw, vc = int(m_vr_demo.group(1)), int(m_vr_demo.group(2)), int(m_vr_demo.group(3)), int(m_vr_demo.group(4))
        exp_vd = f"{demo['emails_actually_sent']}/{demo['workspace_total']} emails, {demo['duplicates']} dupes, {demo['audit_chain_rows']} rows"
        fnd_vd = f"{ve}/{vw} emails, {vd} dupes, {vc} rows"
        rows.append(_row("Offline demo & audit chain", "docs/VERIFICATION.md", exp_vd, fnd_vd, "PASS" if exp_vd == fnd_vd else "MISMATCH"))
    else:
        rows.append(_row("Offline demo & audit chain", "docs/VERIFICATION.md", f"{demo['emails_actually_sent']}/{demo['workspace_total']} emails, {demo['audit_chain_rows']} rows", "missing", "MISMATCH"))

    m_vr_mcp = re.search(r"\*\*`(\d+)` orchestrator tools\*\* \+ \*\*`(\d+)` specialist tools\*\*", verif_text)
    if m_vr_mcp:
        vo, vs = int(m_vr_mcp.group(1)), int(m_vr_mcp.group(2))
        rows.append(_row("MCP tool counts", "docs/VERIFICATION.md", f"{orch_tools} + {spec_tools}", f"{vo} + {vs}", "PASS" if (vo, vs) == (orch_tools, spec_tools) else "MISMATCH"))
    else:
        rows.append(_row("MCP tool counts", "docs/VERIFICATION.md", f"{orch_tools} + {spec_tools}", "missing", "MISMATCH"))

    # --- docs/Amber_Computer_Pitch.pptx deck checks ---
    if deck_text is not None:
        m_dk_tests = re.search(r"(\d+)\s*\|\s*tests passing", deck_text, re.I)
        d_tests = int(m_dk_tests.group(1)) if m_dk_tests else None
        rows.append(_row("Tests passing (Deck Slide 9)", "docs/Amber_Computer_Pitch.pptx", tests_total, d_tests, "PASS" if d_tests == tests_total else "MISMATCH"))

        m_dk_ho = re.search(r"(\d+)\s*/\s*(\d+)\s*\|\s*live held-out scenarios", deck_text, re.I)
        d_ho = int(m_dk_ho.group(1)) if m_dk_ho else None
        rows.append(_row("Held-out scenario count (Deck Slide 9)", "docs/Amber_Computer_Pitch.pptx", ev["held_out_scenarios"], d_ho, "PASS" if d_ho == ev["held_out_scenarios"] else "MISMATCH"))

        m_dk_hocost = re.search(r"Held-out live run:\s*\d+\s*scenarios,\s*\$([\d.]+)\s*total", deck_text, re.I)
        d_hocost = float(m_dk_hocost.group(1)) if m_dk_hocost else None
        ok_hocost = d_hocost is not None and abs(d_hocost - (ev["held_out_live_total_cost"] or 0.0)) < 1e-3
        rows.append(_row("Held-out live cost (Deck Slide 9)", "docs/Amber_Computer_Pitch.pptx", f"${ev['held_out_live_total_cost']:.4f}", f"${d_hocost:.2f}" if d_hocost is not None else "missing", "PASS" if ok_hocost else "MISMATCH"))

        m_dk_fab = re.search(r"(\d+)\s*\|\s*fabricated citations", deck_text, re.I)
        d_fab = int(m_dk_fab.group(1)) if m_dk_fab else None
        rows.append(_row("Fabricated citations (Deck Slide 9)", "docs/Amber_Computer_Pitch.pptx", ev["held_out_live_fab_cites"], d_fab, "PASS" if d_fab == ev["held_out_live_fab_cites"] else "MISMATCH"))

        m_dk_emails = re.search(r"(?:Outcome:|Offline demo:)\s*(\d+)\s+emails sent,\s*(\d+)\s+duplicates", deck_text, re.I)
        if m_dk_emails:
            d_em, d_dup = int(m_dk_emails.group(1)), int(m_dk_emails.group(2))
            ok_em = (d_em == demo["emails_actually_sent"] and d_dup == demo["duplicates"])
            rows.append(_row("Offline demo emails sent (Deck Slides 7 & 9)", "docs/Amber_Computer_Pitch.pptx", f"{demo['emails_actually_sent']} sent ({demo['workspace_total']} ws), {demo['duplicates']} dupes", f"{d_em} sent, {d_dup} dupes", "PASS" if ok_em else "MISMATCH"))
        else:
            rows.append(_row("Offline demo emails sent (Deck Slides 7 & 9)", "docs/Amber_Computer_Pitch.pptx", f"{demo['emails_actually_sent']} sent", "missing", "MISMATCH"))

        m_dk_mcp = re.search(r"(\d+)\s+MCP\s+tools", deck_text, re.I)
        d_mcp = int(m_dk_mcp.group(1)) if m_dk_mcp else None
        has_in_process_claim = bool(re.search(r"Specialists run in-process, not as separate", deck_text, re.I))
        mcp_found = f"{d_mcp} orchestrator" + ("; Slide 10 says specialists in-process" if has_in_process_claim else "")
        mcp_ok = (d_mcp == orch_tools) and not has_in_process_claim and str(spec_tools) in deck_text
        rows.append(_row("MCP tool counts (Deck Slides 4, 9, 10)", "docs/Amber_Computer_Pitch.pptx", f"{orch_tools} orchestrator + {spec_tools} specialist", mcp_found, "PASS" if mcp_ok else "MISMATCH"))

        m_dk_brier = re.search(r"Brier[^\d]*([\d.]+)", deck_text, re.I)
        d_brier = m_dk_brier.group(1) if m_dk_brier else "not reported in deck"
        rows.append(_row("Calibration Brier (Deck)", "docs/Amber_Computer_Pitch.pptx", f"live {cal['live_brier']:.4f} / offline {cal['offline_brier']:.4f}", d_brier, "MISMATCH" if not m_dk_brier else "PASS"))

    return rows


def format_table(rows: list[dict]) -> str:
    cols = ("Claim", "Source", "Computed Truth", "Value Found", "Status")
    widths = [
        max(len(cols[0]), *(len(r["claim"]) for r in rows)),
        max(len(cols[1]), *(len(r["source"]) for r in rows)),
        max(len(cols[2]), *(len(r["expected"]) for r in rows)),
        max(len(cols[3]), *(len(r["found"]) for r in rows)),
        max(len(cols[4]), *(len(r["status"]) for r in rows)),
    ]

    def fmt_line(vals: tuple[str, ...]) -> str:
        return " | ".join(v.ljust(w) for v, w in zip(vals, widths))

    sep = "-+-".join("-" * w for w in widths)
    out = [fmt_line(cols), sep]
    for r in rows:
        out.append(fmt_line((r["claim"], r["source"], r["expected"], r["found"], r["status"])))
    return "\n".join(out)


def run_check(root: str = ROOT, include_deck: bool = True) -> tuple[dict, list[dict]]:
    truth = {
        "tests": measure_pytest_counts(root),
        "mcp": measure_mcp_tool_counts(root),
        "demo": measure_offline_demo(root),
        "eval": parse_eval_md(open(os.path.join(root, "docs", "EVAL.md"), encoding="utf-8").read()),
        "calibration": parse_calibration_md(open(os.path.join(root, "docs", "CALIBRATION.md"), encoding="utf-8").read()),
        "deck_skip_reason": None,
    }
    readme_text = open(os.path.join(root, "README.md"), encoding="utf-8").read()
    judge_text = open(os.path.join(root, "docs", "JUDGE_GUIDE.md"), encoding="utf-8").read()
    verif_text = open(os.path.join(root, "docs", "VERIFICATION.md"), encoding="utf-8").read()
    deck_text = None
    pptx_path = os.path.join(root, "docs", "Amber_Computer_Pitch.pptx")
    if include_deck and os.path.exists(pptx_path):
        try:
            deck_text = extract_pptx_text(pptx_path)
        except ImportError as exc:
            truth["deck_skip_reason"] = f"python-pptx not installed ({exc})"
            deck_text = None
        except Exception as exc:
            truth["deck_skip_reason"] = f"could not parse {os.path.basename(pptx_path)} ({type(exc).__name__}: {exc})"
            deck_text = None

    rows = compare_claims(truth, readme_text, judge_text, verif_text, deck_text=deck_text)
    return truth, rows


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Verify docs & pitch deck metric consistency against computed sources.")
    ap.add_argument("--repo-only", action="store_true", help="Check README.md and docs/*.md only (skip user-maintained .pptx deck)")
    ap.add_argument(
        "--require-deck",
        action="store_true",
        help="Exit nonzero if docs/Amber_Computer_Pitch.pptx exists but cannot be imported or parsed",
    )
    ap.add_argument("--json", action="store_true", help="Output structured JSON")
    args = ap.parse_args(argv)
    if args.repo_only and args.require_deck:
        ap.error("--repo-only and --require-deck cannot be used together")

    truth, rows = run_check(ROOT, include_deck=not args.repo_only)
    mismatches = [r for r in rows if r["status"] != "PASS"]
    deck_skip = truth.get("deck_skip_reason")
    if args.json:
        payload = {"truth": truth, "checks": rows, "mismatches": len(mismatches)}
        if deck_skip:
            payload["deck_warning"] = f"DECK CHECK SKIPPED: {deck_skip}"
        print(json.dumps(payload, indent=2))
    else:
        if deck_skip:
            print(f"DECK CHECK SKIPPED: {deck_skip}")
        print(format_table(rows))
        print(f"\nSummary: {len(rows) - len(mismatches)}/{len(rows)} PASS, {len(mismatches)} MISMATCH")
    if mismatches or (args.require_deck and deck_skip):
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
