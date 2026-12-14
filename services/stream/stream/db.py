"""Postgres access as the application role, always scoped to one tenant."""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager

import psycopg

from stream.config import get_settings


def connect() -> psycopg.Connection:
    return psycopg.connect(get_settings().postgres_app_dsn)


@contextmanager
def tenant_tx(conn: psycopg.Connection, tenant_id: str) -> Iterator[psycopg.Connection]:
    """One transaction that sees only `tenant_id`'s rows (DR-14).

    The setting is transaction-local, so it cannot leak to the next user of a
    pooled connection. Commits on success, rolls back on any error.
    """
    with conn.transaction():
        conn.execute("SELECT set_config('app.tenant_id', %s, true)", (tenant_id,))
        yield conn
