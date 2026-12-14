"""The retriever interface.

Created when the second implementation arrived (pgvector next to FAISS), not
before: one implementation needs no interface. Every retriever returns the same
RetrievedChunk, so the tool, the evals and the experiments can swap them.
"""

from __future__ import annotations

from typing import Protocol

from app.rag.vectorstore import RetrievedChunk


class Retriever(Protocol):
    name: str

    def search(
        self, query: str, k: int = 4, doc_type: str | None = None
    ) -> list[RetrievedChunk]: ...
