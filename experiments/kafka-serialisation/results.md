# Serialisation: JSON vs Avro

**Hypothesis.** Avro messages are much smaller than JSON, because field names are in
the schema, not in every message.

**Setup.** The same 10,000 simulated orders (mean 2.1 lines), encoded with stdlib
`json` and with `fastavro` (schemaless + the 5-byte registry header the serializer
adds). "Compressed" is zlib over a batch of 100, per message, approximating what
Kafka's batch compression sees. Run on 2026-12-07.

| Format | Bytes/msg | Compressed (batch) | Encode µs | Decode µs |
|---|---|---|---|---|
| JSON | 424 | 37 | 33.9 | 39.8 |
| Avro | 165 | 40 | 85.6 | 113.1 |

**Reading it.**

- Raw, Avro is 2.6× smaller. The hypothesis holds, *uncompressed*.
- With batch compression the gap disappears: repeated JSON keys compress to almost
  nothing. Our producer compresses (zstd), so on the wire and on disk the
  difference is small.
- In Python, Avro is slower: `json` is C-accelerated, `fastavro` does more work
  per field (logical types, unions).

**Decision.** Keep Avro (D5), but for the right reason. Its value here is the
**contract**: the registry rejects an incompatible schema before a producer can
publish it, and readers resolve old and new versions safely
(`tests/test_schema_evolution.py`). Size alone wouldn't justify it.

Protobuf was not measured: it needs a code-generation step, and D5 already chose Avro.
