"""Embedding worker: keeps the pgvector index in step with its sources.

    cd services/api
    uv run python -m app.indexing

Consumes menu.cdc.v1 (Debezium, from Mongo) and docs.ingested.v1 (Airflow),
embeds what changed, and upserts or deletes rows in `chunks`. Same commit
discipline as the sales aggregator (DR-19): database first, offsets second, and
every write idempotent, so a crash or a replay is harmless.
"""

from __future__ import annotations

import logging

from confluent_kafka import KafkaException
from stream.config import get_settings as get_stream_settings
from stream.contracts import DOCS_INGESTED, MENU_CDC_TOPIC, dlq
from stream.kafka.clients import make_consumer, make_producer
from stream.kafka.serde import AvroCodec

from app.config import get_settings
from app.indexing import store
from app.indexing.apply import INDEX_DIMENSION, apply_ops
from app.indexing.ops import CategoryNames, from_cdc, from_doc
from app.rag.embeddings import get_embedding_provider

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
for noisy in ("httpx", "app.rag.embeddings"):
    logging.getLogger(noisy).setLevel(logging.WARNING)
log = logging.getLogger("embedding-worker")

GROUP_ID = "embedding-worker"
BATCH_SIZE = 200
# The Mongo menu is the Banchan ordering app's database: a single-tenant source.
CDC_TENANT = "banchan"


def run() -> None:
    settings = get_settings()
    embedder = get_embedding_provider()
    if embedder.dimension != INDEX_DIMENSION:
        raise SystemExit(
            f"{embedder.spec.describe()} gives {embedder.dimension}-dim vectors; "
            f"the index column is vector({INDEX_DIMENSION}). Use jina-embeddings-v3."
        )

    categories = CategoryNames(settings.mongo_uri, settings.mongo_db)
    docs_codec = AvroCodec(DOCS_INGESTED)
    conn = store.connect(get_stream_settings().postgres_app_dsn)
    consumer = make_consumer(GROUP_ID)
    dlq_producer = make_producer()
    consumer.subscribe([MENU_CDC_TOPIC, DOCS_INGESTED.topic])
    log.info("embedding with %s", embedder.spec.describe())

    try:
        while True:
            messages = consumer.consume(num_messages=BATCH_SIZE, timeout=1.0)
            if not messages:
                continue

            ops = []
            for msg in messages:
                if msg.error():
                    raise KafkaException(msg.error())
                if msg.value() is None:
                    continue  # tombstone: nothing to do, the delete came first
                try:
                    if msg.topic() == MENU_CDC_TOPIC:
                        ops.append(from_cdc(msg.value(), CDC_TENANT, categories))
                    else:
                        ops.append(from_doc(docs_codec.decode(msg.value())))
                except Exception as exc:  # noqa: BLE001 - park it, keep the partition moving
                    log.warning("to DLQ: %s@%s: %s", msg.topic(), msg.offset(), exc)
                    dlq_producer.produce(dlq(msg.topic()), msg.value(), msg.key())

            dlq_producer.flush()
            stats = apply_ops(conn, ops, embedder)
            consumer.commit(asynchronous=False)
            log.info(
                "batch: %d messages -> embedded %d, unchanged %d, deleted %d, "
                "collapsed %d",
                len(messages),
                stats.embedded,
                stats.unchanged,
                stats.deleted,
                stats.collapsed,
            )
    except KeyboardInterrupt:
        log.info("stopping")
    finally:
        consumer.close()
        conn.close()


if __name__ == "__main__":
    run()
