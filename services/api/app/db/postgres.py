"""Connection pool for the platform's Postgres, as the application role."""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from functools import lru_cache

import psycopg
from pgvector.psycopg import register_vector
from psycopg_pool import ConnectionPool
from stream.db import tenant_tx

from app.config import get_settings
from app.tenancy import current_tenant


@lru_cache
def get_pool() -> ConnectionPool:
    """A small pool, opened on first use and shared for the process lifetime.

    Every connection knows the `vector` type, so embeddings go in and out as
    lists of floats.
    """
    return ConnectionPool(
        get_settings().postgres_app_dsn,
        min_size=1,
        max_size=5,
        configure=register_vector,
        open=True,
    )


@contextmanager
def transaction() -> Iterator[psycopg.Connection]:
    """A transaction scoped to the current tenant.

    Row-level security filters every table by that tenant (DR-14), so code
    written against this cannot read or write another tenant's rows, however
    its SQL is written.
    """
    with get_pool().connection() as conn, tenant_tx(conn, current_tenant()):
        yield conn


def run_query(sql: str, params: dict | None = None) -> list[tuple]:
    """Run one statement in its own transaction. No result set gives []."""
    with transaction() as conn:
        cursor = conn.execute(sql, params)
        return cursor.fetchall() if cursor.description else []
