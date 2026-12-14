"""Hybrid retrieval: fuse dense and keyword rankings with reciprocal rank fusion.

RRF scores each chunk by sum(1 / (K + rank)) over the rankings it appears in.
It uses ranks, not scores, so a cosine similarity and a ts_rank never have to
be put on one scale. K=60 is the value from the original paper (Cormack et
al., 2009); it damps the advantage of rank 1 over rank 2.
"""

from __future__ import annotations

from app.rag.retrievers.base import Retriever
from app.rag.vectorstore import RetrievedChunk

RRF_K = 60
CANDIDATES = 20  # how deep each ranking is read before fusing


def rrf(rankings: list[list[RetrievedChunk]], k: int) -> list[RetrievedChunk]:
    scores: dict[str, float] = {}
    chunks: dict[str, RetrievedChunk] = {}
    for ranking in rankings:
        for rank, hit in enumerate(ranking, start=1):
            key = hit.metadata.get("id") or hit.text
            scores[key] = scores.get(key, 0.0) + 1.0 / (RRF_K + rank)
            chunks.setdefault(key, hit)
    best = sorted(scores, key=scores.get, reverse=True)[:k]
    return [
        RetrievedChunk(
            text=chunks[key].text, score=scores[key], metadata=chunks[key].metadata
        )
        for key in best
    ]


class HybridRetriever:
    name = "hybrid"

    def __init__(self, *retrievers: Retriever) -> None:
        self._retrievers = retrievers

    def search(
        self, query: str, k: int = 4, doc_type: str | None = None
    ) -> list[RetrievedChunk]:
        rankings = [
            r.search(query, k=CANDIDATES, doc_type=doc_type) for r in self._retrievers
        ]
        return rrf(rankings, k)
