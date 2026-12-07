"""Tests for `python -m amber doctor` environment and audit-chain diagnostics."""
import json
import sqlite3
import sys

import pytest

from amber import cli, dataset, doctor, state
from amber.agent import Agent
from amber.planner import OfflinePlanner


@pytest.fixture
def doc_ws(tmp_path, monkeypatch):
    monkeypatch.setenv("AMBER_WORK", str(tmp_path))
    dataset.reset_workspace()
    state.init()
    return tmp_path


def test_doctor_cli_json_and_never_leaks_secrets(doc_ws, monkeypatch, capsys):
    secret = "AIzaTestFakeSecretValueNeverLeak99"
    monkeypatch.setenv("GEMINI_API_KEY", secret)

    monkeypatch.setattr(sys, "argv", ["amber", "doctor", "--json"])
    cli.main()
    raw = capsys.readouterr().out
    assert secret not in raw
    payload = json.loads(raw)
    assert payload["ok"] is True
    assert payload["status"] == "pass"
    checks = {c["name"]: c for c in payload["checks"]}
    assert checks["python"]["status"] == "pass"
    assert checks["dependencies"]["status"] in ("pass", "info")
    assert checks["providers"]["configured"]["GEMINI_API_KEY"] == "set"
    assert checks["providers"]["status"] == "pass"
    assert checks["workspace"]["writable"] is True
    assert checks["mcp_entrypoints"]["status"] == "pass"
    assert checks["audit_chain"]["status"] == "pass"

    monkeypatch.setattr(sys, "argv", ["amber", "doctor"])
    cli.main()
    text_out = capsys.readouterr().out
    assert "AMBER DOCTOR | Status: PASS" in text_out
    assert secret not in text_out


def test_doctor_missing_optional_deps_and_missing_api_key_are_info_and_overall_pass(doc_ws, monkeypatch):
    for var in ("GEMINI_API_KEY", "GOOGLE_API_KEY", "ANTHROPIC_API_KEY", "OPENAI_API_KEY", "AMBER_OLLAMA_MODEL", "OLLAMA_MODEL", "AMBER_PROVIDER"):
        monkeypatch.delenv(var, raising=False)
    # Simulate an optional package missing even if installed locally
    monkeypatch.setattr(doctor.importlib.util, "find_spec", lambda mod: None if mod == "rich" else object())

    res = doctor.run_doctor(work_dir=str(doc_ws))
    assert res["ok"] is True
    assert res["status"] == "pass"
    checks = {c["name"]: c for c in res["checks"]}
    assert checks["dependencies"]["status"] == "info"
    assert checks["providers"]["status"] == "info"
    assert res["counts"]["warn"] == 0 and res["counts"]["fail"] == 0
    txt = doctor.format_doctor_report(res)
    assert "AMBER DOCTOR | Status: PASS" in txt
    assert "[INFO] dependencies" in txt
    assert "[INFO] providers" in txt


def test_doctor_detects_tampered_audit_chain_and_exits_nonzero(doc_ws, monkeypatch, capsys):
    job = Agent(OfflinePlanner).start_job("Test doctor audit check")
    act, _ = state.new_action(job, "read_inbox", {}, "probe", key_args=None)
    state.update_action(act["id"], status="done", result={"ok": True}, sources=[])

    # Tamper directly in SQLite to corrupt the hash chain
    dbp = doc_ws / "amber_state.db"
    con = sqlite3.connect(dbp)
    con.execute("UPDATE actions SET reason='tampered' WHERE id=?", (act["id"],))
    con.commit()
    con.close()

    res = doctor.run_doctor(work_dir=str(doc_ws))
    assert res["ok"] is False
    assert res["status"] == "fail"
    checks = {c["name"]: c for c in res["checks"]}
    assert checks["audit_chain"]["status"] == "fail"

    monkeypatch.setattr(sys, "argv", ["amber", "doctor"])
    with pytest.raises(SystemExit) as exc:
        cli.main()
    assert exc.value.code == 1
    out = capsys.readouterr().out
    assert "[FAIL] audit_chain" in out


def test_cli_version_flag(monkeypatch, capsys):
    monkeypatch.setattr(sys, "argv", ["amber", "--version"])
    with pytest.raises(SystemExit) as exc:
        cli.main()
    assert exc.value.code == 0
    assert capsys.readouterr().out.strip() == "amber 0.2.0"
