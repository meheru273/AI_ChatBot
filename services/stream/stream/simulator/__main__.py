"""Order simulator: streams realistic orders and reviews into Kafka.

    uv run python -m stream.simulator                  # 60x: one hour per minute
    uv run python -m stream.simulator --speed 0 --days 7 --start 2026-12-01
                                                       # a week, as fast as possible

Time is simulated: the clock advances one minute per step, and `--speed`
decides how much real time a step takes. Seeded, so a run is reproducible:
the same seed and start produce the same order ids.
"""

from __future__ import annotations

import argparse
import logging
import random
import time
from datetime import UTC, datetime, timedelta

from stream.admin.topics import ensure_topics
from stream.contracts import ORDERS, REVIEWS
from stream.db import connect
from stream.kafka.clients import make_producer
from stream.kafka.serde import AvroCodec
from stream.simulator.demand import orders_this_minute
from stream.simulator.menus import load_branches, load_menus
from stream.simulator.orders import make_order, maybe_review

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
log = logging.getLogger("simulator")


def parse_args() -> argparse.Namespace:
    p = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    p.add_argument(
        "--speed", type=float, default=60, help="sim seconds per real second; 0 = max"
    )
    p.add_argument(
        "--start", type=datetime.fromisoformat, help="sim start (default: now)"
    )
    p.add_argument("--days", type=float, help="stop after this many simulated days")
    p.add_argument("--seed", type=int, default=42)
    return p.parse_args()


def run(args: argparse.Namespace) -> None:
    ensure_topics()
    with connect() as conn:
        branches = load_branches(conn)
    menus = load_menus()
    log.info("%d branches across %d tenants", len(branches), len(menus))

    producer = make_producer()
    orders_codec, reviews_codec = AvroCodec(ORDERS), AvroCodec(REVIEWS)
    rng = random.Random(args.seed)

    clock = (args.start or datetime.now(UTC)).replace(second=0, microsecond=0)
    if clock.tzinfo is None:
        clock = clock.replace(tzinfo=UTC)
    end = clock + timedelta(days=args.days) if args.days else None
    step_seconds = 60 / args.speed if args.speed else 0
    sent = 0

    try:
        while end is None or clock < end:
            for branch in branches:
                for _ in range(orders_this_minute(rng, clock, branch.factor)):
                    order = make_order(rng, branch, menus[branch.tenant_id], clock)
                    # Key by branch: one branch's orders stay ordered in one partition.
                    key = f"{branch.tenant_id}:{branch.id}"
                    producer.produce(ORDERS.topic, orders_codec.encode(order), key)
                    if review := maybe_review(rng, order):
                        producer.produce(REVIEWS.topic, reviews_codec.encode(review), key)
                    sent += 1
            producer.poll(0)  # serve delivery callbacks, keep the queue moving

            if clock.minute == 0:
                log.info(
                    "sim %s  orders sent: %d", clock.isoformat(timespec="minutes"), sent
                )
            clock += timedelta(minutes=1)
            if step_seconds:
                time.sleep(step_seconds)
    except KeyboardInterrupt:
        log.info("stopping")
    finally:
        producer.flush()
        log.info("done: %d orders", sent)


if __name__ == "__main__":
    run(parse_args())
