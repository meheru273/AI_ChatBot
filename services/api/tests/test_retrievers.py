"""Retriever logic that needs no database or network: fusion, the rerank
fallback, and the relevance rule the evaluation is built on."""

from __future__ import annotations

import httpx

from app.rag.retrievers import rerank
from app.rag.retrievers.hybrid import rrf
from app.rag.vectorstore import RetrievedChunk
from evals.retrieval.dataset import Question


def chunk(chunk_id: str, text: str = "", source: str = "S") -> RetrievedChunk:
    return RetrievedChunk(
        text=text or chunk_id, score=0.0, metadata={"id": chunk_id, "source": source}
    )


class Fixed:
    """A first-stage retriever that returns a fixed ranking."""

    name = "fixed"

    def __init__(self, hits: list[RetrievedChunk]) -> None:
        self._hits = hits

    def search(self, query, k=4, doc_type=None):
        return self._hits[:k]


def ids(hits: list[RetrievedChunk]) -> list[str]:
    return [h.metadata["id"] for h in hits]


def test_rrf_prefers_a_chunk_ranked_well_in_both_lists():
    dense = [chunk("a"), chunk("b"), chunk("c")]
    keyword = [chunk("d"), chunk("b"), chunk("e")]
    assert ids(rrf([dense, keyword], k=3))[0] == "b"


def test_rrf_ignores_raw_scores():
    loud = [
        RetrievedChunk("x", 99.0, {"id": "x"}),
        RetrievedChunk("y", 98.0, {"id": "y"}),
    ]
    quiet = [RetrievedChunk("y", 0.01, {"id": "y"})]
    assert ids(rrf([loud, quiet], k=2)) == ["y", "x"]


def test_rerank_reorders_by_the_cross_encoder(monkeypatch):
    def fake_post(url, **kwargs):
        results = [
            {"index": 2, "relevance_score": 0.9},
            {"index": 0, "relevance_score": 0.5},
        ]
        return httpx.Response(
            200, json={"results": results}, request=httpx.Request("POST", url)
        )

    monkeypatch.setattr(rerank.httpx, "post", fake_post)
    retriever = rerank.RerankedRetriever(
        Fixed([chunk("a"), chunk("b"), chunk("c")]), "key"
    )
    assert ids(retriever.search("q", k=2)) == ["c", "a"]
    assert retriever.name == "fixed+rerank"


def test_rerank_outage_serves_the_first_stage_order(monkeypatch):
    def down(url, **kwargs):
        raise httpx.ConnectError("unreachable")

    monkeypatch.setattr(rerank.httpx, "post", down)
    retriever = rerank.RerankedRetriever(
        Fixed([chunk("a"), chunk("b"), chunk("c")]), "key"
    )
    assert ids(retriever.search("q", k=2)) == ["a", "b"]


def test_relevance_needs_both_source_and_phrase_ignoring_case_and_wrapping():
    question = Question("parking?", (("Restaurant Information", "free street parking"),))
    assert question.judges(
        chunk("1", "There is FREE street\nparking nearby.", "Restaurant Information")
    )
    assert not question.judges(
        chunk("2", "Free street parking.", "Frequently Asked Questions")
    )
    assert not question.judges(chunk("3", "Paid parking only.", "Restaurant Information"))
