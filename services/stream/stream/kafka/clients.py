"""Producer and consumer construction, with the settings that matter spelled out."""

from __future__ import annotations

from confluent_kafka import Consumer, Producer

from stream.config import get_settings


def make_producer(**overrides: object) -> Producer:
    """A durable producer.

    `acks=all` waits for every in-sync replica, and idempotence stops a retried
    send from writing the same message twice. On our one-broker cluster the
    replica set is just the leader, but the settings are what production needs.
    """
    conf = {
        "bootstrap.servers": get_settings().kafka_bootstrap,
        "acks": "all",
        "enable.idempotence": True,
        "linger.ms": 20,
        "compression.type": "zstd",
    }
    conf.update(overrides)
    return Producer(conf)


def make_consumer(group_id: str, **overrides: object) -> Consumer:
    """A consumer that commits offsets only when told to.

    Auto-commit would mark messages done on a timer, whether or not they were
    processed, so a crash could skip them. We commit after the database write.
    """
    conf = {
        "bootstrap.servers": get_settings().kafka_bootstrap,
        "group.id": group_id,
        "enable.auto.commit": False,
        "auto.offset.reset": "earliest",
        # Cooperative rebalancing moves only the partitions that must move,
        # instead of stopping every consumer in the group.
        "partition.assignment.strategy": "cooperative-sticky",
    }
    conf.update(overrides)
    return Consumer(conf)
