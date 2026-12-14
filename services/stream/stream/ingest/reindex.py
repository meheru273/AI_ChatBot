"""Nightly reconciliation: catch whatever the streams missed.

Streams can miss things: a category renamed in Mongo changes every dish passage
in that category, but CDC only emits events for the category document itself.
A deleted knowledge file emits nothing at all. The reindex fixes both:

1. ask Debezium to re-snapshot the menu, so every dish passage is re-rendered
   (the worker skips chunks whose content hash is unchanged, so this is cheap);
2. delete chunks whose source no longer exists (orphans).
"""

from __future__ import annotations

import json

from pymongo import MongoClient

from stream.config import get_settings
from stream.db import connect, tenant_tx
from stream.ingest.publisher import DocPublisher
from stream.kafka.clients import make_producer

MENU_SIGNAL_TOPIC = "menu.cdc.signals"
CONNECTOR_TOPIC_PREFIX = "menu"  # topic.prefix in platform/connect/menu-cdc.json
MENU_COLLECTIONS = ["menu.menuitems", "menu.restaurants"]


def request_menu_snapshot() -> None:
    """Send Debezium an execute-snapshot signal over Kafka.

    Kafka signalling means nothing is written to the source database, which in
    production is the ordering app's Atlas cluster and read-only to us.
    """
    signal = {
        "type": "execute-snapshot",
        "data": {"data-collections": MENU_COLLECTIONS, "type": "blocking"},
    }
    producer = make_producer()
    producer.produce(
        MENU_SIGNAL_TOPIC, json.dumps(signal).encode(), CONNECTOR_TOPIC_PREFIX
    )
    producer.flush()


def indexed_ids(tenant_id: str, prefix: str) -> set[str]:
    """Chunk ids in the index that start with `prefix`, e.g. 'kb:'."""
    with connect() as conn, tenant_tx(conn, tenant_id):
        rows = conn.execute(
            "SELECT id FROM chunks WHERE id LIKE %s", (prefix + "%",)
        ).fetchall()
    return {r[0] for r in rows}


def menu_source_ids() -> set[str]:
    """Chunk ids that the current Mongo menu should produce."""
    settings = get_settings()
    with MongoClient(settings.mongo_uri, serverSelectionTimeoutMS=5000) as client:
        db = client[settings.mongo_db]
        items = {f"menu:{d['_id']}" for d in db.menuitems.find({}, {"_id": 1})}
        places = {f"restaurant:{d['_id']}" for d in db.restaurants.find({}, {"_id": 1})}
    return items | places


def delete_orphans(
    publisher: DocPublisher, tenant_id: str, prefix: str, doc_type: str, keep: set[str]
) -> int:
    """Publish deletes for indexed chunks under `prefix` that are not in `keep`."""
    orphans = indexed_ids(tenant_id, prefix) - keep
    for doc_id in sorted(orphans):
        publisher.delete(tenant_id, doc_id, doc_type)
    return len(orphans)
