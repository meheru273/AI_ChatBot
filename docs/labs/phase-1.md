# Lab — Phase 1: Event backbone

**Time:** about 2.5 hours. **You need:** Docker Desktop running, and PowerShell at the
repo root.

**What phase 1 built:**
- Kafka (one broker, KRaft mode), a Schema Registry and a Kafka UI, in a new `stream`
  compose profile;
- event contracts in Avro for orders, reviews and conversation turns;
- an order simulator with lunch and dinner peaks and busy weekends;
- a sales aggregator that turns orders into 15-minute sales windows in Postgres and
  never counts an order twice, even when it crashes;
- a reconciliation tool that proves it, and two measured experiments.

---

## 0. Setup (5 minutes)

```powershell
docker compose --profile core --profile stream up -d
docker compose --profile core --profile stream ps -a
uv sync
cd services/stream
uv run python -m stream.admin.topics      # creates topics, registers schemas
```

You should see six `created topic` lines and three `schema id` lines. Run it again:
nothing is created the second time. Setup scripts must be safe to repeat.

Open **<http://localhost:8080>** (Kafka UI) in your browser.

---

## 1. Tour: what exists now

```
 stream.simulator ──produce──▶ ┌──────────── Kafka ────────────┐
 (Avro, key=tenant:branch)     │ orders.v1        6 partitions │──▶ stream.aggregator
                               │ reviews.v1       3 partitions │    (group: sales-aggregator)
                               │ conversation.turns.v1  (ph.6) │         │
        Schema Registry ◀─────▶│ *.dlq            dead letters │         ▼
        (BACKWARD compat)      └───────────────────────────────┘    Postgres (RLS)
                                                                    processed_orders
                                                                    sales_windows
                                                                    item_sales_windows
```

| Where | What it does |
|---|---|
| `compose.yaml`, profile `stream` | Kafka, Schema Registry, Kafka UI, with heap caps |
| `services/stream/stream/contracts/` | One `.avsc` per event, plus topic names and partition counts |
| `stream/admin/topics.py` | Creates topics, registers schemas, pins compatibility |
| `stream/simulator/` | `demand.py` (how busy), `orders.py` (what is ordered), `menus.py` (who sells what) |
| `stream/aggregator/` | `windows.py` (which 15 minutes), `store.py` (the SQL), `__main__.py` (the loop) |
| `stream/admin/verify.py` | Reconciles Kafka with Postgres |
| `platform/postgres/migrations/0002_sales.sql` | The three sales tables, with RLS |
| `experiments/kafka-*` | Producer tuning and serialisation, with `results.md` |
| `docs/architecture.md` DR-18 to DR-21 | Why each choice was made |

---

## 2. Operate

### 2.1 Stream a week of orders

Two terminals, both in `services/stream`.

**Terminal A**, the aggregator:

```powershell
uv run python -m stream.aggregator
```

It logs `assigned [0, 1, 2, 3, 4, 5]`: as the only member of its consumer group, it owns
all six partitions.

**Terminal B**, the simulator, at 3600× (one simulated hour per second):

```powershell
uv run python -m stream.simulator --speed 3600 --days 7 --start 2026-11-30T00:00:00
```

Watch terminal B print an hour at a time, and terminal A print batches. Nights are
silent: the restaurant is closed from 22:00 to 11:00.

### 2.2 The Kafka UI

At <http://localhost:8080>:

1. **Topics → orders.v1 → Messages.** Each message has a **key** like
   `banchan:3f2b...`. Click one: the UI decodes the Avro value using the registry.
2. **Topics → orders.v1 → Overview.** Six partitions, each with its own message count.
   The counts are uneven. *Why?* Keys hash to partitions, and there are only four
   branches, so at most four partitions get data. Write down which two are empty;
   question 2 in section 5 asks why.
3. **Consumers → sales-aggregator.** One member, six partitions, and the **lag** per
   partition: how far the consumer is behind the end of the log. During the run, lag
   rises and falls. At the end it must be 0.
4. **Schema Registry → orders.v1-value.** Version 1, compatibility `BACKWARD`.

### 2.3 Reconcile

When lag is 0:

```powershell
uv run python -m stream.admin.verify
```

```
tenant      messages  distinct  processed  windowed
banchan         2746      2746       2746      2746
seoulbird        966       966        966       966
OK: every order counted exactly once
```

Your numbers will match these: the simulator is seeded, so the same start date
produces the same orders.

### 2.4 Query the windows

```powershell
docker compose exec postgres psql -U banchan -d banchan
```

