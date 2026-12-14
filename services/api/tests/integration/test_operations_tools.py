"""Analytics and inventory tools against real Postgres, through RLS.

These tools commit through the app's own pool, so the test cleans up the one
row it writes (a purchase order) rather than rolling back.
"""

from __future__ import annotations

import os
import uuid
from datetime import date

import psycopg
import pytest
from psycopg_pool import PoolTimeout

from app.db.postgres import run_query
from app.tools.analytics import report
from app.tools.inventory import check_stock, create_purchase_order

pytestmark = pytest.mark.integration


@pytest.fixture(autouse=True)
def postgres():
    try:
        run_query("SELECT 1")
    except (psycopg.OperationalError, PoolTimeout) as exc:
        if os.environ.get("CI"):
            pytest.fail(f"Postgres unreachable in CI: {exc}")
        pytest.skip("Postgres not running: docker compose --profile core up -d")


def test_check_stock_lists_the_seeded_shortfalls_most_urgent_first():
    lines = check_stock(below_par_only=True).splitlines()
    # Hayes holds 0.5 of 2 litres of sesame oil: a quarter of par, the lowest.
    assert lines[0].startswith("• Hayes: Toasted sesame oil")
    assert all("BELOW PAR" in line for line in lines)


def test_a_repeated_purchase_order_returns_the_first_one():
    key = f"test-{uuid.uuid4()}"
    try:
        first = create_purchase_order("Uxbridge", "gochujang", 4, idempotency_key=key)
        again = create_purchase_order("uxbridge", "Gochujang", 4, idempotency_key=key)
        assert first.startswith("Draft purchase order")
        assert again.startswith("Already placed")
        count = run_query(
            "SELECT count(*) FROM purchase_orders WHERE idempotency_key = %(k)s",
            {"k": key},
        )
        assert count == [(1,)]
    finally:
        run_query("DELETE FROM purchase_orders WHERE idempotency_key = %(k)s", {"k": key})


def test_an_unknown_ingredient_lists_the_valid_ids():
    result = create_purchase_order("Uxbridge", "truffle", 1)
    assert "matched nothing" in result and "gochujang" in result


def test_sales_report_names_the_branches_when_one_is_unknown():
    result = report(date(2026, 12, 1), date(2026, 12, 1), "day", branch="Ealing")
    assert "No branch called 'Ealing'" in result and "Uxbridge" in result


def test_sales_report_rejects_a_backwards_range():
    assert "before start" in report(date(2026, 12, 2), date(2026, 12, 1), "day")
