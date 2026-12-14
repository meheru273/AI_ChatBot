# Lab — Phase 2: Ingestion pipelines

**Time:** about 2.5 hours. **You need:** Docker Desktop, PowerShell at the repo root, and
your `JINA_API_KEY` in `.env`. Close heavy apps: this is the biggest stack so far.

**What phase 2 built:**
- **Debezium** (Kafka Connect) streams every change to the Mongo menu into `menu.cdc.v1`;
- an **embedding worker** keeps a **pgvector** table, `chunks`, in step with its sources,
  idempotently, re-embedding only what changed;
- **Airflow 3** polls the real UK FSA alerts API, ingests supplier PDFs, and runs a
  nightly reconciliation;
- a measured freshness of **about 1.7 s** from a Mongo write to a searchable row.

---

## 0. Setup (10 minutes, the first build takes longer)

```powershell
docker compose --profile core --profile stream --profile cdc --profile batch up -d --build
cd services/stream; uv run python -m stream.admin.topics; cd ../..
```

Then, in a terminal of its own, start the embedding worker:

```powershell
cd services/api
uv run python -m app.indexing
```

Its first line names the embedding model; the next shows a batch of 21 messages: the
connector's initial snapshot (20 dishes and 1 restaurant).

Browser tabs:
- Kafka UI: <http://localhost:8080>. It now has a **Kafka Connect** section.
- Airflow: <http://localhost:8085>. There's no login; local development only.

---

## 1. Tour

```
 Mongo (menu) ── change stream ──▶ Debezium ──▶ menu.cdc.v1 ─────────┐
                                    ▲                                ▼
                     menu.cdc.signals ("snapshot again")      embedding worker ──▶ Jina
                                    │                          (app.indexing)      │
 Airflow ─ nightly_reindex ─────────┘                                ▲             ▼
         ─ supplier_docs (PDFs) ─────▶ docs.ingested.v1 ─────────────┘    Postgres: chunks
         ─ fsa_alerts (FSA API) ─────▶ alerts.fsa.v1  (consumed in phase 7)  (pgvector, RLS)
         ─ index_report  ◀── runs when an asset above is updated
```

| Where | What |
|---|---|
| `platform/connect/menu-cdc.json` | The connector: which collections, flattening, routing, signalling |
| `platform/postgres/migrations/0003_chunks.sql` | The vector table: HNSW index, full-text column, RLS |
| `services/api/app/indexing/` | `ops.py` (parse messages), `apply.py` (decide what to embed), `store.py` (SQL), `__main__.py` (the loop) |
| `services/stream/stream/ingest/` | What the DAGs call: FSA client, PDF and markdown chunking, reindex |
| `platform/airflow/` | `Dockerfile` and four thin DAGs |
| `data/` | Supplier PDFs (synthetic) and `README.md`, which records every source and licence |
| `experiments/ingestion-freshness`, `embedding-batching` | Measured results |
| DR-22 to DR-24 | The why |

---

## 2. Operate

### 2.1 See a change travel

In Kafka UI, open **Topics → menu.cdc.v1 → Messages**, sorted newest first. Then change a
price:

```powershell
docker compose exec mongo mongosh menu --quiet --eval 'db.menuitems.updateOne({name:"Japchae"},{$set:{price:5.95}})'
```

Within a second or two:
1. a new message appears in `menu.cdc.v1`. Open it: the whole document, plus
   `__op: "u"` and `__source_ts_ms`;
2. the worker logs `embedded 1`;
3. the row is updated:

```powershell
docker compose exec postgres psql -U banchan -d banchan -c "SELECT content, indexed_at - source_changed_at AS lag FROM chunks WHERE content LIKE 'Japchae%'"
```

`lag` is the server-side freshness: Mongo commit to indexed row.

### 2.2 Measure it properly

```powershell
cd services/api
uv run python -m scripts.measure_freshness
```

Ten price changes, each timed until searchable. Compare with
`experiments/ingestion-freshness/results.md`.

### 2.3 Airflow

