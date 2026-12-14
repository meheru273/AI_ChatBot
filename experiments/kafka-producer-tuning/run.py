"""Experiment: producer acks x compression x batching.

    docker compose --profile core --profile stream up -d
    uv run python experiments/kafka-producer-tuning/run.py

Sends the same 20,000 Avro-encoded orders under each configuration to a
fresh topic, and measures throughput, p50/p99 delivery latency (send -> broker
ack) and bytes on the broker's disk. Each variant gets its own topic, deleted
afterwards.
"""

from __future__ import annotations

import io
import json
import random
import statistics
import subprocess
import time
from datetime import UTC, datetime

from confluent_kafka import Producer
from confluent_kafka.admin import AdminClient, NewTopic
from fastavro import parse_schema, schemaless_writer
from stream.config import get_settings
from stream.contracts import ORDERS
from stream.simulator.menus import SEOULBIRD_MENU, Branch
from stream.simulator.orders import make_order

N = 20_000
VARIANTS = [
    # name,               acks,  compression, linger.ms
    ("acks1-none-0ms", "1", "none", 0),
    ("acksall-none-0ms", "all", "none", 0),
    ("acksall-none-20ms", "all", "none", 20),
    ("acksall-lz4-20ms", "all", "lz4", 20),
    ("acksall-zstd-20ms", "all", "zstd", 20),
]

bootstrap = get_settings().kafka_bootstrap
admin = AdminClient({"bootstrap.servers": bootstrap})
schema = parse_schema(json.loads(ORDERS.schema))
branch = Branch("seoulbird", "00000000-0000-4000-8000-000000000001", "Camden", 1.0)
rng = random.Random(42)
at = datetime(2026, 12, 4, 12, 30, tzinfo=UTC)


def encode(o: dict) -> bytes:
    buf = io.BytesIO()
    schemaless_writer(buf, schema, o)
    return buf.getvalue()


payloads = [encode(make_order(rng, branch, SEOULBIRD_MENU, at)) for _ in range(N)]


def disk_bytes(topic: str) -> int:
    out = subprocess.run(
        [
            "docker",
            "compose",
            "exec",
            "-T",
            "kafka",
            "sh",
            "-c",
            f"cat /var/lib/kafka/data/{topic}-0/*.log | wc -c",
        ],
        capture_output=True,
        text=True,
        check=True,
    )
    return int(out.stdout.strip())


def run_variant(name: str, acks: str, compression: str, linger: int) -> dict:
    topic = f"exp.producer.{name}"
    admin.create_topics([NewTopic(topic, 1, 1)])[topic].result()
    producer = Producer(
        {
            "bootstrap.servers": bootstrap,
            "acks": acks,
            "compression.type": compression,
            "linger.ms": linger,
            "enable.idempotence": acks == "all",
        }
    )
    latencies: list[float] = []

    def delivered_since(sent: float):
        """Callback recording send -> broker-ack time for one message."""
        return lambda _err, _msg: latencies.append(time.perf_counter() - sent)

    start = time.perf_counter()
    for p in payloads:
        producer.produce(topic, p, on_delivery=delivered_since(time.perf_counter()))
        producer.poll(0)
    producer.flush()
    elapsed = time.perf_counter() - start

    time.sleep(1)  # let the segment reach disk before measuring
    # Only the .log segments hold data; the index files are preallocated (~20 MB).
    size = disk_bytes(topic)
    admin.delete_topics([topic])[topic].result()
    q = statistics.quantiles(latencies, n=100)
    return {
        "msgs_s": N / elapsed,
        "p50_ms": q[49] * 1e3,
        "p99_ms": q[98] * 1e3,
        "disk_kb": size / 1024,
    }


REPEATS = 3

print(
    f"{N} messages, mean payload {statistics.mean(map(len, payloads)):.0f} bytes, "
    f"{REPEATS} runs per variant (mean +/- stdev)\n"
)
print(f"{'variant':<20}{'msgs/s':>16}{'p50 ms':>9}{'p99 ms':>9}{'disk KB':>9}")
for variant in VARIANTS:
    runs = [run_variant(*variant) for _ in range(REPEATS)]
    rate = [r["msgs_s"] for r in runs]
    print(
        f"{variant[0]:<20}{statistics.mean(rate):>9.0f}"
        f" +/- {statistics.stdev(rate):>5.0f}"
        f"{statistics.median(r['p50_ms'] for r in runs):>9.0f}"
        f"{statistics.median(r['p99_ms'] for r in runs):>9.0f}"
        f"{runs[0]['disk_kb']:>9.0f}"
    )
