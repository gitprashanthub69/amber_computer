"""Configuration: workspace paths, simulated calendar, multi-provider LLM defaults, and cost estimates."""
import os
import datetime as dt

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
try:
    from dotenv import load_dotenv
    load_dotenv(os.path.join(ROOT, ".env"), override=False)
except ImportError:
    pass

START = dt.date(2026, 12, 1)  # simulated day 0

DEFAULT_MODELS = {
    "anthropic": "claude-sonnet-4-5",
    "gemini": "gemini-3.5-flash-lite",
    "openai": "gpt-4o-mini",
    "ollama": "qwen2.5:7b",
}

# Approximate USD per 1M (input, output) tokens for quick run-cost estimates.
PRICING_PER_M = {
    "claude-sonnet-4-5": (3.0, 15.0),
    "claude-sonnet-5-5": (3.0, 15.0),
    "claude-3-7-sonnet": (3.0, 15.0),
    "gemini-3.5-flash-lite": (0.10, 0.40),
    "gemini-3.5-flash": (0.30, 2.50),
    "gemini-3.1-flash-lite": (0.10, 0.40),
    "gemini-3-flash": (0.50, 3.00),
    "gemini-2.5-flash": (0.30, 2.50),
    "gemini-2.5-pro": (1.25, 10.0),
    "gpt-4o-mini": (0.15, 0.60),
    "gpt-4o": (2.50, 10.0),
    "gpt-4.1": (2.0, 8.0),
}

MODEL = os.environ.get("AMBER_MODEL", DEFAULT_MODELS["anthropic"])
OLLAMA_BASE_URL = os.environ.get("OLLAMA_BASE_URL", "http://127.0.0.1:11434/v1")


def resolve_provider(explicit=None) -> str | None:
    """Return configured LLM provider ('anthropic'|'gemini'|'openai'|'ollama'), or None if unconfigured."""
    p = (explicit or os.environ.get("AMBER_PROVIDER", "auto")).strip().lower()
    if p in DEFAULT_MODELS:
        return p
    if os.environ.get("ANTHROPIC_API_KEY"):
        return "anthropic"
    if os.environ.get("GEMINI_API_KEY") or os.environ.get("GOOGLE_API_KEY"):
        return "gemini"
    if os.environ.get("OPENAI_API_KEY"):
        return "openai"
    if os.environ.get("AMBER_OLLAMA_MODEL") or os.environ.get("OLLAMA_MODEL"):
        return "ollama"
    return None


def model_for(provider: str) -> str:
    """Return active model name for a provider, honoring AMBER_MODEL or AMBER_OLLAMA_MODEL overrides."""
    if os.environ.get("AMBER_MODEL"):
        return os.environ["AMBER_MODEL"]
    if provider == "ollama":
        return os.environ.get("AMBER_OLLAMA_MODEL") or os.environ.get("OLLAMA_MODEL") or DEFAULT_MODELS["ollama"]
    return DEFAULT_MODELS.get(provider, DEFAULT_MODELS["anthropic"])


def estimate_cost(provider: str, model: str, input_tokens: int, output_tokens: int) -> float:
    """Estimate run cost in USD from token counts (0.0 for local Ollama)."""
    if provider == "ollama":
        return 0.0
    for key, (cin, cout) in PRICING_PER_M.items():
        if key in (model or ""):
            return round((input_tokens * cin + output_tokens * cout) / 1_000_000, 6)
    return round((input_tokens * 3.0 + output_tokens * 15.0) / 1_000_000, 6)


def work() -> str:
    """Return active workspace directory path."""
    return os.environ.get("AMBER_WORK", os.path.join(ROOT, "workspace"))


def db_path() -> str:
    """Return SQLite state database path inside the active workspace."""
    return os.path.join(work(), "amber_state.db")


def ground_truth_path(dest: str | None = None) -> str:
    """Return external path for ground_truth.json outside the agent-readable workspace."""
    abs_dest = os.path.abspath(dest or work())
    name = os.path.basename(abs_dest) or "default"
    base = os.environ.get("AMBER_EVAL_DIR")
    eval_root = os.path.abspath(base) if base else os.path.join(os.path.dirname(abs_dest), ".amber_eval")
    return os.path.join(eval_root, name, "ground_truth.json")


def date_of(day: int) -> dt.date:
    """Convert simulated day offset to calendar date."""
    return START + dt.timedelta(days=day)


def day_of(date_str: str) -> int:
    """Convert ISO YYYY-MM-DD date string to simulated day offset."""
    return (dt.date.fromisoformat(date_str) - START).days


HOLIDAYS = frozenset({
    "2026-12-25", "2027-01-01", "2027-01-18", "2027-02-15",
    "2027-05-31", "2027-07-05", "2027-09-06", "2027-11-25",
    "2027-12-24", "2027-12-25",
})


def working_days_between(d1: dt.date, d2: dt.date, holidays: frozenset[str] | set[str] | None = None) -> tuple[int, int]:
    """Return signed working-day delta (d2 - d1) excluding weekends and holidays, plus holiday count skipped."""
    hol = HOLIDAYS if holidays is None else holidays
    if d1 == d2:
        return 0, 0
    step = 1 if d2 > d1 else -1
    cur = d1
    work_cnt = 0
    hol_cnt = 0
    while cur != d2:
        cur = cur + dt.timedelta(days=step)
        if cur.weekday() < 5:
            if cur.isoformat() in hol:
                hol_cnt += 1
            else:
                work_cnt += step
    return work_cnt, hol_cnt
