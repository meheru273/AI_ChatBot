"""Sales analytics over the 15-minute windows the stream aggregator writes
(phase 1). Staff and managers only: customers never see sales figures.

One tool with a `group_by`, not one tool per report. Its output is a short
ranked table the model can reason over, never raw window rows: a week is 2,000
windows per branch, and dumping them into context would cost tokens without
helping the answer.
"""

from __future__ import annotations

import asyncio
from datetime import date, timedelta
from typing import Literal

from langchain_core.tools import BaseTool
from pydantic import BaseModel, Field

from app.db.postgres import run_query

TZ = "Europe/London"  # days and hours are the restaurant's, not UTC's

# Each grouping: the label expression and the table it reads.
_GROUPS = {
    "day": (
        "to_char(w.window_start AT TIME ZONE %(tz)s, 'YYYY-MM-DD Dy')",
        "sales_windows",
    ),
    "weekday": ("to_char(w.window_start AT TIME ZONE %(tz)s, 'ID Day')", "sales_windows"),
    "hour": ("to_char(w.window_start AT TIME ZONE %(tz)s, 'HH24:00')", "sales_windows"),
    "branch": ("b.name", "sales_windows"),
    "dish": ("w.item_name", "item_sales_windows"),
}


class SalesReportInput(BaseModel):
    start: date = Field(description="First day, inclusive (YYYY-MM-DD).")
    end: date = Field(description="Last day, inclusive (YYYY-MM-DD).")
    group_by: Literal["day", "weekday", "hour", "branch", "dish"] = Field(
        description="How to break the figures down."
    )
    branch: str | None = Field(
        default=None, description="Only this branch, by name. Omit for all branches."
    )
    limit: int = Field(default=10, ge=1, le=50, description="Rows to return.")


class SalesReportTool(BaseTool):
    name: str = "sales_report"
    description: str = (
        "Orders and revenue from our own till data, for a date range, broken down by "
        "day, weekday, hour, branch or dish, optionally for one branch. Use it for "
        "any question about how much we sold, when, where, or which dishes. Dish "
        "rows are ranked by revenue."
    )
    args_schema: type[BaseModel] = SalesReportInput

    def _run(self, **kwargs) -> str:
        return report(**kwargs)

    async def _arun(self, **kwargs) -> str:
        return await asyncio.to_thread(report, **kwargs)


def report(
    start: date, end: date, group_by: str, branch: str | None = None, limit: int = 10
) -> str:
    if end < start:
        return f"end ({end}) is before start ({start}). Swap them and call again."

    branch_names = [r[0] for r in run_query("SELECT name FROM branches ORDER BY name")]
    if branch and branch.lower() not in (b.lower() for b in branch_names):
        return f"No branch called '{branch}'. Branches: {', '.join(branch_names)}."

    label, table = _GROUPS[group_by]
    measure = "sum(w.quantity)" if table == "item_sales_windows" else "sum(w.order_count)"
    # Chronological groupings read in time order; the others rank by revenue.
    order = "1" if group_by in ("day", "weekday", "hour") else "3 DESC"
    rows = run_query(
        f"""
        SELECT {label} AS label, {measure} AS units, sum(w.revenue_pence) AS pence
        FROM {table} w JOIN branches b ON b.id = w.branch_id
        WHERE w.window_start >= (%(start)s::date)::timestamp AT TIME ZONE %(tz)s
          AND w.window_start <  (%(end)s::date)::timestamp AT TIME ZONE %(tz)s
          AND (%(branch)s::text IS NULL OR lower(b.name) = lower(%(branch)s))
        GROUP BY 1 ORDER BY {order}
        """,
        {"tz": TZ, "start": start, "end": end + timedelta(days=1), "branch": branch},
    )
    if not rows:
        first, last = run_query(
            "SELECT min(window_start)::date, max(window_start)::date FROM sales_windows"
        )[0]
        if first is None:
            return "No sales have been recorded yet."
        return f"No sales between {start} and {end}. Data covers {first} to {last}."

    unit = "items" if table == "item_sales_windows" else "orders"
    total_units = sum(r[1] for r in rows)
    total_pence = sum(r[2] for r in rows)
    scope = branch or "all branches"
    lines = [f"Sales {start} to {end}, {scope}, by {group_by}:"]
    lines += [
        f"• {r[0].strip()}: {r[1]} {unit}, £{r[2] / 100:,.2f}" for r in rows[:limit]
    ]
    if len(rows) > limit:
        lines.append(f"…{len(rows) - limit} more rows (raise limit to see them).")
    lines.append(f"Total: {total_units} {unit}, £{total_pence / 100:,.2f}.")
    return "\n".join(lines)
