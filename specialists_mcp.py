"""Standalone specialist MCP server (stdio) for Track 1.2 + 1.3 distributed specialist calls.
Run: python specialists_mcp.py   |   Enable Amber MCP routing: AMBER_SPECIALISTS_MCP=1"""
import os
import sys
from mcp.server.fastmcp import FastMCP
from amber import config, dataset, specialists, state

mcp = FastMCP("amber-specialists")


def _ensure_ready():
    work = config.work()
    if not os.path.exists(os.path.join(work, "submittals.csv")) or not os.path.exists(os.path.join(work, "quotes.csv")):
        dataset.reset_workspace()
    state.init()


@mcp.tool()
def schedule_risk(submittal_ids: list[str] | None = None, package_id: str = "", use_working_days: bool = False) -> dict:
    """Evaluate schedule float and delivery risk for open or selected submittals."""
    _ensure_ready()
    payload = {"use_working_days": bool(use_working_days)}
    if submittal_ids:
        payload["submittal_ids"] = list(submittal_ids)
    if package_id:
        payload["package_id"] = str(package_id)
    return specialists.schedule_risk(payload)


@mcp.tool()
def delivery_shortfall() -> dict:
    """Reconcile site deliveries against purchase orders without guessing orphan references or UOM conversions."""
    _ensure_ready()
    return specialists.delivery_shortfall({})


@mcp.tool()
def spec_compliance(package_id: str = "PKG-SG480", quote_ids: list[str] | None = None) -> dict:
    """Compare vendor quotes (CSV + PDF specs) against mandatory project specifications."""
    _ensure_ready()
    payload = {"package_id": str(package_id or "")}
    if quote_ids:
        payload["quote_ids"] = list(quote_ids)
    return specialists.spec_compliance(payload)


@mcp.tool()
def bid_and_lead_time(package_id: str = "PKG-SG480", budget_usd: int | None = None) -> dict:
    """Rank commercial bids, flag exclusions, and surface lead-time discrepancies vs historical P50/P80."""
    _ensure_ready()
    payload = {"package_id": str(package_id or "")}
    if budget_usd is not None:
        payload["budget_usd"] = int(budget_usd)
    return specialists.bid_and_lead_time(payload)


@mcp.tool()
def historical_lead_time(vendor: str, category: str = "") -> dict:
    """Compute P50/P80 historical lead-time days per vendor and category (<3 samples flags needs_human)."""
    _ensure_ready()
    return specialists.historical_lead_time(vendor=vendor, category=category)


@mcp.tool()
def what_if_schedule(
    submittal_id: str = "",
    activity_id: str = "",
    slip_days: int = 0,
    lead_time_days: int | None = None,
    activity_slip_days: int = 0,
    use_working_days: bool = False,
) -> dict:
    """Pure read-only what-if schedule simulation: evaluate before/after float and newly RED transitions."""
    _ensure_ready()
    return specialists.what_if_schedule({
        "submittal_id": submittal_id,
        "activity_id": activity_id,
        "slip_days": int(slip_days or 0),
        "lead_time_days": int(lead_time_days) if lead_time_days is not None else None,
        "activity_slip_days": int(activity_slip_days or 0),
        "use_working_days": bool(use_working_days),
    })


def main():
    """Start Amber Specialists FastMCP stdio server and exit cleanly on KeyboardInterrupt."""
    _ensure_ready()
    print("Amber Specialists MCP server ready (stdio, 6 tools); waiting for client", file=sys.stderr, flush=True)
    try:
        mcp.run()
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
