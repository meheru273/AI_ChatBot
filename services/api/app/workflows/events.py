"""Publish what happened to an action to agent.actions.v1."""

from __future__ import annotations

from datetime import UTC, datetime
from functools import lru_cache

from stream.contracts import AGENT_ACTIONS
from stream.kafka.clients import make_producer
from stream.kafka.serde import AvroCodec

from app.tenancy import current_tenant
from app.workflows.actions import Action


@lru_cache
def _producer():
    return make_producer()


@lru_cache
def _codec() -> AvroCodec:
    return AvroCodec(AGENT_ACTIONS)


def publish_action(action: Action, status: str, actor: str) -> None:
    """Waits for the broker: the step that calls this only counts as done, and
    is only checkpointed, once the event is safely written."""
    event = {
        "action_id": str(action.id),
        "tenant_id": current_tenant(),
        "kind": action.kind,
        "status": status,
        "actor": actor,
        "summary": action.summary,
        "occurred_at": datetime.now(UTC),
    }
    producer = _producer()
    producer.produce(AGENT_ACTIONS.topic, _codec().encode(event), str(action.id))
    if producer.flush(10):
        raise ConnectionError("agent.actions.v1: event not delivered")
