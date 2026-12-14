"""Apply a batch of chunk operations to the index.

Kept apart from the Kafka loop so it can be tested with a fake embedder and a
real Postgres, without a broker.
"""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass

import psycopg
from stream.db import tenant_tx

from app.indexing import store
from app.indexing.ops import ChunkOp
from app.rag.embeddings import EmbeddingProvider

EMBED_BATCH = 64
INDEX_DIMENSION = 1024  # chunks.embedding is vector(1024)


@dataclass
class BatchStats:
    embedded: int = 0
    unchanged: int = 0
    deleted: int = 0
    collapsed: int = 0


def collapse(ops: list[ChunkOp]) -> list[ChunkOp]:
    """Keep only the last operation per chunk.

    Messages for one chunk share a key, so they arrive in order; if a dish is
    edited three times inside one batch, only its final state matters.
    """
    latest: dict[tuple[str, str], ChunkOp] = {}
    for op in ops:
        latest[(op.tenant_id, op.chunk_id)] = op
    return list(latest.values())


def apply_ops(
    conn: psycopg.Connection, ops: list[ChunkOp], embedder: EmbeddingProvider
) -> BatchStats:
    stats = BatchStats()
    final = collapse(ops)
    stats.collapsed = len(ops) - len(final)

    by_tenant: dict[str, list[ChunkOp]] = defaultdict(list)
    for op in final:
        by_tenant[op.tenant_id].append(op)

    for tenant_id, tenant_ops in by_tenant.items():
        with tenant_tx(conn, tenant_id):
            _apply_tenant(conn, tenant_ops, embedder, stats)
    return stats


def _apply_tenant(conn, ops: list[ChunkOp], embedder: EmbeddingProvider, stats) -> None:
    upserts = [op for op in ops if op.op == "upsert"]
    hashes = store.stored_hashes(conn, [op.chunk_id for op in upserts])
    changed = [op for op in upserts if hashes.get(op.chunk_id) != op.content_hash]
    changed_ids = {op.chunk_id for op in changed}

    for op in upserts:
        if op.chunk_id not in changed_ids:
            store.touch(conn, op)
            stats.unchanged += 1

    # One embedding request per EMBED_BATCH chunks, not one per chunk: the
    # free tier limits requests per minute, not just tokens.
    model = embedder.spec.describe()
    for start in range(0, len(changed), EMBED_BATCH):
        batch = changed[start : start + EMBED_BATCH]
        vectors = embedder.embed_documents([op.content for op in batch])
        for op, vector in zip(batch, vectors, strict=True):
            store.upsert(conn, op, vector, model)
        stats.embedded += len(batch)

    for op in ops:
        if op.op == "delete":
            store.delete(conn, op)
            stats.deleted += 1
