"""Freeze the index and the question embeddings so CI can score retrieval
without an embedding API key.

    uv run python -m evals.retrieval.freeze

Writes fixture/chunks.jsonl (text and provenance) and fixture/vectors.npz
(chunk and query embeddings, float16: half the size, and the rounding moves
cosine scores by about 1e-3). Re-run whenever the corpus or the questions
change, and commit both files.
"""

from __future__ import annotations

import json
from pathlib import Path

import numpy as np
from stream.db import tenant_tx

from app.config import get_settings
from app.db.postgres import get_pool
from app.rag.embeddings import get_embedding_provider
from evals.retrieval.dataset import load_questions

FIXTURE = Path(__file__).with_name("fixture")


def main() -> None:
    with get_pool().connection() as conn, tenant_tx(conn, get_settings().tenant_id):
        rows = conn.execute(
            "SELECT id, doc_type, source, content, metadata, embedding"
            " FROM chunks ORDER BY id"
        ).fetchall()

    questions = load_questions()
    provider = get_embedding_provider()
    query_vectors = [provider.embed_query(q.q) for q in questions]

    FIXTURE.mkdir(exist_ok=True)
    with (FIXTURE / "chunks.jsonl").open("w", encoding="utf-8", newline="\n") as out:
        for chunk_id, doc_type, source, content, metadata, _ in rows:
            record = {
                "id": chunk_id,
                "doc_type": doc_type,
                "source": source,
                "content": content,
                "metadata": metadata,
            }
            out.write(json.dumps(record, ensure_ascii=False) + "\n")
    np.savez_compressed(
        FIXTURE / "vectors.npz",
        chunks=np.array([r[5].to_numpy() for r in rows], dtype=np.float16),
        queries=np.array(query_vectors, dtype=np.float16),
    )
    print(f"froze {len(rows)} chunks and {len(questions)} query vectors to {FIXTURE}")


if __name__ == "__main__":
    main()
