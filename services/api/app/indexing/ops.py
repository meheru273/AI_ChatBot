"""Turn messages from either input topic into one shape: a ChunkOp.

menu.cdc.v1       Debezium JSON, one Mongo document per message
docs.ingested.v1  Avro DocIngested, one chunk per message (Airflow)
"""

from __future__ import annotations

import hashlib
import json
import time
from dataclasses import dataclass, field
from datetime import UTC, datetime

from pymongo import MongoClient

from app.db.models import MenuItem, Restaurant


@dataclass(frozen=True)
class ChunkOp:
    tenant_id: str
    chunk_id: str
    op: str  # "upsert" | "delete"
    doc_type: str = ""
    source: str = ""
    content: str = ""
    metadata: dict = field(default_factory=dict)
    changed_at: datetime | None = None

    @property
    def content_hash(self) -> str:
        return hashlib.sha256(self.content.encode()).hexdigest()


class CategoryNames:
    """Category id -> name, so a dish passage can say "Rice Bowls".

    CDC events carry only the category id. Categories change rarely, so they
    are cached, but only for a minute: a rename keeps the id, so a cache that
    refreshed only on unknown ids would serve the old name forever (found by
    the rename drill in the phase 2 lab).
    """

    TTL_S = 60

    def __init__(self, mongo_uri: str, db_name: str) -> None:
        self._client = MongoClient(mongo_uri, serverSelectionTimeoutMS=5000)
        self._db = self._client[db_name]
        self._names: dict[str, str] = {}
        self._loaded_at = 0.0

    def get(self, category_id: str | None) -> str | None:
        stale = time.monotonic() - self._loaded_at > self.TTL_S
        if category_id and (stale or category_id not in self._names):
            self._names = {str(c["_id"]): c["name"] for c in self._db.categories.find()}
            self._loaded_at = time.monotonic()
        return self._names.get(category_id or "")


def from_cdc(value: bytes, tenant_id: str, categories: CategoryNames) -> ChunkOp:
    """A Debezium change event (flattened by ExtractNewDocumentState)."""
    doc = json.loads(value)
    collection = doc.pop("__collection")
    deleted = doc.pop("__deleted") in (True, "true")
    changed_at = datetime.fromtimestamp(doc.pop("__source_ts_ms") / 1000, UTC)
    doc.pop("__op", None)

    prefix = {"menuitems": "menu", "restaurants": "restaurant"}[collection]
    chunk_id = f"{prefix}:{doc['_id']}"
    if deleted:
        return ChunkOp(tenant_id, chunk_id, "delete", changed_at=changed_at)

    if collection == "menuitems":
        item = MenuItem.model_validate(doc)
        item.category_name = categories.get(item.category_id)
        return ChunkOp(
            tenant_id,
            chunk_id,
            "upsert",
            doc_type="menu_item",
            source=f"menu:{item.name}",
            content=item.to_passage(),
            metadata={
                "item_id": item.id,
                "price": item.price,
                "allergens": item.allergens,
            },
            changed_at=changed_at,
        )

    place = Restaurant.model_validate(doc)
    return ChunkOp(
        tenant_id,
        chunk_id,
        "upsert",
        doc_type="restaurant",
        source=f"restaurant:{place.name}",
        content=place.to_passage(),
        metadata={"postcode": place.address.postcode},
        changed_at=changed_at,
    )


def from_doc(record: dict) -> ChunkOp:
    """A decoded DocIngested record."""
    return ChunkOp(
        tenant_id=record["tenant_id"],
        chunk_id=record["doc_id"],
        op=record["op"],
        doc_type=record["doc_type"],
        source=record["source"],
        content=record["content"] or "",
        metadata=dict(record["metadata"]),
        changed_at=record["emitted_at"],
    )
