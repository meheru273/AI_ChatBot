"""Memory consolidator: conversation.turns.v1 -> facts and episodes in Postgres.

    cd services/api
    uv run python -m app.memory

The same commit discipline as the other consumers (DR-19): turns are stored
first, offsets committed second. The model runs after both, on conversations
that have gone quiet, so a slow or rate-limited model never stalls the topic.
"""

from __future__ import annotations

import asyncio
import logging
import time
from collections import defaultdict
from contextlib import suppress
from datetime import UTC, datetime

from confluent_kafka import KafkaException
from stream.contracts import CONVERSATION_TURNS, dlq
from stream.kafka.clients import make_consumer, make_producer
from stream.kafka.serde import AvroCodec

from app.db.postgres import run_query
from app.memory.consolidate import consolidate, due_threads, store_turns
from app.tenancy import as_tenant

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
logging.getLogger("httpx").setLevel(logging.WARNING)
log = logging.getLogger("memory-consolidator")

GROUP_ID = "memory-consolidator"
# A failed conversation is tried again after a minute, then two, four... up to a
# day: one that always fails must not use up the model's quota.
RETRY_AFTER, MAX_RETRY_AFTER = 60.0, 86_400.0


async def run() -> None:
    consumer = make_consumer(GROUP_ID)
    dlq_producer = make_producer()
    codec = AvroCodec(CONVERSATION_TURNS)
    consumer.subscribe([CONVERSATION_TURNS.topic])
    tenants = [r[0] for r in run_query("SELECT tenant_ids()")]
    backoff: dict[str, tuple[float, float]] = {}  # thread -> (wait, not before)
    log.info("consuming %s for %s", CONVERSATION_TURNS.topic, ", ".join(tenants))

    try:
        while True:
            # Stopping cancels this task, which only takes effect at an await that
            # really pauses. Without one, an idle worker would never stop.
            await asyncio.sleep(0)
            messages = consumer.consume(num_messages=200, timeout=1.0)
            by_tenant: dict[str, list[dict]] = defaultdict(list)
            for msg in messages:
                if msg.error():
                    raise KafkaException(msg.error())
                try:
                    turn = codec.decode(msg.value())
                    by_tenant[turn["tenant_id"]].append(turn)
                except Exception as exc:  # noqa: BLE001 - park it, keep the partition moving
                    log.warning("to DLQ: offset %s: %s", msg.offset(), exc)
                    dlq_producer.produce(dlq(msg.topic()), msg.value(), msg.key())
            if messages:
                dlq_producer.flush()
                for tenant, turns in by_tenant.items():
                    with as_tenant(tenant):
                        log.info("%s: stored %d turns", tenant, store_turns(turns))
                consumer.commit(asynchronous=False)

            for tenant in tenants:
                with as_tenant(tenant):
                    await consolidate_due(backoff)
    finally:
        log.info("stopping")
        consumer.close()


async def consolidate_due(backoff: dict[str, tuple[float, float]]) -> None:
    for thread in due_threads(datetime.now(UTC)):
        wait, not_before = backoff.get(thread, (RETRY_AFTER, 0.0))
        if time.monotonic() < not_before:
            continue
        try:
            outcomes = await consolidate(thread)
            log.info("%s: %s", thread, outcomes or "no facts")
            backoff.pop(thread, None)
        except Exception as exc:  # noqa: BLE001 - usually a rate limit; stays pending
            log.warning("%s failed, retrying in %.0f s: %s", thread, wait, exc)
            longer = min(wait * 2, MAX_RETRY_AFTER)
            backoff[thread] = (longer, time.monotonic() + wait)


if __name__ == "__main__":
    with suppress(KeyboardInterrupt):
        asyncio.run(run())
