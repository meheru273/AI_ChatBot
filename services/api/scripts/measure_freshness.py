"""Measure index freshness: Mongo write -> searchable chunk in pgvector.

    docker compose --profile core --profile stream --profile cdc up -d
    uv run python -m app.indexing           # the embedding worker, in another terminal
    uv run python -m scripts.measure_freshness

Changes one dish's price in the local Mongo, polls the `chunks` row until its
text shows the new price, and repeats. The clock starts before the write and
stops when the row is readable, so it covers the whole path:

    Mongo -> change stream -> Debezium -> Kafka -> worker -> Jina -> Postgres

The original price is restored at the end.
"""

from __future__ import annotations

import statistics
import time

import psycopg
from pymongo import MongoClient
from stream.config import get_settings as stream_settings
from stream.db import tenant_tx

from app.config import get_settings

DISH = "Kimchi"
RUNS = 10
TIMEOUT_S = 30


def main() -> None:
    settings = get_settings()
    menu = MongoClient(settings.mongo_uri)[settings.mongo_db].menuitems
    original = menu.find_one({"name": DISH})
    chunk_id = f"menu:{original['_id']}"
    timings = []

    with psycopg.connect(stream_settings().postgres_app_dsn, autocommit=False) as pg:
        try:
            for run in range(RUNS):
                price = round(original["price"] + 0.01 * (run + 1), 2)
                start = time.perf_counter()
                menu.update_one({"_id": original["_id"]}, {"$set": {"price": price}})
                timings.append(_wait_for(pg, chunk_id, f"£{price:.2f}", start))
                print(
                    f"run {run + 1}: GBP {price:.2f} searchable after {timings[-1]:.2f}s"
                )
                time.sleep(1)
        finally:
            menu.update_one(
                {"_id": original["_id"]}, {"$set": {"price": original["price"]}}
            )

    q = statistics.quantiles(timings, n=20, method="inclusive")
    print(
        f"\nfreshness over {RUNS} runs: p50 {statistics.median(timings):.2f}s, "
        f"p95 {q[18]:.2f}s, max {max(timings):.2f}s"
    )


def _wait_for(pg: psycopg.Connection, chunk_id: str, needle: str, start: float) -> float:
    while time.perf_counter() - start < TIMEOUT_S:
        with tenant_tx(pg, "banchan"):
            row = pg.execute("SELECT content FROM chunks WHERE id = %s", (chunk_id,))
            content = row.fetchone()[0]
        if needle in content:
            return time.perf_counter() - start
        time.sleep(0.05)
    raise TimeoutError(
        f"{needle} not indexed within {TIMEOUT_S}s: is the worker running?"
    )


if __name__ == "__main__":
    main()
