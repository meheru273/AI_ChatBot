"""Create topics and register schemas. Safe to run repeatedly.

    uv run python -m stream.admin.topics

Topics are created explicitly (the broker's auto-create is off) so partition
counts are a decision, not an accident: partitions cap consumer parallelism and
cannot be reduced later.
"""

from __future__ import annotations

from confluent_kafka.admin import (
    AdminClient,
    AlterConfigOpType,
    ConfigEntry,
    ConfigResource,
    NewTopic,
    ResourceType,
)
from confluent_kafka.schema_registry import Schema

from stream.config import get_settings
from stream.contracts import ALL, MENU_CDC_TOPIC, dlq
from stream.ingest.reindex import MENU_SIGNAL_TOPIC
from stream.kafka.serde import registry

COMPATIBILITY = "BACKWARD"


def ensure_topics() -> None:
    admin = AdminClient({"bootstrap.servers": get_settings().kafka_bootstrap})
    existing = set(admin.list_topics(timeout=10).topics)

    wanted = []
    for c in ALL:
        wanted.append(
            NewTopic(c.topic, num_partitions=c.partitions, replication_factor=1)
        )
        wanted.append(NewTopic(dlq(c.topic), num_partitions=1, replication_factor=1))
    # The CDC topic is written by Debezium, but created here like every other.
    wanted.append(NewTopic(MENU_CDC_TOPIC, num_partitions=3, replication_factor=1))
    wanted.append(NewTopic(dlq(MENU_CDC_TOPIC), num_partitions=1, replication_factor=1))
    # Debezium reads signals ("snapshot again") from here; it needs one partition.
    wanted.append(NewTopic(MENU_SIGNAL_TOPIC, num_partitions=1, replication_factor=1))

    new = [t for t in wanted if t.topic not in existing]
    if not new:
        return
    for topic, future in admin.create_topics(new).items():
        future.result()
        print(f"created topic {topic}")


def ensure_retention() -> None:
    """Applies to topics that already exist too, unlike the settings above."""
    changes = [
        ConfigResource(
            ResourceType.TOPIC,
            topic,
            incremental_configs=[
                ConfigEntry(
                    "retention.ms",
                    str(c.retention_days * 86_400_000),
                    incremental_operation=AlterConfigOpType.SET,
                )
            ],
        )
        for c in ALL
        if c.retention_days
        for topic in (c.topic, dlq(c.topic))
    ]
    admin = AdminClient({"bootstrap.servers": get_settings().kafka_bootstrap})
    for future in admin.incremental_alter_configs(changes).values():
        future.result()


def ensure_schemas() -> None:
    """Register each schema and pin its subject's compatibility mode.

    BACKWARD: consumers on the new schema can read data written with the
    previous one, so consumers upgrade first. It allows adding fields with a
    default and removing fields; it rejects adding a field without a default.
    """
    client = registry()
    for c in ALL:
        client.set_compatibility(c.subject, COMPATIBILITY)
        schema_id = client.register_schema(c.subject, Schema(c.schema, "AVRO"))
        print(f"{c.subject}: schema id {schema_id}, {COMPATIBILITY}")


if __name__ == "__main__":
    ensure_topics()
    ensure_retention()
    ensure_schemas()
