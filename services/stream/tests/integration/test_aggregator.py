"""The aggregator's exactly-once effect, against real Postgres (no Kafka needed).

Redelivery is simulated by applying the same batch twice, which is exactly
what Kafka does after a crash between the database commit and the offset
commit.
"""

from __future__ import annotations

import os
import random
import uuid
from datetime import UTC, datetime

import psycopg
import pytest

from stream.aggregator.store import apply_orders
from stream.db import tenant_tx
from stream.simulator.menus import SEOULBIRD_MENU, Branch
from stream.simulator.orders import make_order

pytestmark = pytest.mark.integration

APP_DSN = os.environ.get(
    "POSTGRES_APP_DSN", "postgresql://app_user:app_dev@localhost:5432/banchan"
)
# A window far in the future, so even a read never collides with simulator data.
AT = datetime(2099, 1, 2, 12, 5, tzinfo=UTC)


@pytest.fixture
def conn():
    try:
        connection = psycopg.connect(APP_DSN, connect_timeout=3)
    except psycopg.OperationalError as exc:
        if os.environ.get("CI"):
            pytest.fail(f"Postgres unreachable in CI: {exc}")
        pytest.skip("Postgres not running: docker compose --profile core up -d")
    # Open an outer transaction first: tenant_tx then nests as a savepoint
    # instead of committing, and the rollback below discards everything (DR-14).
    connection.execute("SELECT 1")
    try:
        yield connection
    finally:
        connection.rollback()
        connection.close()


def _camden(conn) -> Branch:
    with tenant_tx(conn, "seoulbird"):
        (bid,) = conn.execute("SELECT id FROM branches WHERE name = 'Camden'").fetchone()
    return Branch("seoulbird", str(bid), "Camden", 1.0)


def _orders(branch: Branch, n: int) -> list[dict]:
    rng = random.Random(uuid.uuid4().int)
    return [make_order(rng, branch, SEOULBIRD_MENU, AT) for _ in range(n)]


def _window(conn) -> tuple[int, int] | None:
    with tenant_tx(conn, "seoulbird"):
        return conn.execute(
            "SELECT order_count, revenue_pence FROM sales_windows "
            "WHERE window_start = %s",
            (AT.replace(minute=0),),
        ).fetchone()


def test_orders_land_in_their_window(conn):
    orders = _orders(_camden(conn), 5)
    assert apply_orders(conn, orders) == 5
    assert _window(conn) == (5, sum(o["total_pence"] for o in orders))


def test_redelivered_batch_is_not_counted_twice(conn):
    orders = _orders(_camden(conn), 5)
    apply_orders(conn, orders)
    before = _window(conn)

    assert apply_orders(conn, orders) == 0  # the whole batch again
    assert _window(conn) == before


def test_partially_new_batch_counts_only_the_new_orders(conn):
    first = _orders(_camden(conn), 3)
    apply_orders(conn, first)
    second = _orders(_camden(conn), 2)

    assert apply_orders(conn, first + second) == 2
    assert _window(conn)[0] == 5


def test_item_breakdown_adds_up_to_the_window_revenue(conn):
    apply_orders(conn, _orders(_camden(conn), 8))
    with tenant_tx(conn, "seoulbird"):
        (items,) = conn.execute(
            "SELECT sum(revenue_pence) FROM item_sales_windows WHERE window_start = %s",
            (AT.replace(minute=0),),
        ).fetchone()
    assert items == _window(conn)[1]
