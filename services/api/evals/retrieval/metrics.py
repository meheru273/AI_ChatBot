"""Retrieval metrics over a labelled question set.

recall@k here is the hit rate: the share of questions with at least one
relevant chunk in the top k. With phrase labels, the number of "relevant
chunks" per question depends on the chunker (overlap can repeat a phrase), so
counting them would make chunkers incomparable. MRR is the mean of 1/rank of
the first relevant chunk (0 if none in the top k).
"""

from __future__ import annotations

import statistics
import time
from dataclasses import dataclass

from app.rag.retrievers.base import Retriever
from evals.retrieval.dataset import Question

DEPTH = 10


@dataclass
class Scores:
    name: str
    recall_at_1: float
    recall_at_4: float
    recall_at_10: float
    mrr_at_10: float
    mean_latency_ms: float
    misses: list[str]


def first_relevant_rank(question: Question, retriever: Retriever) -> int | None:
    hits = retriever.search(question.q, k=DEPTH)
    return next((i for i, h in enumerate(hits, start=1) if question.judges(h)), None)


def evaluate(retriever: Retriever, questions: list[Question]) -> Scores:
    ranks, latencies = [], []
    for question in questions:
        start = time.perf_counter()
        ranks.append(first_relevant_rank(question, retriever))
        latencies.append((time.perf_counter() - start) * 1000)

    def recall(k: int) -> float:
        return sum(1 for r in ranks if r and r <= k) / len(ranks)

    return Scores(
        name=retriever.name,
        recall_at_1=recall(1),
        recall_at_4=recall(4),
        recall_at_10=recall(10),
        mrr_at_10=statistics.mean(1 / r if r else 0 for r in ranks),
        mean_latency_ms=statistics.mean(latencies),
        misses=[q.q for q, r in zip(questions, ranks, strict=True) if not r or r > 4],
    )
