"""Retrieval quality gate: the real SQL retrievers over a frozen index.

The frozen fixture (evals/retrieval/freeze.py) holds the chunks and the
question embeddings, so this runs in CI with no API key. It loads the chunks
into Postgres inside a rolled-back transaction, then scores the dense, keyword
and hybrid retrievers on the labelled questions. A change to the SQL, the
fusion or the tsvector config that loses recall fails the build.

The floors sit a little under the measured scores (experiments/retrieval):
one question is 0.014, and HNSW is approximate, so they allow a question or
two of slack.
"""

from __future__ import annotations

import hashlib
import json
import os
from contextlib import contextmanager
from pathlib import Path

import numpy as np
import psycopg
import pytest
from pgvector.psycopg import register_vector
from stream.db import tenant_tx

from app.rag.retrievers.hybrid import HybridRetriever
from app.rag.retrievers.pg import PgDenseRetriever, PgKeywordRetriever
from app.tenancy import as_tenant
from evals.retrieval.dataset import load_questions
from evals.retrieval.metrics import evaluate

pytestmark = pytest.mark.integration

FIXTURE = Path(__file__).parents[2] / "evals" / "retrieval" / "fixture"
TENANT = "seoulbird"  # the fixture is loaded under a tenant with no real chunks
APP_DSN = os.environ.get(
    "POSTGRES_APP_DSN", "postgresql://app_user:app_dev@localhost:5432/banchan"
)
FLOORS = {"dense": 0.93, "keyword": 0.83, "hybrid": 0.94}


class OneConnectionPool:
    """Stands in for the ConnectionPool: hands out the test's connection, so
    every query runs inside the transaction that is rolled back at the end."""

    def __init__(self, conn: psycopg.Connection) -> None:
        self._conn = conn

    @contextmanager
    def connection(self):
        yield self._conn


class FrozenQueries:
    """An embedder that returns the frozen embedding of each known question."""

    def __init__(self, vectors: dict[str, np.ndarray]) -> None:
        self._vectors = vectors

    def embed_query(self, text: str) -> list[float]:
        return self._vectors[text].astype(np.float32).tolist()


@pytest.fixture(scope="module")
def frozen():
    chunks = [
        json.loads(line)
        for line in (FIXTURE / "chunks.jsonl").read_text(encoding="utf-8").splitlines()
    ]
    vectors = np.load(FIXTURE / "vectors.npz")
    return chunks, vectors["chunks"], vectors["queries"]


@pytest.fixture
def conn(frozen):
    try:
        connection = psycopg.connect(APP_DSN, connect_timeout=3)
    except psycopg.OperationalError as exc:
        if os.environ.get("CI"):
            pytest.fail(f"Postgres unreachable in CI: {exc}")
        pytest.skip("Postgres not running: docker compose --profile core up -d")
    register_vector(connection)
    chunks, chunk_vectors, _ = frozen
    connection.execute("SELECT 1")
    with tenant_tx(connection, TENANT):
        for chunk, vector in zip(chunks, chunk_vectors, strict=True):
            connection.execute(
                """
                INSERT INTO chunks (tenant_id, id, doc_type, source, content, metadata,
                                    content_hash, embedding, embedding_model)
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, 'frozen')
                """,
                (
                    TENANT,
                    chunk["id"],
                    chunk["doc_type"],
                    chunk["source"],
                    chunk["content"],
                    json.dumps(chunk["metadata"]),
                    hashlib.sha256(chunk["content"].encode()).hexdigest(),
                    vector.astype(np.float32),
                ),
            )
    try:
        yield connection
    finally:
        connection.rollback()
        connection.close()


@pytest.fixture
def retrievers(conn, frozen):
    questions = load_questions()
    pool = OneConnectionPool(conn)
    embedder = FrozenQueries(dict(zip((q.q for q in questions), frozen[2], strict=True)))
    dense = PgDenseRetriever(pool, embedder)
    keyword = PgKeywordRetriever(pool)
    # Retrievers search the current tenant: without this they would score
    # whatever the real index happens to hold, not the fixture.
    with as_tenant(TENANT):
        yield {
            "dense": dense,
            "keyword": keyword,
            "hybrid": HybridRetriever(dense, keyword),
        }


def test_fixture_matches_the_question_set(frozen):
    assert len(frozen[2]) == len(load_questions()), "re-run evals.retrieval.freeze"


@pytest.mark.parametrize("name", list(FLOORS))
def test_recall_at_4_stays_above_its_floor(retrievers, name):
    scores = evaluate(retrievers[name], load_questions())
    assert scores.recall_at_4 >= FLOORS[name], scores.misses


def test_hybrid_beats_either_retriever_alone(retrievers):
    questions = load_questions()
    mrr = {name: evaluate(r, questions).mrr_at_10 for name, r in retrievers.items()}
    assert mrr["hybrid"] > max(mrr["dense"], mrr["keyword"])
