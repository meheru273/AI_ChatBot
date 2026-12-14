# Producer tuning: acks × compression × linger

**Hypothesis.** `acks=all` costs throughput over `acks=1`; batching (`linger.ms`) wins
some back; zstd gives the smallest log at the highest CPU cost.

**Setup.** 20,000 Avro-encoded orders (mean 159 bytes) sent as fast as the client can
enqueue them, to a fresh 1-partition topic per run, on the local one-broker cluster
(Kafka 4.3.1, laptop, Docker Desktop/WSL2). 3 runs per variant. Run on 2026-12-07.

| Variant | msgs/s (mean ± sd) | p50 ms | p99 ms | Log on disk |
|---|---|---|---|---|
| acks=1, none, linger 0 | 79,301 ± 11,106 | 107 | 175 | 3,309 KB |
| acks=all, none, linger 0 | 57,243 ± 6,884 | 218 | 245 | 3,309 KB |
| acks=all, none, linger 20 | 52,277 ± 17,302 | 224 | 242 | 3,309 KB |
| acks=all, lz4, linger 20 | 41,369 ± 1,568 | 381 | 413 | 1,113 KB |
| acks=all, zstd, linger 20 | 25,903 ± 3,517 | 567 | 671 | 736 KB |

**Reading it.**

- `acks=all` cost about 28% throughput here, even though the "replica set" is one
  broker: the leader still waits for its own log write before acking.
- Latency is **latency under a burst**: all 20,000 messages are queued at once, so
  p50 is mostly time spent waiting in the client queue, not network time.
- Compression shrank the log 3× (lz4) and 4.5× (zstd), and cost throughput, because
  compression runs on the client's CPU. On localhost the network is free, so we pay
  the CPU cost and collect none of the bandwidth win.
- `linger.ms=20` made no measurable difference: under a burst, batches fill up
  before the linger timer matters. It helps at low, steady rates.
- The spread is wide (±17k in one row): a laptop running Docker is a noisy
  benchmark machine. Differences smaller than the spread aren't findings.

**Decision.** Keep `acks=all` + idempotence (durability isn't negotiable for orders)
and `zstd` in `make_producer`. Our real rate is a few orders a second, far below any
of these ceilings, while disk and (in the cloud) cross-zone bandwidth are paid for
per byte.
