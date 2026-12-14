"""Experiment: which chunking strategy retrieves the knowledge base best?

    $env:PYTHONPATH = "services/api"          # PowerShell, from the repo root
    uv run python experiments/chunking/run.py

Re-chunks the five knowledge-base documents several ways, embeds each set
with jina-embeddings-v3, and scores dense retrieval (exact cosine) on the
labelled questions whose answers live in the knowledge base. Only the chunker
varies; the model, the questions and the metric stay fixed.

Uses real Jina quota: roughly 7 x 40 short passages plus ~40 queries.
"""

from __future__ import annotations

import os
from collections.abc import Callable
from pathlib import Path

import httpx
import numpy as np
from langchain_text_splitters import (
    CharacterTextSplitter,
    MarkdownHeaderTextSplitter,
    RecursiveCharacterTextSplitter,
)

from app.config import get_settings
from app.rag.embeddings import get_embedding_provider
from app.rag.vectorstore import RetrievedChunk
from evals.retrieval.dataset import load_questions

FOLDER = Path("services/api/data/knowledge")
SEPARATORS = ["\n## ", "\n### ", "\n\n", "\n", ". ", " ", ""]


def title_of(text: str) -> str:
    return next(line[2:].strip() for line in text.splitlines() if line.startswith("# "))


# ---- chunkers: document text -> list of chunk texts -------------------------


def fixed(size: int) -> Callable[[str], list[str]]:
    splitter = CharacterTextSplitter(separator="", chunk_size=size, chunk_overlap=0)
    return splitter.split_text


def recursive(size: int, overlap: int) -> Callable[[str], list[str]]:
    splitter = RecursiveCharacterTextSplitter(
        chunk_size=size, chunk_overlap=overlap, separators=SEPARATORS
    )
    return splitter.split_text


def sections(text: str) -> list[str]:
    """One chunk per markdown section; long sections fall back to recursive."""
    by_heading = MarkdownHeaderTextSplitter(
        [("#", "h1"), ("##", "h2"), ("###", "h3")], strip_headers=False
    ).split_text(text)
    cap = recursive(1000, 100)
    return [piece for doc in by_heading for piece in cap(doc.page_content)]


def heading_prefixed(text: str) -> list[str]:
    """Recursive 500/50, each chunk prefixed with its document > section path.

    A chunk like "Yes, on the two-week cycle" loses what it is about once cut
    out of its section. The breadcrumb puts that back, for free: no LLM call,
    unlike "contextual retrieval" which writes a summary per chunk.
    """
    title, out = title_of(text), []
    for doc in MarkdownHeaderTextSplitter([("##", "h2"), ("###", "h3")]).split_text(text):
        path = " > ".join([title, *doc.metadata.values()])
        out.extend(f"{path}\n{piece}" for piece in recursive(500, 50)(doc.page_content))
    return out


CHUNKERS: dict[str, Callable[[str], list[str]]] = {
    "fixed 500, no overlap": fixed(500),
    "recursive 250/25": recursive(250, 25),
    "recursive 500/50 (current)": recursive(500, 50),
    "recursive 1000/100": recursive(1000, 100),
    "markdown sections": sections,
    "heading-prefixed 500/50": heading_prefixed,
}


# ---- embedding ---------------------------------------------------------------


def late_chunked(pieces: list[str]) -> list[list[float]]:
    """Jina late chunking: the model reads the whole document, then pools each
    chunk's token vectors. Each chunk's embedding is conditioned on its
    neighbours, which is what heading-prefixing approximates by hand."""
    response = httpx.post(
        "https://api.jina.ai/v1/embeddings",
        headers={"Authorization": f"Bearer {get_settings().jina_api_key}"},
        json={
            "model": "jina-embeddings-v3",
            "task": "retrieval.passage",
            "late_chunking": True,
            "input": pieces,
        },
        timeout=60,
    )
    response.raise_for_status()
    return [
        row["embedding"]
        for row in sorted(response.json()["data"], key=lambda r: r["index"])
    ]


def build(chunker, late: bool = False) -> tuple[list[RetrievedChunk], np.ndarray]:
    provider = get_embedding_provider()
    chunks, vectors = [], []
    for path in sorted(FOLDER.glob("*.md")):
        text = path.read_text(encoding="utf-8")
        pieces = [p for p in chunker(text) if p.strip()]
        chunks += [RetrievedChunk(p, 0.0, {"source": title_of(text)}) for p in pieces]
        vectors += late_chunked(pieces) if late else provider.embed_documents(pieces)
    matrix = np.array(vectors)
    return chunks, matrix / np.linalg.norm(matrix, axis=1, keepdims=True)


def score(chunks, matrix, questions, query_vectors) -> tuple[float, float, float]:
    ranks = []
    for question, qv in zip(questions, query_vectors, strict=True):
        order = np.argsort(-(matrix @ qv))[:10]
        ranks.append(
            next((i for i, j in enumerate(order, 1) if question.judges(chunks[j])), None)
        )
    n = len(ranks)
    return (
        sum(1 for r in ranks if r == 1) / n,
        sum(1 for r in ranks if r and r <= 4) / n,
        sum(1 / r for r in ranks if r) / n,
    )


def main() -> None:
    titles = {title_of(p.read_text(encoding="utf-8")) for p in FOLDER.glob("*.md")}
    questions = [
        q for q in load_questions() if all(src in titles for src, _ in q.relevant)
    ]
    provider = get_embedding_provider()
    qv = np.array([provider.embed_query(q.q) for q in questions])
    qv /= np.linalg.norm(qv, axis=1, keepdims=True)

    print(f"{len(questions)} knowledge-base questions, dense retrieval, exact cosine\n")
    print("| chunker | chunks | mean chars | recall@1 | recall@4 | MRR@10 |")
    print("|---|---|---|---|---|---|")
    runs = [(name, chunker, False) for name, chunker in CHUNKERS.items()]
    runs.append(("recursive 500/50 + late chunking", recursive(500, 50), True))
    for name, chunker, late in runs:
        chunks, matrix = build(chunker, late)
        r1, r4, mrr = score(chunks, matrix, questions, qv)
        mean_chars = sum(len(c.text) for c in chunks) / len(chunks)
        print(
            f"| {name} | {len(chunks)} | {mean_chars:.0f} "
            f"| {r1:.2f} | {r4:.2f} | {mrr:.3f} |"
        )


if __name__ == "__main__":
    os.environ.setdefault("EMBEDDING_PROVIDER", "jina")
    main()
