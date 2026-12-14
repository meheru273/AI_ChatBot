# Embedding worker: one request per chunk vs micro-batches

**Hypothesis.** Batching embedding requests raises throughput roughly in proportion
to the batch size, because per-request overhead (TLS, network round trip, queueing
at the provider) dominates for short passages.

**Setup.** The 40 knowledge-base chunks (about 500 characters each), embedded with
`jina-embeddings-v3` from the laptop at batch sizes 1, 8 and 64, 3 runs each, with a
2-second pause between runs. Run on 2026-12-07.

| Batch size | Requests | Seconds (mean ± sd) | Chunks/s |
|---|---|---|---|
| 1 | 40 | 26.26 ± 0.25 | 1.5 |
| 8 | 5 | 4.32 ± 0.19 | 9.3 |
| 64 | 1 | 1.83 ± 0.02 | 21.8 |

**Reading it.**

- One request of 40 is **14× faster** than 40 requests of 1. Each request costs
  about 0.65 s whatever its size, at this scale.
- The free tier limits *requests* per minute as well as tokens, so batching also
  cuts the risk of rate limiting by 40×.
- The cost of batching is latency for the *first* item: it waits for the batch to
  fill. The worker bounds that wait with the consumer's `timeout=1.0`.

**Decision.** The worker embeds each Kafka batch in chunks of 64 (`EMBED_BATCH`), and
collapses repeated edits of the same chunk within a batch before embedding.
