"""Writes to the pgvector `chunks` table. Every write is idempotent."""

from __future__ import annotations

import json

import psycopg
from pgvector.psycopg import register_vector

from app.indexing.ops import ChunkOp

_UPSERT = """
INSERT INTO chunks (tenant_id, id, doc_type, source, content, metadata,
                    content_hash, embedding, embedding_model, source_changed_at)
VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
ON CONFLICT (tenant_id, id) DO UPDATE SET
    doc_type = EXCLUDED.doc_type, source = EXCLUDED.source,
    content = EXCLUDED.content, metadata = EXCLUDED.metadata,
    content_hash = EXCLUDED.content_hash, embedding = EXCLUDED.embedding,
    embedding_model = EXCLUDED.embedding_model,
    source_changed_at = EXCLUDED.source_changed_at, indexed_at = now()
"""


def connect(dsn: str) -> psycopg.Connection:
    conn = psycopg.connect(dsn)
    register_vector(conn)
    return conn


def stored_hashes(conn: psycopg.Connection, chunk_ids: list[str]) -> dict[str, str]:
    """Current content hash per chunk id (caller has set the tenant)."""
    rows = conn.execute(
        "SELECT id, content_hash FROM chunks WHERE id = ANY(%s)", (chunk_ids,)
    ).fetchall()
    return dict(rows)


def upsert(
    conn: psycopg.Connection, op: ChunkOp, vector: list[float], model: str
) -> None:
    conn.execute(
        _UPSERT,
        (
            op.tenant_id,
            op.chunk_id,
            op.doc_type,
            op.source,
            op.content,
            json.dumps(op.metadata),
            op.content_hash,
            vector,
            model,
            op.changed_at,
        ),
    )


def touch(conn: psycopg.Connection, op: ChunkOp) -> None:
    """Content unchanged: record that the source changed, skip re-embedding."""
    conn.execute(
        "UPDATE chunks SET source_changed_at = %s, indexed_at = now() WHERE id = %s",
        (op.changed_at, op.chunk_id),
    )


def delete(conn: psycopg.Connection, op: ChunkOp) -> None:
    conn.execute("DELETE FROM chunks WHERE id = %s", (op.chunk_id,))