1. **DAGs:** four, with the tags `ingest`, `kafka`, `pgvector` and `report`. Open
   `fsa_alerts` → **Graph**: one task. Open a run → the task → **Logs**: "N alert(s)
   modified since ...".
2. **Backfill history.** Trigger `fsa_alerts` with config `{"since": "2026-01-01"}`
   (the ▶ button → *Trigger DAG w/ config*). In Kafka UI, `alerts.fsa.v1` fills with a
   year of real UK allergy alerts and recalls. Open one: products, allergens, the
   business.
3. **Assets.** Open **Assets** in the menu bar: `pgvector://chunks`,
   `pgvector://chunks/supplier_doc`, `kafka://alerts.fsa.v1`. Trigger
   `supplier_docs`, then watch `index_report` start **by itself**. Its schedule is the
   asset, not a time. Read its log: chunk counts per type.
4. **The worker's view.** After `supplier_docs` runs a second time, the worker logs
   `embedded 0, unchanged 7`. Republishing is free; only changes cost embedding calls.

### 2.4 Query the index

```sql
-- as the owner: docker compose exec postgres psql -U banchan -d banchan
SELECT doc_type, count(*), max(indexed_at) FROM chunks GROUP BY doc_type;

-- Nearest neighbours of one supplier page, by cosine distance (<=>)
SELECT b.id, round((a.embedding <=> b.embedding)::numeric, 3) AS distance
FROM chunks a, chunks b
WHERE a.id = 'supplier:hanok-gochujang.pdf#0' AND b.id <> a.id
ORDER BY a.embedding <=> b.embedding LIMIT 5;
```

Which dishes come out nearest the gochujang spec sheet? That query is pure semantic
search, written in SQL. In phase 3 the chatbot starts using it.

---

## 3. Test by hand

1. **Delete a dish.** Delete one in Mongo:
   `db.menuitems.deleteOne({name:"Sikhye"})`. The worker logs `deleted 1`, and the
   chunk is gone. Restore it with `docker compose --profile core down -v` and `up -d`
   later, or just re-insert it by hand.
2. **A file disappears.** Rename one PDF in `data/supplier_docs/` to `.bak`, trigger
   `supplier_docs`: the worker logs `deleted 1`. That's the orphan reconciliation in
   `delete_orphans`. Rename it back and trigger again.
3. **Run the batching experiment** (uses about 360 embedding calls of free quota):

   ```powershell
   $env:PYTHONPATH = "services/api"
   uv run python experiments/embedding-batching/run.py
   ```

---

## 4. Break it

1. **The stream can't see this.** Rename a category:

   ```powershell
   docker compose exec mongo mongosh menu --quiet --eval 'db.categories.updateOne({name:"Sides"},{$set:{name:"Small Plates"}})'
   ```

   Check `SELECT count(*) FROM chunks WHERE content LIKE '%Small Plates%'`: **0**.
   CDC captures `menuitems`, and no dish document changed. Wait a minute (the
   worker's category cache expires after 60 s; DR-23 explains how a drill exactly
   like this found that bug), then trigger `nightly_reindex`. The worker logs
   `embedded 5`: exactly the five Sides dishes, while 16 are `unchanged`. That's why
   a batch correction layer exists next to the stream. Rename it back and reindex
   again.

2. **Kill the worker, edit three times, restart.** Stop the worker (Ctrl+C), change one
   dish's price three times, restart it. It logs `collapsed 2, embedded 1`: only the
   final state is embedded.

3. **Lose the embedding API.** Set `JINA_API_KEY=wrong` in `.env` and restart the
   worker. It fails on startup or on its first batch. Nothing is committed, so nothing
   is lost. Fix the key and restart: the backlog drains. Look at the consumer group
   `embedding-worker` in Kafka UI while it's down: lag grows, then drains.

4. **Stop Debezium.** `docker compose stop connect`, change a price, wait,
   `docker compose start connect`. The change arrives anyway: Connect stores its
   position in the change stream (a resume token) in `_connect_offsets` and carries on
   from there.

---

## 5. Check yourself

1. CDC, polling, dual writes: one weakness of each.
2. Why does the worker write to Postgres before committing Kafka offsets, and what makes
   a replay harmless?
