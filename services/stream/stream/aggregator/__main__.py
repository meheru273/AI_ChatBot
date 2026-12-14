"""Sales aggregator: orders.v1 -> 15-minute sales windows in Postgres.

    uv run python -m stream.aggregator

The order of operations is the whole design:

    1. poll a batch
    2. write it to Postgres (deduplicated by order_id) and commit
    3. commit the Kafka offsets

A crash after 2 and before 3 redelivers the batch; step 2 ignores what it has
already seen. A crash before 2 loses nothing, because the offsets were never
committed. That is at-least-once delivery with an exactly-once effect.
"""

from __future__ import annotations

import logging

from confluent_kafka import KafkaException

from stream.aggregator.store import apply_orders
from stream.contracts import ORDERS, dlq
from stream.db import connect
from stream.kafka.clients import make_consumer, make_producer
from stream.kafka.serde import AvroCodec

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
logging.getLogger("httpx").setLevel(logging.WARNING)  # registry lookups are noise
log = logging.getLogger("aggregator")

GROUP_ID = "sales-aggregator"
BATCH_SIZE = 500


def run() -> None:
    consumer = make_consumer(GROUP_ID)
    dlq_producer = make_producer()
    codec = AvroCodec(ORDERS)
    conn = connect()

    consumer.subscribe(
        [ORDERS.topic],
        on_assign=lambda _c, parts: log.info("assigned %s", _partitions(parts)),
        on_revoke=lambda _c, parts: log.info("revoked %s", _partitions(parts)),
    )
    log.info("consuming %s as group %r", ORDERS.topic, GROUP_ID)

    try:
        while True:
            messages = consumer.consume(num_messages=BATCH_SIZE, timeout=1.0)
            if not messages:
                continue

            orders = []
            for msg in messages:
                if msg.error():
                    raise KafkaException(msg.error())
                try:
                    orders.append(codec.decode(msg.value()))
                except Exception as exc:  # noqa: BLE001 - any undecodable bytes
                    # A poison message would otherwise block its partition forever.
                    log.warning("to DLQ: offset %s: %s", msg.offset(), exc)
                    dlq_producer.produce(dlq(ORDERS.topic), msg.value(), msg.key())

            dlq_producer.flush()
            applied = apply_orders(conn, orders)
            consumer.commit(asynchronous=False)
            log.info(
                "batch: %d messages, %d new orders, %d duplicates",
                len(messages),
                applied,
                len(orders) - applied,
            )
    except KeyboardInterrupt:
        log.info("stopping")
    finally:
        consumer.close()  # leaves the group cleanly, triggering a rebalance
        conn.close()


def _partitions(parts) -> list[int]:
    return [p.partition for p in parts]


if __name__ == "__main__":
    run()
