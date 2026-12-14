"""Publish each exchange to conversation.turns.v1 for the consolidator."""

from __future__ import annotations

import logging
import uuid
from datetime import UTC, datetime
from functools import lru_cache

from stream.contracts import CONVERSATION_TURNS
from stream.kafka.clients import make_producer
from stream.kafka.serde import AvroCodec

from app.tenancy import current_tenant

logger = logging.getLogger(__name__)


@lru_cache
def _producer():
    return make_producer()


@lru_cache
def _codec() -> AvroCodec:
    return AvroCodec(CONVERSATION_TURNS)


def publish_exchange(user_id: str, thread_id: str, question: str, answer: str) -> None:
    """Never raises: losing a memory is better than failing a chat.

    Keyed by thread, so a conversation's turns stay in order.
    """
    try:
        for role, content in (("user", question), ("assistant", answer)):
            turn = {
                "turn_id": uuid.uuid4(),
                "tenant_id": current_tenant(),
                "thread_id": thread_id,
                "user_id": user_id,
                "role": role,
                "content": content,
                "created_at": datetime.now(UTC),
            }
            _producer().produce(
                CONVERSATION_TURNS.topic, _codec().encode(turn), thread_id
            )
        _producer().poll(0)
    except Exception as exc:  # noqa: BLE001
        logger.warning("Turns not published, this chat won't be remembered: %s", exc)


def flush() -> None:
    """Deliver what is still buffered, at shutdown."""
    if _producer.cache_info().currsize:
        _producer().flush(5)
