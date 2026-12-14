"""The audit log: every tool call, who made it, and what became of it.

It goes to Kafka (audit.v1), which only appends: no code path here can edit or
delete an entry. Argument values that are personal are left out.
"""

from __future__ import annotations

import json
import logging
import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime
from functools import lru_cache

from stream.contracts import AUDIT
from stream.kafka.clients import make_producer
from stream.kafka.serde import AvroCodec

from app.config import get_settings
from app.security.principal import current_principal
from app.tenancy import current_tenant

logger = logging.getLogger(__name__)

# For these tools, log only which fields were set.
PERSONAL = {"remember"}
MAX_ARGUMENTS = 500

# One thread: entries leave in order, and a slow broker never delays an answer.
_background = ThreadPoolExecutor(max_workers=1, thread_name_prefix="audit")


@lru_cache
def _producer():
    return make_producer()


@lru_cache
def _codec() -> AvroCodec:
    return AvroCodec(AUDIT)


def entry(role: str, tool: str, args: dict, outcome: str, reason: str = "") -> dict:
    principal = current_principal()
    shown = sorted(args) if tool in PERSONAL else args
    return {
        "event_id": str(uuid.uuid4()),
        "tenant_id": current_tenant(),
        "actor": principal.user_id if principal else "anonymous",
        "role": role,
        "tool": tool,
        "arguments": json.dumps(shown, default=str, ensure_ascii=False)[:MAX_ARGUMENTS],
        "outcome": outcome,
        "reason": reason,
        "occurred_at": datetime.now(UTC),
    }


def _send(event: dict, wait: bool) -> None:
    producer = _producer()
    producer.produce(AUDIT.topic, _codec().encode(event), event["tenant_id"])
    if wait and producer.flush(10):
        raise ConnectionError("audit.v1: entry not delivered")
    producer.poll(0)


def record(event: dict) -> None:
    """Log a finished call. Never delays or fails it."""
    if not get_settings().audit_enabled:
        return

    def send() -> None:
        try:
            _send(event, wait=False)
        except Exception as exc:  # noqa: BLE001
            logger.error("audit entry lost: %s: %s", event["tool"], exc)

    _background.submit(send)


def record_before_write(event: dict) -> None:
    """Log that a write is about to run. Raises if it can't be logged: a change
    nobody can trace must not happen."""
    if get_settings().audit_enabled:
        _send(event, wait=True)


def flush() -> None:
    """Wait for queued entries, then for Kafka to take them."""
    _background.submit(lambda: None).result()
    if _producer.cache_info().currsize:
        _producer().flush(5)
