"""Report on the index whenever it changes: asset-aware scheduling.

No cron here. This DAG runs when either upstream DAG updates an asset it
declared as an outlet. Downstream work follows the data, not the clock: if the
reindex runs late, the report runs late with it instead of reporting stale data.
"""

from __future__ import annotations

from datetime import UTC, datetime

from airflow.sdk import Asset, dag, task

INDEX = Asset("pgvector://chunks")
SUPPLIER_CHUNKS = Asset("pgvector://chunks/supplier_doc")


@dag(
    schedule=(INDEX | SUPPLIER_CHUNKS),
    start_date=datetime(2026, 12, 1, tzinfo=UTC),
    catchup=False,
    tags=["report"],
)
def index_report():
    @task
    def report() -> list[dict]:
        from stream.db import connect, tenant_tx

        with connect() as conn, tenant_tx(conn, "banchan"):
            rows = conn.execute(
                """
                SELECT doc_type, count(*),
                       round(extract(epoch FROM now() - max(indexed_at)))::int
                FROM chunks GROUP BY doc_type ORDER BY doc_type
                """
            ).fetchall()
        summary = [
            {"doc_type": t, "chunks": n, "last_indexed_s_ago": age}
            for t, n, age in rows
        ]
        for line in summary:
            print(line)
        return summary

    report()


index_report()
