"""Fixtures for tests that write through the app's own connection pool.

The app commits, so these tests can't roll back. They work as random users and
delete what they wrote.
"""

from __future__ import annotations

import os
import uuid

import psycopg
import pytest
from psycopg_pool import PoolTimeout

from app.db.postgres import run_query


@pytest.fixture
def postgres():
    try:
        run_query("SELECT 1")
    except (psycopg.OperationalError, PoolTimeout) as exc:
        if os.environ.get("CI"):
            pytest.fail(f"Postgres unreachable in CI: {exc}")
        pytest.skip("Postgres not running: docker compose --profile core up -d")


@pytest.fixture
def user(postgres):
    """A guest nobody else knows, erased afterwards."""
    from app.memory.store import user_hash

    user_id = f"test-{uuid.uuid4()}"
    yield user_id
    for table in ("memory_facts", "memory_episodes", "conversation_turns"):
        run_query(f"DELETE FROM {table} WHERE user_id = %(u)s", {"u": user_id})
    run_query(
        "DELETE FROM memory_erasures WHERE user_hash = %(h)s", {"h": user_hash(user_id)}
    )
