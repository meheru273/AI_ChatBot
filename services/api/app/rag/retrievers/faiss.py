"""The v2 retriever: exact cosine search over the in-memory FAISS index."""

from __future__ import annotations

from app.rag.vectorstore import RetrievedChunk, VectorStore


class FaissRetriever:
    name = "faiss"

    def __init__(self, store: VectorStore) -> None:
        self._store = store

    def search(
        self, query: str, k: int = 4, doc_type: str | None = None
    ) -> list[RetrievedChunk]:
        return self._store.search(query, k=k, doc_type=doc_type)
