"""Event contracts: one Avro schema and one topic per event type.

The `.v1` suffix is the topic's major version. Compatible changes (adding a
field with a default) evolve the schema in place under the registry's
compatibility check; a breaking change gets a new topic, `.v2`.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

_DIR = Path(__file__).parent


@dataclass(frozen=True)
class Contract:
    topic: str
    schema_file: str
    partitions: int
    retention_days: int | None = None  # None: the broker's default

    @property
    def schema(self) -> str:
        return (_DIR / self.schema_file).read_text(encoding="utf-8")

    @property
    def subject(self) -> str:
        """Schema Registry subject under the default TopicNameStrategy."""
        return f"{self.topic}-value"


ORDERS = Contract("orders.v1", "order_placed.avsc", partitions=6)
REVIEWS = Contract("reviews.v1", "review_posted.avsc", partitions=3)
# Personal data: Kafka can't delete one guest's messages on request, so they
# expire quickly instead (phase 6, right to erasure).
CONVERSATION_TURNS = Contract(
    "conversation.turns.v1", "conversation_turn.avsc", partitions=3, retention_days=1
)
FSA_ALERTS = Contract("alerts.fsa.v1", "fsa_alert.avsc", partitions=1)
DOCS_INGESTED = Contract("docs.ingested.v1", "doc_ingested.avsc", partitions=3)
AGENT_ACTIONS = Contract("agent.actions.v1", "agent_action.avsc", partitions=3)
AUDIT = Contract("audit.v1", "audit_entry.avsc", partitions=3, retention_days=365)

ALL = (
    ORDERS,
    REVIEWS,
    CONVERSATION_TURNS,
    FSA_ALERTS,
    DOCS_INGESTED,
    AGENT_ACTIONS,
    AUDIT,
)

# Written by Debezium (Kafka Connect) as plain JSON, not Avro: the Debezium
# image ships no Avro converter (DR-22). Keyed by menu item id, so changes
# to one dish stay in order.
MENU_CDC_TOPIC = "menu.cdc.v1"


def dlq(topic: str) -> str:
    """Dead-letter topic for messages a consumer cannot process."""
    return f"{topic}.dlq"
