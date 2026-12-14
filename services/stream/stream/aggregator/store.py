"""Apply orders to the sales windows, at most once per order_id."""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Iterable

import psycopg

from stream.aggregator.windows import window_start
from stream.db import tenant_tx

# The CTE inserts the order id and returns a row only if it was new. The window
# update selects from that CTE, so a duplicate order updates nothing.
_APPLY_ORDER = """
WITH fresh AS (
    INSERT INTO processed_orders (tenant_id, order_id)
    VALUES (%(tenant_id)s, %(order_id)s)
    ON CONFLICT DO NOTHING
    RETURNING 1
), totals AS (
    INSERT INTO sales_windows
        (tenant_id, branch_id, window_start, order_count, revenue_pence)
    SELECT %(tenant_id)s, %(branch_id)s, %(window_start)s, 1, %(total_pence)s FROM fresh
    ON CONFLICT (tenant_id, branch_id, window_start) DO UPDATE SET
        order_count   = sales_windows.order_count + 1,
        revenue_pence = sales_windows.revenue_pence + EXCLUDED.revenue_pence,
        updated_at    = now()
    RETURNING 1
)
SELECT count(*) FROM totals
"""

_APPLY_LINE = """
INSERT INTO item_sales_windows
    (tenant_id, branch_id, window_start, menu_item_id, item_name, quantity, revenue_pence)
VALUES (%(tenant_id)s, %(branch_id)s, %(window_start)s, %(menu_item_id)s, %(name)s,
        %(quantity)s, %(revenue_pence)s)
ON CONFLICT (tenant_id, branch_id, window_start, menu_item_id) DO UPDATE SET
    quantity      = item_sales_windows.quantity + EXCLUDED.quantity,
    revenue_pence = item_sales_windows.revenue_pence + EXCLUDED.revenue_pence
"""


def apply_orders(conn: psycopg.Connection, orders: Iterable[dict]) -> int:
    """Add orders to their windows; returns how many were new.

    One transaction per tenant, because row-level security scopes a
    transaction to a single tenant. Each commits independently: if the process
    dies between two, the redelivered batch is deduplicated, so nothing is
    counted twice.
    """
    by_tenant: dict[str, list[dict]] = defaultdict(list)
    for order in orders:
        by_tenant[order["tenant_id"]].append(order)

    applied = 0
    for tenant_id, tenant_orders in by_tenant.items():
        with tenant_tx(conn, tenant_id):
            for order in tenant_orders:
                applied += _apply_one(conn, order)
    return applied


def _apply_one(conn: psycopg.Connection, order: dict) -> int:
    params = {
        "tenant_id": order["tenant_id"],
        "order_id": order["order_id"],
        "branch_id": order["branch_id"],
        "window_start": window_start(order["placed_at"]),
        "total_pence": order["total_pence"],
    }
    if conn.execute(_APPLY_ORDER, params).fetchone()[0] == 0:
        return 0  # seen before: already counted

    for line in order["items"]:
        conn.execute(
            _APPLY_LINE,
            {
                **params,
                "menu_item_id": line["menu_item_id"],
                "name": line["name"],
                "quantity": line["quantity"],
                "revenue_pence": line["quantity"] * line["unit_price_pence"],
            },
        )
    return 1
