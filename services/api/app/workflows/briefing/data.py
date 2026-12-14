"""The briefing's facts. Fixed queries, so every figure has a known source."""

from __future__ import annotations

import asyncio
from datetime import date, timedelta

from app.db.postgres import run_query
from app.tools.analytics import report
from app.tools.inventory import check_stock
from app.workflows.actions import list_actions


def _pending() -> str:
    actions = list_actions("pending")
    lines = [f"- {a.summary.splitlines()[0]}" for a in actions]
    drafts = run_query("SELECT count(*) FROM purchase_orders WHERE status = 'draft'")
    return "\n".join([*lines, f"- draft purchase orders: {drafts[0][0]}"])


async def gather(day: date) -> dict[str, str]:
    """Independent lookups, so they run in parallel."""
    before = day - timedelta(days=1)
    sections = {
        "Sales by branch": (report, day, day, "branch"),
        "The day before, by branch": (report, before, before, "branch"),
        "Best-selling dishes": (report, day, day, "dish", None, 5),
        "Stock below par": (check_stock, None, True),
        "Waiting for a decision": (_pending,),
    }
    results = await asyncio.gather(*(asyncio.to_thread(*c) for c in sections.values()))
    return dict(zip(sections, results, strict=True))
