"""Publish document chunks to docs.ingested.v1 for the embedding worker."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import UTC, datetime

from stream.contracts import DOCS_INGESTED
from stream.kafka.clients import make_producer
from stream.kafka.serde import AvroCodec


@dataclass(frozen=True)
class Doc:
    """One chunk to index. `doc_id` is stable, so re-publishing is an upsert."""

    tenant_id: str
    doc_id: str
    doc_type: str
    source: str
    content: str
    metadata: dict[str, str] = field(default_factory=dict)


class DocPublisher:
    def __init__(self) -> None:
        self._producer = make_producer()
        self._codec = AvroCodec(DOCS_INGESTED)
        self.sent = 0

    def upsert(self, doc: Doc) -> None:
        self._send(
            doc.tenant_id,
            doc.doc_id,
            op="upsert",
            doc_type=doc.doc_type,
            source=doc.source,
            content=doc.content,
            metadata=doc.metadata,
        )

    def delete(self, tenant_id: str, doc_id: str, doc_type: str) -> None:
        self._send(
            tenant_id, doc_id, op="delete", doc_type=doc_type, source="", content=None
        )

    def flush(self) -> int:
        self._producer.flush()
        return self.sent

    def _send(self, tenant_id: str, doc_id: str, **fields) -> None:
        value = {
            "tenant_id": tenant_id,
            "doc_id": doc_id,
            "metadata": {},
            "emitted_at": datetime.now(UTC),
            **fields,
        }
        # Keyed by chunk, so every version of one chunk lands in one partition
        # and an older version can never overtake a newer one.
        key = f"{tenant_id}:{doc_id}"
        self._producer.produce(DOCS_INGESTED.topic, self._codec.encode(value), key)
        self._producer.poll(0)
        self.sent += 1
