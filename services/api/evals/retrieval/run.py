"""Score retrievers on the labelled question set.

    uv run python -m evals.retrieval.run                    # every retriever
    uv run python -m evals.retrieval.run hybrid keyword     # just these

Needs the core profile up and the chunks table populated (phase 2), plus
JINA_API_KEY for the dense and rerank variants.
"""

from __future__ import annotations

import sys

from app.rag.retrievers import build_retriever
from evals.retrieval.dataset import load_questions
from evals.retrieval.metrics import Scores, evaluate

ALL = ["faiss", "dense", "keyword", "hybrid", "hybrid_rerank"]


def table(rows: list[Scores]) -> str:
    lines = [
        "| retriever | recall@1 | recall@4 | recall@10 | MRR@10 | mean latency |",
        "|---|---|---|---|---|---|",
    ]
    for s in rows:
        lines.append(
            f"| {s.name} | {s.recall_at_1:.2f} | {s.recall_at_4:.2f} | "
            f"{s.recall_at_10:.2f} | {s.mrr_at_10:.3f} | {s.mean_latency_ms:.0f} ms |"
        )
    return "\n".join(lines)


def main(names: list[str]) -> None:
    questions = load_questions()
    results = []
    for name in names:
        retriever = build_retriever(name)
        if retriever is None or (
            name != "faiss" and retriever.name != name.replace("_", "+")
        ):
            print(f"skipping {name}: not available")
            continue
        results.append(evaluate(retriever, questions))
    print(f"{len(questions)} questions\n")
    print(table(results))
    for s in results:
        print(f"\n{s.name} misses at k=4 ({len(s.misses)}):")
        for q in s.misses:
            print(f"  - {q}")


if __name__ == "__main__":
    main(sys.argv[1:] or ALL)
