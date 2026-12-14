"""Row-level security: one tenant can never see or write another's rows.

Runs against the compose Postgres as `app_user`, the role the application
uses. Skipped locally when the stack is down; fails in CI, where a skipped
isolation test would be a silent hole.
"""

from __future__ import annotations

import os

import psycopg
import pytest

pytestmark = pytest.mark.integration

APP_DSN = os.environ.get(
    "POSTGRES_APP_DSN", "postgresql://app_user:app_dev@localhost:5432/banchan"
)


@pytest.fixture
def conn():
    try:
        connection = psycopg.connect(APP_DSN, connect_timeout=3)
    except psycopg.OperationalError as exc:
        if os.environ.get("CI"):
            pytest.fail(f"Postgres unreachable in CI: {exc}")
        pytest.skip("Postgres not running: docker compose --profile core up -d")
    # Always roll back, never commit. `with connection:` would commit on exit,
    # and a failing write test would then leave its damage in the database.
    try:
        yield connection
    finally:
        connection.rollback()
        connection.close()


def as_tenant(conn: psycopg.Connection, tenant_id: str) -> None:
    """Scope the current transaction to one tenant, the way the app will."""
    conn.execute("SELECT set_config('app.tenant_id', %s, true)", (tenant_id,))


def branch_tenants(conn: psycopg.Connection) -> set[str]:
    return {row[0] for row in conn.execute("SELECT tenant_id FROM branches")}


def test_app_role_cannot_bypass_rls(conn):
    superuser, bypass = conn.execute(
        "SELECT rolsuper, rolbypassrls FROM pg_roles WHERE rolname = current_user"
    ).fetchone()
    assert not superuser and not bypass


def test_no_tenant_set_sees_nothing(conn):
    """Forgetting to set the tenant must fail closed, not open."""
    assert conn.execute("SELECT count(*) FROM branches").fetchone()[0] == 0
    assert conn.execute("SELECT count(*) FROM tenants").fetchone()[0] == 0


def test_each_tenant_sees_only_its_own_rows(conn):
    as_tenant(conn, "banchan")
    assert branch_tenants(conn) == {"banchan"}
    conn.rollback()

    as_tenant(conn, "seoulbird")
    assert branch_tenants(conn) == {"seoulbird"}


def test_cannot_write_into_another_tenant(conn):
    as_tenant(conn, "banchan")
    with pytest.raises(psycopg.errors.InsufficientPrivilege):
        conn.execute(
            "INSERT INTO branches (tenant_id, name, postcode) "
            "VALUES ('seoulbird', 'Injected', 'X1 1XX')"
        )


def test_cannot_move_a_row_to_another_tenant(conn):
    as_tenant(conn, "banchan")
    with pytest.raises(psycopg.errors.InsufficientPrivilege):
        conn.execute("UPDATE branches SET tenant_id = 'seoulbird'")


def test_every_tenant_table_has_forced_rls_and_a_policy(conn):
    """A new table with tenant_id but no policy would be readable by every tenant.

    Default privileges grant app_user access to every new table automatically,
    so forgetting the policy is the dangerous mistake. This catches it for any
    table any future migration adds.
    """
    rows = conn.execute(
        """
        SELECT c.relname, c.relrowsecurity, c.relforcerowsecurity,
               EXISTS (SELECT 1 FROM pg_policy p WHERE p.polrelid = c.oid)
        FROM pg_class c
        JOIN pg_attribute a ON a.attrelid = c.oid AND a.attname = 'tenant_id'
        WHERE c.relkind = 'r' AND c.relnamespace = 'public'::regnamespace
        """
    ).fetchall()
    assert rows, "expected tenant-owned tables"
    unprotected = [
        name for name, rls, forced, policy in rows if not (rls and forced and policy)
    ]
    assert unprotected == []
