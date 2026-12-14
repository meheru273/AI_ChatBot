"""The labelled retrieval set and how a hit is judged relevant.

Labels name a source and a short phrase, not a chunk id: a retrieved chunk is
relevant if it comes from that source and contains the phrase. Chunk ids
change whenever the chunker does, and the chunking experiment changes the
chunker; labels written this way stay valid across all of them.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path

from app.rag.vectorstore import RetrievedChunk

QUESTIONS = Path(__file__).with_name("questions.jsonl")


@dataclass(frozen=True)
class Question:
    q: str
    relevant: tuple[tuple[str, str], ...]  # (source prefix, phrase)

    def judges(self, hit: RetrievedChunk) -> bool:
        text = _normalise(hit.text)
        return any(
            hit.source.startswith(source) and _normalise(phrase) in text
            for source, phrase in self.relevant
        )


def _normalise(text: str) -> str:
    """Lowercase and collapse whitespace: source files wrap lines mid-phrase."""
    return " ".join(text.lower().split())


def load_questions(path: Path = QUESTIONS) -> list[Question]:
    rows = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]
    return [Question(r["q"], tuple(tuple(x) for x in r["relevant"])) for r in rows if r]