```sql
-- Orders by weekday: is the weekend really busier?
SELECT to_char(window_start AT TIME ZONE 'Europe/London', 'Dy') AS day,
       sum(order_count) AS orders
FROM sales_windows
GROUP BY 1, extract(isodow FROM window_start)
ORDER BY extract(isodow FROM window_start);

-- The lunch and dinner peaks, across the week
SELECT extract(hour FROM window_start AT TIME ZONE 'Europe/London') AS hour,
       sum(order_count) AS orders
FROM sales_windows GROUP BY 1 ORDER BY 1;

-- Best sellers at the flagship
SELECT item_name, sum(quantity) AS sold, sum(revenue_pence) / 100.0 AS gbp
FROM item_sales_windows i JOIN branches b ON b.id = i.branch_id
WHERE b.name = 'West Drayton'
GROUP BY item_name ORDER BY sold DESC LIMIT 5;
```

You're connected as the owner, so you see both tenants. Repeat one query as `app_user`
(`-U app_user`) without setting a tenant: zero rows, as in phase 0. The new tables are
protected too, and `test_every_tenant_table_has_forced_rls_and_a_policy` guarantees
that every future table is.

---

## 3. Test by hand

### 3.1 Schema evolution against the real registry

Ask the registry whether a change is allowed, before anyone ships it. In PowerShell:

```powershell
$schema = Get-Content stream/contracts/review_posted.avsc -Raw | ConvertFrom-Json
# A new field WITH a default:
$schema.fields += [pscustomobject]@{ name = "language"; type = "string"; default = "en" }
$body = @{ schema = ($schema | ConvertTo-Json -Depth 10 -Compress) } | ConvertTo-Json
Invoke-RestMethod -Method Post -ContentType "application/vnd.schemaregistry.v1+json" `
  -Uri http://localhost:8081/compatibility/subjects/reviews.v1-value/versions/latest `
  -Body $body
```

`is_compatible : True`. Now repeat with the `default = "en"` part removed:
`is_compatible : False`. A consumer on the new schema couldn't read old messages,
which have no `language`. The registry refuses before any damage is done. The same
rule is tested offline in `tests/test_schema_evolution.py`.

### 3.2 Run the experiments yourself

```powershell
cd ../..    # repo root
uv run python experiments/kafka-serialisation/run.py
uv run python experiments/kafka-producer-tuning/run.py     # ~3 minutes
```

Compare your numbers with `results.md` in each folder. They won't match exactly.
That's the point of the "± sd" column: on a laptop, differences smaller than the
spread aren't real.

---

## 4. Break it

1. **Kill the consumer hard, mid-stream.** Start a fresh week (`--start 2026-12-07`),
   and while it streams, kill terminal A's process from Task Manager (end the
   `python.exe` running `stream.aggregator`). Restart it. Watch the lag drain, then run
   `verify`: still exact.

2. **Replay everything.** Stop the aggregator with Ctrl+C (a clean stop leaves the
   group at once). Then rewind its offsets to the beginning:

   ```powershell
   docker compose exec kafka /opt/kafka/bin/kafka-consumer-groups.sh `
     --bootstrap-server localhost:9092 --group sales-aggregator `
     --reset-offsets --to-earliest --topic orders.v1 --execute
   ```

   Start the aggregator. Every batch says `0 new orders, 500 duplicates`. Run `verify`:
   unchanged. **This is the core result of the phase.** Kafka redelivers, and the sink
   absorbs it.

   *Variation:* do the reset straight after a hard kill instead. It's refused with
   "group is not inactive" for about 45 seconds. The dead consumer stays a member until
   `session.timeout.ms` expires (DR-19).

3. **Send a poison message.**

   ```powershell
   "this is not avro" | docker compose exec -T kafka /opt/kafka/bin/kafka-console-producer.sh `
     --bootstrap-server localhost:9092 --topic orders.v1
   ```

   The aggregator logs `to DLQ: ... Invalid magic byte` and carries on. In the Kafka UI,
   open `orders.v1.dlq`: there's your message. Without the dead-letter queue, the
   consumer would crash on that offset, restart, read it again, and crash forever.

4. **Take the database away.** With the aggregator running and the simulator
   streaming, run `docker compose stop postgres`. The aggregator crashes on its next
   write. Its offsets for that batch were never committed. Run
   `docker compose start postgres`, restart the aggregator, then `verify`. Nothing was
   lost. This is "crash-only" design: no clever retry code, because the restart path
   is the recovery path.

5. **Scale out.** Open a third terminal and start a **second** aggregator. Both log
   new assignments: the six partitions split between them. Stop one with Ctrl+C: the
   survivor takes its partitions back. That's a **rebalance**. With
   `cooperative-sticky`, only the partitions that must move are paused.

