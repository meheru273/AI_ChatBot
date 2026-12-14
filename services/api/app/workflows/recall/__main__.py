"""Recall responder: an ambient agent that wakes on alerts.fsa.v1.

    cd services/api
    uv run python -m app.workflows.recall

For each alert and each tenant it runs the recall workflow up to the approval,
then commits the offset. Decisions arrive through the database (the API or
`python -m app.workflows.approve`), and it carries them out within a second.
"""

from __future__ import annotations

import asyncio
import logging
import sys
from contextlib import suppress

from confluent_kafka import KafkaException
from stream.contracts import FSA_ALERTS, dlq
from stream.kafka.clients import make_consumer, make_producer
from stream.kafka.serde import AvroCodec

from app.db.checkpoints import open_checkpointer
from app.db.mongo import init_mongo
from app.db.postgres import run_query
from app.tenancy import as_tenant
from app.workflows.recall.graph import build_recall_graph
from app.workflows.recall.runner import handle_alert, resume_decided

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
logging.getLogger("httpx").setLevel(logging.WARNING)
log = logging.getLogger("recall-responder")

GROUP_ID = "recall-responder"
RETRY_SECONDS = 30


async def run() -> None:
    await init_mongo()
    tenants = [r[0] for r in run_query("SELECT tenant_ids()")]
    consumer = make_consumer(GROUP_ID)
    dlq_producer = make_producer()
    codec = AvroCodec(FSA_ALERTS)
    consumer.subscribe([FSA_ALERTS.topic])
    log.info("watching %s for %s", FSA_ALERTS.topic, ", ".join(tenants))

    async with open_checkpointer() as saver:
        graph = build_recall_graph(saver)
        try:
            while True:
                # Where a stop signal takes effect: see app/memory/__main__.py.
                await asyncio.sleep(0)
                for tenant in tenants:
                    with as_tenant(tenant):
                        await _carry_on(resume_decided(graph))

                msg = consumer.poll(1.0)
                if msg is None:
                    continue
                if msg.error():
                    raise KafkaException(msg.error())
                try:
                    alert = codec.decode(msg.value())
                except Exception as exc:  # noqa: BLE001 - undecodable: park it
                    log.warning("to DLQ: offset %s: %s", msg.offset(), exc)
                    dlq_producer.produce(dlq(msg.topic()), msg.value(), msg.key())
                    dlq_producer.flush()
                    consumer.commit(msg, asynchronous=False)
                    continue

                # Checkpoints are JSON-like, and the key needs a stable text form.
                alert["modified"] = alert["modified"].isoformat()
                for tenant in tenants:
                    with as_tenant(tenant):
                        await _until_handled(graph, alert, tenant)
                consumer.commit(msg, asynchronous=False)
        finally:
            log.info("stopping")
            consumer.close()


async def _until_handled(graph, alert: dict, tenant: str) -> None:
    """A safety alert is never skipped: wait out a rate limit or an outage."""
    while True:
        try:
            outcome = await handle_alert(graph, alert)
            log.info("%s %s: %s", tenant, alert["alert_id"], outcome)
            return
        except Exception as exc:  # noqa: BLE001
            log.warning("%s failed, retrying: %s", alert["alert_id"], exc)
            await asyncio.sleep(RETRY_SECONDS)


async def _carry_on(work) -> None:
    try:
        await work
    except Exception:  # noqa: BLE001 - the decision stays recorded; next tick retries
        log.exception("could not finish a decided action")


if __name__ == "__main__":
    # psycopg's async driver can't use Windows' default Proactor event loop.
    factory = asyncio.SelectorEventLoop if sys.platform == "win32" else None
    with suppress(KeyboardInterrupt):
        asyncio.run(run(), loop_factory=factory)
