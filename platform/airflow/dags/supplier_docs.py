"""Ingest supplier spec-sheet PDFs: parse, chunk, publish to docs.ingested.v1.

The embedding worker does the embedding. This DAG only decides *what* should be
in the index; re-publishing unchanged pages is cheap, because the worker skips
chunks whose content hash hasn't changed.
"""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path

from airflow.sdk import Asset, dag, task

SUPPLIER_CHUNKS = Asset("pgvector://chunks/supplier_doc")
FOLDER = Path("/opt/banchan/data/supplier_docs")
TENANT = "banchan"


@dag(
    schedule="@daily",
    start_date=datetime(2026, 12, 1, tzinfo=UTC),
    catchup=False,
    max_active_runs=1,
    tags=["ingest", "pgvector"],
)
def supplier_docs():
    @task(outlets=[SUPPLIER_CHUNKS])
    def publish() -> dict:
        from stream.ingest.publisher import DocPublisher
        from stream.ingest.reindex import delete_orphans
        from stream.ingest.supplier_pdfs import DOC_TYPE, supplier_docs

        docs = supplier_docs(FOLDER, TENANT)
        publisher = DocPublisher()
        for doc in docs:
            publisher.upsert(doc)
        # A PDF removed from the folder must leave the index too.
        removed = delete_orphans(
            publisher, TENANT, "supplier:", DOC_TYPE, {d.doc_id for d in docs}
        )
        publisher.flush()
        return {"published": len(docs), "deleted": removed}

    publish()


supplier_docs()
