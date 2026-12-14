"""What each memory variant puts in the prompt for a question about a guest."""

from __future__ import annotations

from datetime import datetime, timedelta

from app.memory.recall import recall
from app.rag.embeddings import get_embedding_provider

TOP_TURNS = 6


def history(guest: dict, now: datetime) -> list[str]:
    return [
        f"{now - timedelta(days=s['days_ago']):%d %b %Y} {t['role'].upper()}: {t['content']}"
        for s in guest["sessions"]
        for t in s["turns"]
    ]


class NoMemory:
    name = "no memory"

    def context(self, guest: dict, question: str, now: datetime) -> str:
        return ""


class FullHistory:
    """Every past turn. The ceiling on these short histories; it doesn't scale."""

    name = "full history"

    def context(self, guest: dict, question: str, now: datetime) -> str:
        return "\n".join(history(guest, now))


class PlainRetrieval:
    """The baseline: embed every past turn, return the nearest."""

    name = "plain retrieval"

    def __init__(self) -> None:
        self._vectors: dict[str, list[list[float]]] = {}

    def context(self, guest: dict, question: str, now: datetime) -> str:
        turns = history(guest, now)
        embedder = get_embedding_provider()
        vectors = self._vectors.setdefault(
            guest["guest"], []
        ) or embedder.embed_documents(turns)
        self._vectors[guest["guest"]] = vectors
        q = embedder.embed_query(question)
        score = [sum(a * b for a, b in zip(q, v, strict=True)) for v in vectors]
        best = sorted(range(len(turns)), key=lambda i: -score[i])[:TOP_TURNS]
        return "\n".join(turns[i] for i in sorted(best))


class TypedMemory:
    """Ours: facts and episodes the consolidator extracted."""

    name = "typed memory"

    def context(self, guest: dict, question: str, now: datetime) -> str:
        return recall(f"eval-{guest['guest']}", question, now)
