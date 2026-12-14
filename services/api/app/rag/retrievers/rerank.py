"""Reranking: a cross-encoder rescores the first stage's candidates.

A bi-encoder (the embedding model) encodes query and chunk separately, which is
what makes indexing possible. A cross-encoder reads them *together*, which is
more accurate and far too slow to run over a whole corpus. So: retrieve 20
cheaply, rerank them precisely, keep the top k.

Jina's reranker reuses JINA_API_KEY: no new account.
"""

from __future__ import annotations

import logging

import httpx

from app.rag.retrievers.base import Retriever
from app.rag.vectorstore import RetrievedChunk

RERANK_URL = "https://api.jina.ai/v1/rerank"
RERANK_MODEL = "jina-reranker-v2-base-multilingual"
CANDIDATES = 20

logger = logging.getLogger(__name__)


class RerankedRetriever:
    def __init__(self, first_stage: Retriever, api_key: str) -> None:
        self._first = first_stage
        self._key = api_key
        self.name = f"{first_stage.name}+rerank"

    def search(
        self, query: str, k: int = 4, doc_type: str | None = None
    ) -> list[RetrievedChunk]:
        candidates = self._first.search(query, k=CANDIDATES, doc_type=doc_type)
        if len(candidates) <= 1:
            return candidates[:k]

        try:
            response = httpx.post(
                RERANK_URL,
                headers={"Authorization": f"Bearer {self._key}"},
                json={
                    "model": RERANK_MODEL,
                    "query": query,
                    "documents": [c.text for c in candidates],
                    "top_n": k,
                    "return_documents": False,
                },
                timeout=10,
            )
            response.raise_for_status()
        except httpx.HTTPError as exc:
            # The first stage already ranked these; serve its order, not an error.
            logger.warning("Rerank failed, serving first-stage order: %s", exc)
            return candidates[:k]
        return [
            RetrievedChunk(
                text=candidates[r["index"]].text,
                score=r["relevance_score"],
                metadata=candidates[r["index"]].metadata,
            )
            for r in response.json()["results"]
        ]
