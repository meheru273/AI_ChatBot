"""Dense and keyword retrieval over the pgvector `chunks` table.

Both run as the application role inside a tenant-scoped transaction, so
row-level security filters every search by tenant (DR-14): a retrieval bug
cannot leak another tenant's documents.
"""

from __future__ import annotations

from psycopg_pool import ConnectionPool
from stream.db import tenant_tx

from app.rag.embeddings import EmbeddingProvider
from app.rag.vectorstore import RetrievedChunk
from app.tenancy import current_tenant

_COLUMNS = "id, doc_type, source, content, metadata"


def _hit(row: tuple, score: float) -> RetrievedChunk:
    chunk_id, doc_type, source, content, metadata = row
    return RetrievedChunk(
        text=content,
        score=float(score),
        metadata={**metadata, "id": chunk_id, "type": doc_type, "source": source},
    )


class PgDenseRetriever:
    """Nearest neighbours by cosine distance, through the HNSW index."""

    name = "dense"

    def __init__(self, pool: ConnectionPool, embedder: EmbeddingProvider):
        self._pool, self._embedder = pool, embedder

    def search(
        self, query: str, k: int = 4, doc_type: str | None = None
    ) -> list[RetrievedChunk]:
        if not query.strip():
            return []
        vector = self._embedder.embed_query(query)
        with self._pool.connection() as conn, tenant_tx(conn, current_tenant()):
            rows = conn.execute(
                f"""
                SELECT {_COLUMNS}, 1 - (embedding <=> %(v)s::vector) AS similarity
                FROM chunks
                WHERE %(t)s::text IS NULL OR doc_type = %(t)s
                ORDER BY embedding <=> %(v)s::vector
                LIMIT %(k)s
                """,
                {"v": vector, "t": doc_type, "k": k},
            ).fetchall()
        return [_hit(r[:5], r[5]) for r in rows]


class PgKeywordRetriever:
    """Full-text search, ranked by ts_rank_cd.

    Terms are OR-ed, not AND-ed. `plainto_tsquery` would demand every word, and
    a conversational question ("is there somewhere to park the car") would match
    nothing. Ranking still rewards chunks that match more of the terms.

    This is Postgres's built-in ranking, not true BM25 (no corpus-wide term
    frequency saturation). It's close enough at this scale; see DR-25.
    """

    name = "keyword"

    def __init__(self, pool: ConnectionPool):
        self._pool = pool

    def search(
        self, query: str, k: int = 4, doc_type: str | None = None
    ) -> list[RetrievedChunk]:
        if not query.strip():
            return []
        with self._pool.connection() as conn, tenant_tx(conn, current_tenant()):
            rows = conn.execute(
                f"""
                WITH q AS (
                    SELECT replace(plainto_tsquery('english', %(q)s)::text, '&', '|')
                           AS text
                )
                SELECT {_COLUMNS}, ts_rank_cd(search, to_tsquery('english', q.text))
                FROM chunks, q
                WHERE q.text <> ''
                  AND search @@ to_tsquery('english', q.text)
                  AND (%(t)s::text IS NULL OR doc_type = %(t)s)
                ORDER BY 6 DESC
                LIMIT %(k)s
                """,
                {"q": query, "t": doc_type, "k": k},
            ).fetchall()
        return [_hit(r[:5], r[5]) for r in rows]
