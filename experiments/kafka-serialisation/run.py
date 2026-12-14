"""Experiment: JSON vs Avro for order events.

    uv run python experiments/kafka-serialisation/run.py

Same 10,000 simulated orders, encoded three ways. Measures bytes per message
and encode/decode time. No broker needed: this isolates the format itself.
Protobuf is left out: it needs a code-generation step, and Avro is what D5 chose.
"""

from __future__ import annotations

import io
import json
import random
import statistics
import time
import zlib
from datetime import UTC, datetime

from fastavro import parse_schema, schemaless_reader, schemaless_writer
from stream.contracts import ORDERS
from stream.simulator.menus import SEOULBIRD_MENU, Branch
from stream.simulator.orders import make_order

N = 10_000
REGISTRY_HEADER = 5  # magic byte + 4-byte schema id, added by the serializer

branch = Branch("seoulbird", "00000000-0000-4000-8000-000000000001", "Camden", 1.0)
rng = random.Random(42)
at = datetime(2026, 12, 4, 12, 30, tzinfo=UTC)
orders = [make_order(rng, branch, SEOULBIRD_MENU, at) for _ in range(N)]
schema = parse_schema(json.loads(ORDERS.schema))


def json_encode(o: dict) -> bytes:
    return json.dumps(
        {**o, "placed_at": int(o["placed_at"].timestamp() * 1000)}
    ).encode()


def avro_encode(o: dict) -> bytes:
    buf = io.BytesIO()
    schemaless_writer(buf, schema, o)
    return buf.getvalue()


def avro_decode(b: bytes) -> dict:
    return schemaless_reader(io.BytesIO(b), schema)


def timed(fn, items) -> tuple[list, float]:
    start = time.perf_counter()
    out = [fn(x) for x in items]
    return out, (time.perf_counter() - start) / len(items) * 1e6


json_bytes, json_enc_us = timed(json_encode, orders)
_, json_dec_us = timed(json.loads, json_bytes)
avro_bytes, avro_enc_us = timed(avro_encode, orders)
_, avro_dec_us = timed(avro_decode, avro_bytes)

json_size = statistics.mean(map(len, json_bytes))
avro_size = statistics.mean(map(len, avro_bytes)) + REGISTRY_HEADER
# Kafka compresses whole batches, not single messages; approximate a batch of 100.
json_batch = len(zlib.compress(b"".join(json_bytes[:100]))) / 100
avro_batch = len(zlib.compress(b"".join(avro_bytes[:100]))) / 100 + REGISTRY_HEADER

mean_lines = statistics.mean(len(o["items"]) for o in orders)
print(f"{N} orders, mean {mean_lines:.1f} lines each\n")
print(
    f"{'format':<8}{'bytes/msg':>10}{'compressed*':>13}{'encode us':>11}{'decode us':>11}"
)
print(
    f"{'json':<8}{json_size:>10.0f}{json_batch:>13.0f}{json_enc_us:>11.1f}{json_dec_us:>11.1f}"
)
print(
    f"{'avro':<8}{avro_size:>10.0f}{avro_batch:>13.0f}{avro_enc_us:>11.1f}{avro_dec_us:>11.1f}"
)
print("\n* zlib over a batch of 100, per message: roughly what batch compression sees")
