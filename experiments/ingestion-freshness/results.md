# Ingestion freshness: CDC vs polling

**Question.** How stale can the index get after a menu change, with Debezium CDC
compared with a scheduled poll?

**Setup.** `services/api/scripts/measure_freshness.py` changes one dish's price in
Mongo and polls `chunks` until the row's text shows the new price, 10 times. The
clock covers the whole path: Mongo → change stream → Debezium → Kafka → embedding
worker → Jina → Postgres. Laptop, all services in Docker except the worker. Run on
2026-12-07.

| Path | p50 | p95 | max |
|---|---|---|---|
| **CDC (measured)** | **1.70 s** | **1.90 s** | **1.96 s** |
| Poll every 5 min (expected) | ~150 s | ~285 s | ~300 s + processing |

The polling row is arithmetic, not a measurement: a change waits on average half
the interval for the next poll, and up to the whole interval at worst.

**Where the CDC time goes** (one run, from `indexed_at - source_changed_at` and a
timed embedding call):

- about 0.7 s is the Jina embedding request;
- up to 1 s is the worker's batch window (`consume(timeout=1.0)` waits to fill a
  batch);
- the rest is Debezium, Kafka and the Postgres write.

**Reading it.**

- The phase target was "within 10 seconds"; CDC beats it by 5×.
- The biggest single cost is the embedding call, which no pipeline design removes.
  The batch window is the tunable part: shorter means fresher, but more, smaller
  embedding requests (see `../embedding-batching`).
- Polling would also put a full read of the menu on Mongo every interval. CDC
  reads the change stream, which costs Mongo almost nothing.

**Decision.** CDC for the menu (D3's freshness promise), polling only where the
source can't push: the FSA API. A nightly full reindex covers what CDC can't
see (DR-23).