---

## 5. Check yourself

1. What's the difference between a log (Kafka) and a queue (for example RabbitMQ)?
   What does that difference make possible in drill 2?
2. Why did some partitions of `orders.v1` stay empty, and what would change if we keyed
   by `order_id`?
3. Six partitions, and you start eight aggregators. What happens?
4. "At-least-once with an exactly-once effect": what does each half mean here?
5. Why commit the database first and the Kafka offset second? What goes wrong the
   other way round?
6. Why not just use Kafka's exactly-once transactions?
7. Why are windows computed from `placed_at` and not from the time the message
   arrived?
8. Under BACKWARD compatibility, which upgrades first, producers or consumers? Why?
9. The serialisation experiment found Avro barely smaller than JSON on disk. So why
   use Avro?
10. Why is money stored as integer pence?

<details>
<summary>Answers</summary>

1. A queue deletes a message once it's consumed. A log keeps every message for its
   retention period, and each consumer group just tracks an offset into it. So you can
   rewind (drill 2), add a new consumer that reads the full history, or have several
   groups read the same data independently.
2. Partition = hash(key) mod 6, and there are only four keys (four branches), so at most
   four partitions get data. Keying by `order_id` would spread orders evenly over all
   six, but one branch's orders would no longer be in order relative to each other.
3. Six get one partition each. Two sit idle as hot standbys. Partitions are the unit of
   parallelism.
4. At-least-once: Kafka may deliver a message more than once (after a crash, a
   rebalance or a replay) but never zero times, because offsets are committed only
   after processing. Exactly-once effect: deduplication on `order_id` in the same
   transaction as the update means each order changes the totals once.
5. Offset first, then a crash before the database write: the offset says "done", the
   order was never counted, and it's lost forever. Database first, then a crash before
   the offset: the batch is redelivered, and deduplication makes it harmless.
6. Kafka transactions make a read-process-write cycle atomic **within Kafka**. Our
   write goes to Postgres, which isn't part of the Kafka transaction, so they wouldn't
   cover the step that matters.
7. Arrival time depends on lag, crashes and replays. Event time doesn't, so a replay
   produces the same windows as the original run. Here it's what makes "replay
   everything" safe.
8. Consumers. BACKWARD means the new schema can read old data, so you upgrade readers
   first, and then producers start writing the new shape.
9. The contract: an incompatible change is rejected by the registry before it's
   published, and readers resolve old and new versions safely. With JSON, the first
   sign of a breaking change is a consumer crashing in production.
10. Binary floats can't represent amounts like £0.10 exactly, and the errors pile up in
    sums. Integers can't drift.

</details>

---

## 6. Interview pack

**Three-sentence version.**
> I built the event backbone for a multi-tenant restaurant platform: Kafka in KRaft
> mode with Avro contracts in a Schema Registry, a simulator producing realistic
> order traffic, and a consumer that aggregates sales into 15-minute windows in
> Postgres. The consumer gets an exactly-once effect from at-least-once delivery, by
> deduplicating on order id in the same transaction as the update and committing
> offsets only afterwards. I proved it by hard-killing the consumer mid-stream and
> then replaying the entire topic from offset zero: 3,712 redeliveries, zero changes,
> reconciled automatically.

**Likely follow-ups.**
- *"Why not Kafka transactions / EOS?"* They're atomic only inside Kafka. With an
  external sink, idempotency at the sink is the standard answer.
- *"What's the cost of your deduplication table?"* One row per order. It can be trimmed
  once windows are older than the longest possible redelivery. Retention on the topic
  bounds that.
- *"How did you choose the partition count and key?"* The key decides ordering (per
  branch). The partition count is the ceiling on consumer parallelism and can't be
  reduced later, so I picked headroom (6) over today's need (1).
- *"What happens on a poison message?"* It goes to a dead-letter topic. Otherwise it
  blocks its partition forever, because the consumer would keep crashing on the same
  offset.
- *"What did the experiments show?"* `acks=all` cost about 28% throughput locally;
  zstd shrank the log 4.5× at a CPU cost. Avro is 2.6× smaller raw, but batch
  compression erases most of that, so Avro's value is the contract.

**Numbers.**
- 3,712 orders in a simulated week: 0 lost, 0 double-counted through a hard kill and a
  full replay.
- Friday and Saturday orders are about 1.8× Monday's, as designed in `demand.py`.
- The stream profile idles at about 1.1 GB of RAM.
- 15 stream tests: 11 unit and 4 integration, all run in CI.
