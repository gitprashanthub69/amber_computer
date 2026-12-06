"""Environment, dependency, workspace, MCP entrypoint, and audit-chain health diagnostics."""
import ast
import importlib.util
import os
import shutil
import sys
import tempfile

from . import config, state


_REQUIRED_MODS = (
    ("pypdf", "pypdf"),
    ("mcp", "mcp"),
    ("python-dotenv", "dotenv"),
    ("pytest", "pytest"),
)
_OPTIONAL_MODS = (
    ("jsonschema", "jsonschema"),
    ("openpyxl", "openpyxl"),
    ("rich", "rich"),
    ("playwright", "playwright"),
)
_PROVIDER_VARS = ("GEMINI_API_KEY", "ANTHROPIC_API_KEY", "OPENAI_API_KEY", "AMBER_OLLAMA_MODEL")


def _check_python() -> dict:
    ver = f"{sys.version_info.major}.{sys.version_info.minor}.{sys.version_info.micro}"
    ok = sys.version_info >= (3, 10)
    return {
        "name": "python",
        "status": "pass" if ok else "fail",
        "detail": f"Python {ver} ({'>= 3.10 ok' if ok else 'requires >= 3.10'})",
        "version": ver,
    }


def _check_dependencies() -> dict:
    req = {pkg: bool(importlib.util.find_spec(mod)) for pkg, mod in _REQUIRED_MODS}
    opt = {pkg: bool(importlib.util.find_spec(mod)) for pkg, mod in _OPTIONAL_MODS}
    missing_req = [pkg for pkg, present in req.items() if not present]
    missing_opt = [pkg for pkg, present in opt.items() if not present]
    if missing_req:
        status = "fail"
        detail = f"missing required: {', '.join(missing_req)}"
    elif missing_opt:
        status = "info"
        detail = f"all core deps installed; optional missing: {', '.join(missing_opt)}"
    else:
        status = "pass"
        detail = "all required and optional dependencies installed"
    return {
        "name": "dependencies",
        "status": status,
        "detail": detail,
        "required": req,
        "optional": opt,
    }


def _check_providers() -> dict:
    configured = {
        var: ("set" if bool((os.environ.get(var) or "").strip()) else "unset")
        for var in _PROVIDER_VARS
    }
    try:
        prov = config.resolve_provider()
        model = config.model_for(prov) if prov else None
    except Exception:
        prov, model = None, None
    active_vars = [k for k, v in configured.items() if v == "set"]
    if prov:
        detail = f"active provider {prov} ({model}); env keys set: {', '.join(active_vars) or prov}"
        status = "pass"
    else:
        detail = "no live LLM key set (offline planner works; set GEMINI/ANTHROPIC/OPENAI key for live mode)"
        status = "info"
    return {
        "name": "providers",
        "status": status,
        "detail": detail,
        "active_provider": prov,
        "active_model": model,
        "configured": configured,
    }


def _check_workspace(work_dir: str) -> dict:
    writable = False
    free_mb = 0
    err = ""
    try:
        os.makedirs(work_dir, exist_ok=True)
        fd, probe = tempfile.mkstemp(prefix=".doctor_", dir=work_dir)
        os.close(fd)
        os.unlink(probe)
        writable = True
        free_mb = int(shutil.disk_usage(work_dir).free // (1024 * 1024))
    except Exception as exc:
        err = f"{type(exc).__name__}: {exc}"

    if not writable:
        status = "fail"
        detail = f"workspace not writable ({work_dir}): {err}"
    elif free_mb < 20:
        status = "warn"
        detail = f"workspace writable ({work_dir}), low free disk ({free_mb} MB)"
    else:
        status = "pass"
        detail = f"workspace writable ({work_dir}), {free_mb} MB free"
    return {
        "name": "workspace",
        "status": status,
        "detail": detail,
        "work_dir": work_dir,
        "writable": writable,
        "free_mb": free_mb,
    }


def _check_mcp_entrypoints() -> dict:
    results = {}
    errors = []
    for fname in ("mcp_server.py", "specialists_mcp.py"):
        fpath = os.path.join(config.ROOT, fname)
        if not os.path.isfile(fpath):
            results[fname] = "missing"
            errors.append(f"{fname} missing")
            continue
        try:
            with open(fpath, encoding="utf-8") as f:
                ast.parse(f.read(), filename=fpath)
            results[fname] = "ok"
        except Exception as exc:
            results[fname] = f"syntax error: {exc}"
            errors.append(f"{fname} invalid")
    ok = not errors
    return {
        "name": "mcp_entrypoints",
        "status": "pass" if ok else "fail",
        "detail": "mcp_server.py and specialists_mcp.py ready" if ok else "; ".join(errors),
        "entrypoints": results,
    }


def _check_audit_chain(work_dir: str) -> dict:
    chain = state.verify_action_chain(work_dir=work_dir)
    ok = bool(chain.get("ok"))
    return {
        "name": "audit_chain",
        "status": "pass" if ok else "fail",
        "detail": str(chain.get("status_label") or ("intact" if ok else "broken")),
        "ok": ok,
        "checked_rows": int(chain.get("checked_rows") or 0),
        "head_hash": chain.get("head_hash") or "",
    }


def run_doctor(work_dir: str | None = None) -> dict:
    """Run non-destructive environment, dependency, workspace, MCP, and audit checks."""
    wd = work_dir or config.work()
    checks = [
        _check_python(),
        _check_dependencies(),
        _check_providers(),
        _check_workspace(wd),
        _check_mcp_entrypoints(),
        _check_audit_chain(wd),
    ]
    counts = {"pass": 0, "info": 0, "warn": 0, "fail": 0}
    for c in checks:
        st = c["status"]
        counts[st] = counts.get(st, 0) + 1
    overall = "fail" if counts["fail"] else ("warn" if counts["warn"] else "pass")
    return {
        "ok": counts["fail"] == 0,
        "status": overall,
        "counts": counts,
        "summary": f"{len(checks)} checks: {counts['pass']} pass, {counts['info']} info, {counts['warn']} warn, {counts['fail']} fail",
        "checks": checks,
    }


def format_doctor_report(rep: dict) -> str:
    """Format diagnostic checks as a concise terminal checklist."""
    lines = [
        f"AMBER DOCTOR | Status: {rep['status'].upper()} | {rep['summary']}",
        "-" * 76,
    ]
    for c in rep.get("checks") or []:
        tag = c["status"].upper().ljust(4)
        lines.append(f"[{tag}] {c['name']:<16} {c['detail']}")
    lines.append("-" * 76)
    return "\n".join(lines)