3. A full menu re-snapshot sends 21 messages. Why does it cost zero embedding calls?
4. Why can't CDC alone keep "Category: Sides" correct in every dish passage?
5. Lambda vs kappa: which is this, and why?
6. Why are DAGs thin, with no embedding inside Airflow?
7. Why is the menu snapshot requested over a Kafka topic rather than by writing a
   signal into Mongo?
8. What does the HNSW index buy, and what does it cost?
9. Why is the `embedding` column fixed at 1024 dimensions, and what would switching
   models require?
10. Airflow polls the FSA every hour. Why not every minute? And why not use Kafka for it?

<details>
<summary>Answers</summary>

1. CDC needs a replica set and an extra service to run. Polling is stale by up to an
   interval and re-reads everything. Dual writes drift apart on partial failure,
   because there's no transaction spanning both stores.
2. Committing offsets first would lose a batch if the process died before the write.
   Writing first means a crash causes redelivery, and stable chunk ids plus upserts
   make re-applying a batch a no-op.
3. The worker compares each chunk's content hash with the stored one and embeds only
   those that differ.
4. CDC emits events for the documents that changed. A category rename changes the
   category document, not the dishes that display its name. The dish passages are a
   join, and the stream only sees one side of it.
5. Lambda in miniature: a speed layer (CDC) plus a batch correction layer (nightly
   reindex). Pure kappa would need the stream to see every dependency, which it doesn't
   (see 4).
6. There should be one write path into the index with one idempotency story. If DAGs
   embedded too, two systems would write the same rows with different retry and dedup
   behaviour. Also, Airflow workers are for orchestration, not heavy compute.
7. The production source is someone else's database, and we only hold read
   credentials. Kafka signalling needs nothing written to the source.
8. Approximate nearest-neighbour search in roughly logarithmic time instead of a full
   scan. Costs: build time, memory, and slightly approximate results. At 68 chunks a
   scan would be fine; at a million it wouldn't.
9. Vectors from different models live in different spaces. Mixing them would make
   distances meaningless, silently. A new model means a new column or table and a full
   re-embed, then a switch-over.
10. The FSA publishes a few alerts a week, so an hour is fresh enough, and polling
    politely is part of using a public API. Kafka can't poll an HTTP API by itself;
    something has to do the asking on a schedule, with retries and run history, and
    that's Airflow's job. Once an alert is in Kafka, everything downstream is
    real-time.

</details>

---

## 6. Interview pack

**Three-sentence version.**
> I built the ingestion layer: Debezium streams MongoDB changes through Kafka to an
> embedding worker that keeps a pgvector index in step, idempotently, re-embedding only
> chunks whose content changed. A price change is searchable in about 1.7 seconds, and
> Airflow 3 handles what can't be streamed: polling the UK FSA alerts API, ingesting
> supplier PDFs, and a nightly reconciliation. A failure drill showed why that last
> part matters: a renamed category changes many dish passages, but CDC only sees the
> category document.

**Likely follow-ups.**
- *"How do you avoid re-embedding everything on a re-snapshot?"* Content hash per
  chunk. Measured: a full menu snapshot, 21 messages, zero embedding calls.
- *"What's your freshness, and where does it go?"* p50 1.7 s end to end. About 0.7 s is
  the embedding call; up to 1 s is the batch window, which is the knob between
  freshness and API efficiency.
- *"Why both Airflow and Kafka?"* Different jobs: scheduled pulls and batch
  reconciliation versus per-event pushes. Asset-aware scheduling makes downstream DAGs
  follow the data instead of the clock.
- *"What breaks CDC?"* Derived data: anything joined from another collection. Also
  schema drift in the source, and losing the resume token (re-snapshot needed).

**Numbers.**
- Freshness p50 1.70 s, p95 1.90 s, against a 10 s target.
- Batched embedding is 14× the throughput of one request per chunk.
- 68 chunks across 4 document types; 13 real FSA alerts (since 1 Nov) in Kafka.
- The full stack peaks at about 3.4 GB RAM.
- Tests: 160 API and 19 stream.
