"""Nightly reconciliation of the index with its sources.

The streaming path is fast but can miss things (see stream/ingest/reindex.py):
a renamed category changes many dish passages, and a deleted knowledge file
emits no event. This batch path catches both. Lambda architecture in miniature:
a speed layer (CDC) plus a slow, complete correction layer (this DAG).
"""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path

from airflow.sdk import Asset, dag, task

INDEX = Asset("pgvector://chunks")
KNOWLEDGE = Path("/opt/banchan/knowledge")
TENANT = "banchan"


@dag(
    schedule="0 3 * * *",
    start_date=datetime(2026, 12, 1, tzinfo=UTC),
    catchup=False,
    max_active_runs=1,
    tags=["ingest", "pgvector"],
)
def nightly_reindex():
    @task
    def knowledge_base() -> dict:
        from stream.ingest.knowledge import DOC_TYPE, knowledge_docs
        from stream.ingest.publisher import DocPublisher
        from stream.ingest.reindex import delete_orphans

        docs = knowledge_docs(KNOWLEDGE, TENANT)
        publisher = DocPublisher()
        for doc in docs:
            publisher.upsert(doc)
        removed = delete_orphans(
            publisher, TENANT, "kb:", DOC_TYPE, {d.doc_id for d in docs}
        )
        publisher.flush()
        return {"published": len(docs), "deleted": removed}

    @task
    def menu() -> dict:
        from stream.ingest.publisher import DocPublisher
        from stream.ingest.reindex import (
            delete_orphans,
            menu_source_ids,
            request_menu_snapshot,
        )

        # Re-render every dish through the normal CDC path...
        request_menu_snapshot()
        # ...and remove chunks for dishes that no longer exist.
        keep = menu_source_ids()
        publisher = DocPublisher()
        removed = delete_orphans(publisher, TENANT, "menu:", "menu_item", keep)
        removed += delete_orphans(publisher, TENANT, "restaurant:", "restaurant", keep)
        publisher.flush()
        return {"snapshot_requested": True, "deleted": removed}

    @task(outlets=[INDEX])
    def done(kb: dict, menu_result: dict) -> None:
        print(f"knowledge: {kb}  menu: {menu_result}")

    done(knowledge_base(), menu())


nightly_reindex()
