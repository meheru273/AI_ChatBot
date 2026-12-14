"""Knowledge-base markdown -> chunks.

Same splitter settings as the API's FAISS build (500 characters, 50 overlap,
heading boundaries first), so both indexes hold the same chunks until the
phase 3 chunking experiment says otherwise.
"""

from __future__ import annotations

import sys
from pathlib import Path

from langchain_text_splitters import RecursiveCharacterTextSplitter

from stream.ingest.publisher import Doc, DocPublisher

DOC_TYPE = "knowledge"
CHUNK_SIZE, CHUNK_OVERLAP = 500, 50

_splitter = RecursiveCharacterTextSplitter(
    chunk_size=CHUNK_SIZE,
    chunk_overlap=CHUNK_OVERLAP,
    separators=["\n## ", "\n### ", "\n\n", "\n", ". ", " ", ""],
)


def _title(text: str, path: Path) -> str:
    for line in text.splitlines():
        if line.startswith("# "):
            return line[2:].strip()
    return path.stem.replace("-", " ").title()


def knowledge_docs(folder: Path, tenant_id: str) -> list[Doc]:
    docs = []
    for path in sorted(folder.glob("*.md")):
        text = path.read_text(encoding="utf-8")
        title = _title(text, path)
        pieces = [p for p in _splitter.split_text(text) if p.strip()]
        docs.extend(
            Doc(
                tenant_id=tenant_id,
                doc_id=f"kb:{path.name}#{i}",
                doc_type=DOC_TYPE,
                source=title,
                content=piece,
                metadata={"file": path.name, "chunk_index": str(i)},
            )
            for i, piece in enumerate(pieces)
        )
    return docs


def main() -> None:
    """python -m stream.ingest.knowledge <folder> <tenant>: publish every chunk.

    Airflow does this nightly; the Kubernetes setup job does it once. Safe to
    repeat: the indexer skips chunks it already has.
    """
    folder, tenant_id = sys.argv[1:]
    publisher = DocPublisher()
    for doc in knowledge_docs(Path(folder), tenant_id):
        publisher.upsert(doc)
    print(f"published {publisher.flush()} chunks")


if __name__ == "__main__":
    main()
