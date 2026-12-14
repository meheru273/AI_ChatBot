"""The embedding worker's writes, against real Postgres + pgvector.

Rolled back at the end (DR-14): the outer transaction turns each tenant_tx
into a savepoint.
"""

from __future__ import annotations

import os

import psycopg
import pytest
from pgvector.psycopg import register_vector
from stream.db import tenant_tx

from app.indexing.apply import apply_ops
from app.indexing.ops import ChunkOp
from tests.conftest import FakeEmbeddingProvider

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
    register_vector(connection)
    connection.execute("SELECT 1")
    try:
        yield connection
    finally:
        connection.rollback()
        connection.close()


@pytest.fixture
def embedder():
    return FakeEmbeddingProvider(dimension=1024)


def upsert(chunk_id: str, content: str, tenant: str = "seoulbird") -> ChunkOp:
    return ChunkOp(tenant, chunk_id, "upsert", "knowledge", "Test", content)


def rows(conn, tenant: str = "seoulbird") -> dict[str, str]:
    with tenant_tx(conn, tenant):
        return dict(conn.execute("SELECT id, content FROM chunks WHERE id LIKE 'test:%'"))


def test_new_chunks_are_embedded_and_stored(conn, embedder):
    stats = apply_ops(
        conn, [upsert("test:1", "alpha"), upsert("test:2", "beta")], embedder
    )
    assert stats.embedded == 2
    assert rows(conn) == {"test:1": "alpha", "test:2": "beta"}


def test_unchanged_content_is_not_re_embedded(conn, embedder):
    apply_ops(conn, [upsert("test:1", "alpha")], embedder)
    calls = embedder.embed_calls

    stats = apply_ops(conn, [upsert("test:1", "alpha")], embedder)
    assert (stats.embedded, stats.unchanged) == (0, 1)
    assert embedder.embed_calls == calls


def test_changed_content_replaces_the_row(conn, embedder):
    apply_ops(conn, [upsert("test:1", "alpha")], embedder)
    apply_ops(conn, [upsert("test:1", "alpha v2")], embedder)
    assert rows(conn) == {"test:1": "alpha v2"}


def test_delete_removes_the_row_and_replaying_it_is_harmless(conn, embedder):
    apply_ops(conn, [upsert("test:1", "alpha")], embedder)
    delete = ChunkOp("seoulbird", "test:1", "delete")
    apply_ops(conn, [delete], embedder)
    apply_ops(conn, [delete], embedder)
    assert rows(conn) == {}


def test_chunks_are_isolated_per_tenant(conn, embedder):
    apply_ops(conn, [upsert("test:1", "seoul bird only")], embedder)
    assert rows(conn, "banchan") == {}
