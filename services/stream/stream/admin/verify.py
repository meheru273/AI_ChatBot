"""Reconcile Kafka against Postgres: no lost orders, no double counts.

    uv run python -m stream.admin.verify

Reads every order in orders.v1 from the beginning (with a throwaway consumer
group, so the aggregator's offsets are untouched) and compares, per tenant:

    distinct order ids in Kafka  ==  processed_orders rows  ==  sum(order_count)

Run it once the aggregator has caught up (lag 0 in the Kafka UI).
"""

from __future__ import annotations

import uuid
from collections import defaultdict

from confluent_kafka import TopicPartition

from stream.contracts import ORDERS
from stream.db import connect, tenant_tx
from stream.kafka.clients import make_consumer
from stream.kafka.serde import AvroCodec
from stream.simulator.menus import TENANTS


def orders_in_kafka() -> tuple[dict[str, set], dict[str, int]]:
    """Distinct order ids per tenant, plus the total message count."""
    consumer = make_consumer(f"verify-{uuid.uuid4()}")
    codec = AvroCodec(ORDERS)
    meta = consumer.list_topics(ORDERS.topic, timeout=10).topics[ORDERS.topic]

    # Assign every partition from offset 0 and remember where each one ends.
    remaining = {}
    for p in meta.partitions:
        _low, high = consumer.get_watermark_offsets(TopicPartition(ORDERS.topic, p))
        if high > 0:
            remaining[p] = high
    consumer.assign([TopicPartition(ORDERS.topic, p, 0) for p in remaining])

    ids: dict[str, set] = defaultdict(set)
    messages: dict[str, int] = defaultdict(int)
    while remaining:
        for msg in consumer.consume(num_messages=1000, timeout=2.0):
            if msg.error():
                continue
            order = codec.decode(msg.value())
            ids[order["tenant_id"]].add(str(order["order_id"]))
            messages[order["tenant_id"]] += 1
            if msg.offset() + 1 >= remaining.get(msg.partition(), 0):
                remaining.pop(msg.partition(), None)
    consumer.close()
    return ids, messages


def counts_in_postgres() -> dict[str, tuple[int, int]]:
    out = {}
    with connect() as conn:
        for tenant_id in TENANTS:
            with tenant_tx(conn, tenant_id):
                processed = conn.execute(
                    "SELECT count(*) FROM processed_orders"
                ).fetchone()
                windowed = conn.execute(
                    "SELECT coalesce(sum(order_count), 0) FROM sales_windows"
                ).fetchone()
            out[tenant_id] = (processed[0], windowed[0])
    return out


def main() -> None:
    kafka_ids, kafka_messages = orders_in_kafka()
    pg = counts_in_postgres()

    ok = True
    print(
        f"{'tenant':<10} {'messages':>9} {'distinct':>9} "
        f"{'processed':>10} {'windowed':>9}"
    )
    for tenant_id in TENANTS:
        distinct = len(kafka_ids[tenant_id])
        processed, windowed = pg[tenant_id]
        print(
            f"{tenant_id:<10} {kafka_messages[tenant_id]:>9} {distinct:>9} "
            f"{processed:>10} {windowed:>9}"
        )
        ok &= distinct == processed == windowed
    print("OK: every order counted exactly once" if ok else "MISMATCH")
    raise SystemExit(0 if ok else 1)


if __name__ == "__main__":
    main()
