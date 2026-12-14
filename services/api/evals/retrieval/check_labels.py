"""List labels that match no chunk in the index: a broken label scores as a miss
for every retriever, which looks like a retrieval failure but isn't.

    uv run python -m evals.retrieval.check_labels
"""

from __future__ import annotations

from stream.db import tenant_tx

from app.config import get_settings
from app.db.postgres import get_pool
from app.rag.vectorstore import RetrievedChunk
from evals.retrieval.dataset import Question, load_questions


def main() -> None:
    with get_pool().connection() as conn, tenant_tx(conn, get_settings().tenant_id):
        rows = conn.execute("SELECT source, content FROM chunks").fetchall()
    chunks = [RetrievedChunk(text=c, score=0.0, metadata={"source": s}) for s, c in rows]

    broken = 0
    for question in load_questions():
        for label in question.relevant:
            if not any(Question(question.q, (label,)).judges(c) for c in chunks):
                broken += 1
                print(f"no match: {question.q!r} -> {label}")
    print(f"{broken} broken labels over {len(chunks)} chunks")


if __name__ == "__main__":
    main()
