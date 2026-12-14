# Roadmap: from a RAG chatbot to an agentic restaurant-operations platform

**Status:** agreed; phase 0 next
**Date:** 2026-11-29
**Supersedes:** nothing. [plan.md](plan.md) and [architecture.md](architecture.md) describe v2, the
current system, and stay accurate for it.

---

## 1. The idea in one paragraph

Turn the Banchan assistant into **a multi-tenant operations platform for restaurant groups**. A
streaming data backbone ingests orders, menu changes, reviews, supplier documents and **real UK
Food Standards Agency (FSA) allergy and recall alerts**. On top of it sit three kinds of agents:

- a **customer concierge** that remembers each guest;
- a **manager copilot**, a deep agent that plans, delegates to subagents and writes reports;
- **ambient agents** that wake on events and ask a human before they act.

Banchan is tenant #1. A second synthetic restaurant exists to prove the tenants are isolated.

### Why this domain, and not a new one

- **It reuses real assets.** The Mongo menu with its structured allergen data, the knowledge base,
  the evals mindset and the 12 decision records all carry over.
- **It has a high-stakes thread running through every layer: allergens.** This gives every
  component a reason to be correct, not just present:
  - ingestion: an FSA alert lands;
  - retrieval: exact allergen filters;
  - memory: "this guest is allergic to sesame";
  - workflows: pull a dish from sale, with human approval;
  - evals: a safety test suite.

  Interviewers remember a project with a sharp story.
- **It has a real external stream.** The FSA Food Alerts API is public, keyless and licensed under
  the Open Government Licence. The rest of the volume, such as orders, comes from a simulator.

---

## 2. What the research says is current (Nov 2026)

| Area | Where the field is | What we take from it |
|---|---|---|
| **Deep agents** | The "harness" around the model (planning, a virtual filesystem, subagents, context compaction, offloading large tool output to files) is now treated as the product. LangChain `deepagents` packages this. An Aug-2026 paper finds Claude Code, Deep Research-style agents and DeepAgents converging on the same architecture, and notes DeepAgents has made planning opt-in. | Build our own small harness on LangGraph so you can explain every part, then compare it with `deepagents`. |
| **Harness / context engineering** | Agent = model + harness. Treat the context window as a budget: load tool schemas on demand, compact history instead of truncating it, isolate subagent contexts, keep a separate verifier from the doer. | Each of these becomes a named, tested component. |
| **Memory** | Split between temporal knowledge graphs (Zep/Graphiti, bi-temporal edges), hybrid personalisation (Mem0: user/session/agent scopes) and OS-style paging (Letta). A 2026 paper finds simple retrieval-based memory often beats elaborate hierarchies on benchmarks. | Build a typed memory (semantic / episodic / procedural) with bi-temporal facts on Postgres. Measure it against a plain-retrieval baseline. That measurement is the interesting result. |
| **Tool design** | Few high-signal tools per agent, progressive disclosure (Agent Skills), tool search for the long tail, code execution over MCP to keep intermediate data out of context, structured actionable errors. | A tool-design checklist, MCP servers per domain, role-scoped skills. |
| **Protocols** | MCP for agent→tool, A2A for agent→agent (mainly at organisation boundaries, e.g. a supplier). Gateways for governance are a recurring enterprise theme. | MCP from phase 4. A2A as a stretch goal: a supplier agent. |
| **Durability** | Thoughtworks' Radar (Apr 2026) lists "ignoring durability in agent workflows" as an anti-pattern: start with the framework's native durability and move to Temporal when workflows get critical. Temporal now has a LangGraph plugin. | LangGraph Postgres checkpointer first. Temporal as a stretch goal, with a written decision record. |
| **Streaming RAG** | Change data capture (Debezium) → Kafka → stream processor → idempotent upsert into the vector store. Keep Kafka as the replayable log; don't bypass it. | Exactly this, from Mongo to pgvector. |
| **Orchestration** | Airflow 3: datasets became **assets**, asset-aware and event-driven scheduling (watchers on queues), `@asset` decorator. Docs are at 3.4. | Airflow for batch work and polling external APIs; Kafka for real-time. Knowing which belongs where is the lesson. |
| **Observability / evals** | OpenTelemetry GenAI semantic conventions (`invoke_agent`, `execute_tool` spans) are the converging standard. LangSmith and Langfuse both ingest traces. LLM-as-judge on a sample of traffic. | LangSmith (free Developer plan) for agent traces, datasets, evals and hand-testing. Prometheus/Grafana for infrastructure. Evals as a CI gate. |
| **Security** | OWASP Top 10 for Agentic Applications (Dec 2025): goal hijack, tool misuse, privilege abuse. Static role checks aren't enough; check each tool call's parameters at runtime, and require approval for risky actions. | Role-based access, Postgres row-level security per tenant, runtime parameter checks, human approval, an audit log. |

---

## 3. Target architecture

```
                         ┌──────────────── SOURCES ────────────────┐
  Order simulator ──┐    │ MongoDB menu (system of record)          │
  Review simulator ─┤    │ FSA Food Alerts API (real, public)       │
  Supplier PDFs ────┤    │ Supplier invoices / spec sheets           │
                    │    └──────────────────────────────────────────┘
                    ▼              │ Debezium CDC          │ Airflow 3 (poll / batch)
        ┌─────────────────────────────────────────────────────────────────┐
        │  KAFKA (KRaft) + Schema Registry                                 │
        │  orders.v1  menu.cdc.v1  reviews.v1  alerts.fsa.v1               │
        │  docs.ingested.v1  conversation.turns.v1  agent.actions.v1  *.dlq│
        └─────────────────────────────────────────────────────────────────┘
             │                │                  │                 │
             ▼                ▼                  ▼                 ▼
      Embedding worker   Aggregation worker  Memory consolidator  Ambient-agent trigger
      (idempotent upsert) (sales windows)    (episodic→semantic)  (alert ↔ ingredient match)
             │                │                  │                 │
             ▼                ▼                  ▼                 ▼
        ┌──────────────────────────────────────────────────────────────┐
        │  POSTGRES: pgvector · analytics tables · memory · checkpoints │
        │            · audit log · row-level security per tenant        │
        └──────────────────────────────────────────────────────────────┘
                                   ▲
                                   │ MCP servers: menu · ordering-analytics · inventory · knowledge · web
                                   │ (role-scoped, gateway-enforced)
        ┌──────────────────────────────────────────────────────────────┐
        │  AGENT HARNESS (LangGraph)                                    │
        │  planning · virtual filesystem · subagents · skills ·          │
        │  context compaction · approval interrupts · durable checkpoints│
        │                                                              │
        │  Concierge agent   Manager copilot (deep)   Ambient agents   │
        └──────────────────────────────────────────────────────────────┘
                 │ SSE                          │ approvals
                 ▼                              ▼
           Customer chat UI              Manager console
        ─────────────────────────────────────────────────────────────
        Cross-cutting: LangSmith (agent traces, evals) · Prometheus/Grafana (Kafka lag)
                       · eval suite in CI · auth + tenancy · Docker Compose → Kubernetes
```

---

## 4. Concept coverage: where each idea you studied gets built

| Concept | Built in | Concrete artefact |
|---|---|---|
| Deep agents | Phase 5 | Manager copilot with plan → delegate → synthesise |
| Agent harness | Phase 5 | Our own harness: middleware chain, compaction, offloading |
| Context engineering | Phase 5 | Token budget per call, compaction at a threshold, measured |
| Subagents | Phase 5 | Analyst, researcher and inventory subagents with isolated contexts |
| Skills / progressive disclosure | Phases 4–5 | `skills/*/SKILL.md` loaded on demand, scoped by role |
| Tool design | Phase 4 | Tool checklist, MCP servers, structured errors, pagination, idempotency keys |
| MCP | Phase 4 | Domain MCP servers behind a gateway |
| Short-term memory | Phase 5 | Thread checkpoints in Postgres |
| Long-term semantic memory | Phase 6 | Bi-temporal facts ("allergic to sesame", valid from/to) |
| Episodic memory | Phase 6 | Summaries of past sessions, retrieved by similarity and recency |
| Procedural memory | Phase 6 | Learned procedures/skills from manager feedback |
| Memory write path | Phase 6 | Hot-path writes vs. background consolidation from Kafka |
| Agentic workflow design | Phase 7 | Workflow vs. agent decisions, orchestrator-workers, evaluator-optimizer |
| Human in the loop | Phase 7 | Typed interrupts, approval queue in the manager console |
| Event-driven / ambient agents | Phase 7 | FSA alert → match → draft action → approve → execute |
| Durable execution | Phases 5, 7 | Checkpointer, resume after crash; Temporal stretch |
| Kafka | Phases 1–2 | Topics, keys, partitions, consumer groups, dead-letter queue, schema evolution |
| CDC | Phase 2 | Debezium Mongo connector → menu changes reach the index in seconds |
| Airflow | Phase 2 | FSA poller, document ingestion, nightly reindex/evals, asset-aware scheduling |
| Hybrid retrieval | Phase 3 | BM25 + vector + reciprocal rank fusion, reranker, tenant filter |
| Evals | Phases 3, 8 | Retrieval recall@k/MRR, agent task evals, safety suite, CI gate |
| Observability | Phases 0, 8 | LangSmith traces, LangGraph Studio, Grafana, cost per conversation |
| Enterprise security | Phase 9 | JWT + roles, row-level security, OWASP agentic mapping, audit trail |
| Deployment | Phase 10 | Compose profiles → Kubernetes/Helm → cloud, CI/CD |

---

## 5. Phases

> **Status, 14 December 2026:** phases 0 to 10 are built, each with a lab in `docs/labs/`.
> Phase 11 is for later. Planned but not done: LongMemEval/LoCoMo and an off-the-shelf memory
> library (phase 6); LangSmith datasets and an annotation queue (phase 8); the cloud
> deployment of the v3 stack (phase 10).

Each phase delivers a working vertical slice.

### How each phase runs: I build, then you learn by operating it

1. **Decide.** Before building, I give you a short summary of the real choices in the phase.
   You make the calls; they become decision records in `architecture.md`.
2. **Build.** I build and test the phase and run its experiments.
3. **Lab.** I write `docs/labs/phase-N.md`, a hands-on guide you work through on the running
   system. You learn by using the tools, not by writing code:
   - **Tour:** what was built, the data flow, and which file does what (a map, not a code
     reading).
   - **Operate:**
     - send requests and follow them in **LangSmith** traces;
     - step through the graph in **LangGraph Studio**;
     - watch topics and consumer lag in the **Kafka UI**;
     - trigger DAGs in the **Airflow UI**;
     - query Postgres;
     - read the **Grafana** dashboards.
   - **Test by hand:**
     - build a LangSmith dataset from real traces;
     - run an evaluation;
     - compare two prompt or model versions in the Playground;
     - annotate bad answers.
   - **Break it:** guided failure drills (kill a consumer mid-stream, send a poison message, cut
     the database, feed a prompt injection) and watch the system respond.
   - **Check yourself:** concept questions, with answers at the end.
   - **Interview pack:** the three-sentence summary, the likely follow-up questions, and the
     numbers from the experiments.
4. **Review.** You bring questions from the lab. Anything that didn't make sense gets explained
   or fixed before the next phase starts.

### Phase 0: Foundations (≈1 week)
- **Learn:** monorepo layout, 12-factor config, a "walking skeleton" (an end-to-end system with
  every part thin, built first), decision records.
- **Build:**
  - Restructure into `services/` and `platform/`.
  - Docker Compose with **profiles**, so you only run what a phase needs (section 10).
  - Postgres + pgvector.
  - Tenant model.
  - LangSmith tracing from the first request, and the agent runnable in LangGraph Studio.
  - The LLM layer described in decision D6: free-tier providers with a fallback chain and a
    shared rate limiter.
  - A local Mongo replica set seeded with the Banchan menu, so we never touch the live Atlas
    cluster.
- **Done when:** `docker compose --profile core up`, then the existing chat works, and a trace
  appears.

### Phase 1: Event backbone (≈1–2 weeks)
- **Learn:**
  - logs vs. queues; partitions and key choice; consumer groups and rebalancing;
  - delivery guarantees (at-least-once, exactly-once and what it really costs);
  - the transactional outbox pattern;
  - schema evolution and compatibility modes.
- **Build:**
  - Kafka in KRaft mode, Schema Registry, a Kafka UI.
  - Event contracts (Avro) for orders, reviews and conversation turns.
  - An order simulator with realistic daily and weekly patterns.
  - An aggregation consumer: sales per branch per 15-minute window into Postgres.
- **Done when:** the simulator streams. Kill the consumer and restart it: no lost events and no
  double counts.

### Phase 2: Ingestion pipelines (≈2 weeks)
- **Learn:**
  - CDC vs. polling vs. dual writes;
  - lambda vs. kappa architecture (separate batch and streaming paths vs. streaming only);
  - idempotent sinks; dead-letter queues and poison messages; backpressure;
  - freshness targets (how stale the index may get);
  - Airflow 3 assets and event-driven scheduling; when Airflow is the wrong tool.
- **Build:**
  - **Debezium** Mongo connector → `menu.cdc.v1`.
  - Embedding worker: idempotent upsert and delete into pgvector, with a dead-letter queue.
  - **Airflow**: FSA alerts DAG → `alerts.fsa.v1`.
  - Supplier PDF ingestion DAG: parse, chunk, embed; emits an asset.
  - Nightly full-reindex DAG to catch anything the stream missed.
- **Done when:** a price change in Mongo is answerable by the chatbot within 10 seconds, and
  that time is measured. This fixes v2's known limitation #2.

### Phase 3: Retrieval v2 (≈1 week)
- **Learn:** why FAISS `IndexFlatIP` stops fitting (deletes, tenant filters, incremental updates);
  BM25 + dense + reciprocal rank fusion; reranking; contextual chunking; retrieval metrics.
- **Build:**
  - Migrate to pgvector with hybrid search and row-level-security tenant filters.
  - A labelled retrieval test set (~60 questions).
  - Recall@k and MRR in CI.
- **Done when:** retrieval numbers exist for FAISS-only vs. hybrid vs. hybrid + rerank. This fixes
  v2's known limitation #5.

### Phase 4: Tool design and MCP (≈1–2 weeks)
- **Learn:** the tool-design checklist:
  - consolidate rather than mirror the API;
  - concise vs. detailed response modes;
  - actionable errors; pagination and truncation;
  - idempotency keys on writes;
  - how tool names and descriptions steer routing.

  Also: MCP architecture, tool search / progressive disclosure, Agent Skills, the code-execution
  pattern.
- **Build:**
  - MCP servers: `menu`, `ordering-analytics`, `inventory`, `knowledge`, `web`.
  - A tool registry scoped by role (customer / staff / manager).
  - Rewrite one v2 tool against the checklist and measure the routing accuracy change.
  - The first `skills/` folder.
- **Done when:** the concierge sees only five tools and the copilot discovers the others on
  demand. Routing accuracy is measured before and after.

### Phase 5: The harness, and deep agents (≈2–3 weeks; the core)
- **Learn:**
  - the agent loop; the middleware model; planning as a tool;
  - a virtual filesystem as working memory;
  - subagents and context isolation;
  - compaction strategies; offloading large tool results to files;
  - durable checkpoints and resuming; typed interrupts;
  - why harnesses converge (the 2026 paper).
- **Build:** our own harness, one middleware at a time:
  1. planning;
  2. filesystem;
  3. the subagent `task` tool;
  4. compaction;
  5. offloading;
  6. skills loader.

  Then the manager copilot runs on it ("Why were Friday sales down at Branch 2, and what should
  we order next week?"). Finally, run the same task on `deepagents` and compare.
- **Done when:** the copilot finishes a multi-step task within a token budget, survives a process
  kill mid-run and resumes from the checkpoint, and a comparison table vs. `deepagents` exists.

### Phase 6: Memory system (≈2 weeks)
- **Learn:**
  - memory types: working, episodic, semantic, procedural;
  - write policies: hot path vs. background;
  - bi-temporal facts and contradiction handling ("I'm vegetarian now");
  - decay and forgetting; privacy and the GDPR right to erasure;
  - what Graphiti, Mem0 and Letta each optimise for.
- **Build:**
  - Typed memory store on Postgres.
  - Hot-path extraction of explicit facts.
  - **Memory consolidator as a Kafka consumer** of `conversation.turns.v1`, which turns episodes
    into facts in the background.
  - Retrieval by relevance × recency × importance.
  - Procedural memory from manager corrections.
- **Safety rule:** a remembered allergy is **confirmed with the guest, never silently applied**,
  and it never replaces the exact structured allergen filter.
- **Done when:** a memory eval (multi-session dialogues) shows our memory vs. a plain-retrieval
  baseline. Whichever wins, you can explain why.

### Phase 7: Agentic workflows and ambient agents (≈2 weeks)
- **Learn:**
  - workflow vs. agent (when **not** to use an agent);
  - the standard patterns: prompt chaining, routing, parallelisation, orchestrator-workers,
    evaluator-optimizer;
  - ambient agents; approval UX;
  - compensation and the saga pattern (undoing completed steps when a later one fails);
  - durable execution trade-offs: LangGraph vs. Temporal.
- **Build:**
  - **Recall responder:** `alerts.fsa.v1` → match against supplier ingredients → draft the action
    ("86 the japchae at all branches", i.e. take it off sale) → manager approves in the console →
    the menu is updated → a confirmation event is written to `agent.actions.v1`.
  - Daily ops-briefing workflow (deliberately a *workflow*, not an agent).
  - A verifier agent that checks drafted actions.
- **Done when:** replaying a real past FSA alert produces a correct, approved, audited action from
  end to end.

### Phase 8: Observability and evals (≈1 week, plus ongoing)
- **Learn:** trace-based debugging; LLM-as-judge and its biases; offline vs. online evals;
  regression gates; cost accounting; the OTel GenAI conventions, so the skills transfer beyond
  LangSmith.
- **Build:**
  - LangSmith datasets per behaviour (routing, safety, memory, tasks), custom evaluators, an
    annotation queue for human review, and experiment comparison between versions.
  - Trace sampling, so load tests never exhaust the 5k-trace monthly cap.
  - Grafana dashboards: Kafka consumer lag, freshness, tokens and cost per conversation.
  - An eval suite covering routing, task success, allergen safety and prompt-injection
    red-teaming, gated in CI.
- **Done when:** a PR that worsens allergen safety fails CI.

### Phase 9: Security and governance (≈1 week)
- **Learn:** OWASP Top 10 for Agentic Applications; identity for agents; row-level security;
  runtime parameter checks on tool calls; audit and non-repudiation; rate limiting.
- **Build:**
  - JWT auth with roles; Postgres row-level security per tenant.
  - Per-tool policy checks.
  - Rate limits. This fixes v2's known limitation #3.
  - Audit log on Kafka.
  - A threat-model document mapping each OWASP risk to its mitigation.
- **Done when:** a tenant-A user cannot reach tenant-B data through any agent path, and a test
  proves it.

### Phase 10: Deployment (≈1–2 weeks)
- **Learn:** container images; Kubernetes basics; Helm; secrets management; CI/CD; blue/green
  deploys; running Kafka in the cloud vs. a managed service.
- **Build:**
  - Helm chart on a local `kind` cluster.
  - GitHub Actions: test → eval → build → deploy.
  - Cloud deployment of the parts that fit your budget.
  - Runbooks.
- **Done when:** a fresh clone reaches a running cluster with one command.

### Phase 11: Enterprise console (later)
- **Why later:** until phase 7, a plain page or a CLI is enough to approve actions. Build the real
  console once the workflows it supports exist. Then it gets designed around real needs, not
  guesses.
- **Learn:** the backend-for-frontend pattern; role-aware UI; optimistic updates; live updates
  over SSE or WebSockets; designing an approval UX people can trust.
- **Build:** a simple admin web app and its API:
  - tenant and user management;
  - an **approval inbox** for ambient-agent actions;
  - a pipeline-health page (consumer lag, freshness, dead-letter counts);
  - an **experiment results** page (section 6);
  - an audit-log viewer;
  - a conversation explorer that links each answer to its LangSmith trace.
- **Done when:** a manager can run a day's operations (approvals, briefing, alerts) without
  touching a terminal.

### Stretch goals (pick by interest)
- **A2A** supplier agent that the inventory subagent negotiates with across an organisation
  boundary.
- **Temporal** for the recall workflow, with a decision record comparing it to the LangGraph
  checkpointer.
- **Flink SQL** for windowed aggregations, replacing the Python consumer.
- **ClickHouse** for event analytics once Postgres aggregates strain.
- **Code-execution sandbox** for the analyst subagent.

---

## 6. Experiments track: build two, measure, keep one

Most portfolio projects assert their choices. This one **measures** them. Wherever there is a
real design choice, we build two or more interchangeable modules, run them on the same data with
the same metrics, and write down the result.

### How every experiment runs

1. **Hypothesis** written before running anything, e.g. "structure-aware chunking beats fixed
   512-token chunks on recall@5 for the knowledge base".
2. **One variable changes.** Same dataset, embedding model, top-k and seed. Everything else is
   pinned in a config file.
3. **Quality and cost together:** recall, latency, tokens, index size and throughput side by
   side, because a 2% gain at 5× the cost is usually a loss.
4. **Repeat runs** where results vary (anything involving an LLM): report mean and spread, not a
   single lucky number.
5. **The result is written down** in `experiments/<name>/results.md`, and if it changes the
   system, as a decision record.

Layout: one shared runner, one folder per experiment (`config.yaml`, `results.md`, raw outputs
not committed). Each pipeline stage is defined by an interface (`Chunker`, `Indexer`,
`Retriever`, `MemoryStore`, ...), created at the point its second implementation arrives, not
before.

### Planned experiments

| Phase | Experiment | Variants | Primary metrics |
|---|---|---|---|
| 1 | Producer tuning | acks=1 vs all; batch size; compression none/lz4/zstd | Throughput, p99 latency, bytes on disk |
| 1 | Serialisation | JSON vs Avro vs Protobuf | Message size, encode/decode cost, schema-evolution safety |
| 2 | Ingestion freshness | Debezium CDC vs Airflow polling every 5 min | End-to-end freshness, load on Mongo |
| 2 | Embedding worker | One-at-a-time vs micro-batched | Throughput, API calls, rate-limit hits |
| 3 | **Chunking** | Fixed-size · recursive · structure-aware (markdown headings) · semantic · contextual (an LLM adds a context line) · late chunking | Recall@k, MRR, chunk count, ingest cost |
| 3 | **Indexing** | FAISS flat · FAISS HNSW · pgvector HNSW · pgvector IVFFlat | Recall vs. exact search, query latency, build time, memory, delete support |
| 3 | Retrieval | Dense only · BM25 only · hybrid (reciprocal rank fusion) · hybrid + reranker | Recall@k, MRR, latency |
| 3 | Embedding model | Jina v3 vs. others in the existing provider layer | Recall@k, cost per 1k chunks |
| 4 | Tool design | v2 tools vs. tools rewritten against the checklist | Routing accuracy, tokens per task |
| 4 | Tool exposure | All tools loaded vs. tool search / progressive disclosure | Routing accuracy, prompt tokens |
| 5 | Harness | Ours vs. `deepagents` on the same tasks | Task success, tokens, wall time, lines of code |
| 5 | Context management | Truncation vs. summarising compaction vs. offloading to files | Task success on long tasks, tokens |
| 6 | **Memory** | No memory · plain retrieval over past turns · our typed bi-temporal memory · an off-the-shelf library | LongMemEval / LoCoMo subsets + our own multi-session set |
| 6 | Memory writes | Hot-path only vs. background consolidation | Recall of facts, latency added to the turn |
| 7 | Workflow vs. agent | Daily briefing as a fixed workflow vs. as an agent | Quality (judged), cost, variance between runs |
| 7 | Model routing | Strong model everywhere vs. cheap model for subtasks | Task success, cost |
| Stretch | Stream processor | Python consumer vs. Flink SQL | Throughput, lag under load, operating complexity |
| Stretch | Durability | LangGraph checkpointer vs. Temporal | Recovery behaviour, code complexity |

The chunking results in the literature are contested. A March 2026 benchmark of 36 strategies
favours structure-aware methods. Other evaluations find plain recursive splitting at about 512
tokens hard to beat. That disagreement is exactly why we measure on our own corpus instead of
picking a winner from a blog.

---

## 7. Datasets

Two uses: **standard benchmarks**, so results are comparable with published numbers, and **real
public data**, so the pipelines see realistic volume, shape and messiness.

### For streaming and end-to-end pipelines

| Dataset | What it is | How we use it |
|---|---|---|
| **Wikimedia EventStreams** (`recentchange`) | A live, public stream of every Wikipedia edit; constant volume; resumable from a timestamp | Phase 1 warm-up: real, never-ending, bursty traffic into Kafka before our own data exists. Tests producers, lag, rebalancing and resuming. |
| **FSA Food Alerts API** | Real UK allergy alerts and product recalls since 2018; keyless; Open Government Licence | Phases 2 and 7: the real alert stream behind the recall responder; history for replay tests |
| **Open Food Facts** | Millions of food products with ingredients and allergens. Nightly full JSONL dump, Parquet on Hugging Face, **daily delta files for the last 14 days**. Open Database License. | Supplier product catalogue (ingredients ↔ recall matching). The daily deltas are a real incremental feed for Airflow. Deltas don't record deletions, a real-world pipeline problem to handle. |
| **Olist Brazilian e-commerce** (Kaggle) | ~100k real orders with timestamps, items, payments and reviews | Order and review **replay** at compressed time: real arrival patterns and burstiness, remapped onto the restaurant domain |
| **Instacart Market Basket** (Kaggle) | ~3M grocery orders, with day-of-week and hour but no absolute dates | Load testing at volume; basket patterns for the order simulator |
| **Yelp Open Dataset** | Restaurant businesses and reviews. Research / non-commercial licence. | Review stream and review analytics. Fine for a portfolio; not for commercial use. |

**The replayer:** one small tool that replays any timestamped dataset into a Kafka topic at a
chosen speed-up (1×, 60×, as fast as possible). Speed-up is how we load-test. Replaying the same
file twice must produce identical downstream state, which makes it the test of idempotency.

**Remapping, honestly stated:** Olist and Instacart are not restaurant data. We use them for
their *shape* (timestamps, volumes, bursts) and map items onto Banchan menu items. The README
will say so.

### For evaluation

| Dataset | Measures | Phase |
|---|---|---|
| Our own labelled questions (~60, then growing) | Retrieval on *our* corpus, which is what matters most | 3 |
| BEIR subsets (e.g. SciFact, FiQA) | Retrieval against published baselines, to sanity-check our pipeline | 3 |
| **LongMemEval** (500 questions: extraction, multi-session reasoning, knowledge updates, temporal reasoning, abstention) | Long-term memory | 6 |
| **LoCoMo** (10 long multi-session conversations, ~1.5k QA pairs) | Conversational memory | 6 |
| **τ²-bench** (retail domain), or the human-corrected *tau2-bench-verified* fork | Tool-using customer-service agents, the closest public analogue to the concierge | 5, 8 |

Two caveats:

- Vendors' self-reported memory scores (Mem0, Zep) use different models and setups, so they are
  not comparable with each other or with ours. We compare only variants we run ourselves.
- τ²-bench scores from versions before 1.0.1 are not comparable with later ones.

All dataset licences are checked at download time, and `data/README.md` records each source,
version, licence and date.

---

## 8. Decisions

| # | Decision | Recommendation | Why |
|---|---|---|---|
| D1 | Domain | **Decided:** evolve Banchan into a multi-tenant restaurant-ops platform | Reuses assets, has a real data stream, and safety gives it a sharp story |
| D2 | Harness | Build our own on LangGraph, then compare with `deepagents` | You can explain every line in an interview. The comparison is itself a finding. |
| D3 | Vector store | pgvector (replaces FAISS) | Deletes, tenant filters, row-level security, one database to operate |
| D4 | Stream processing | Python consumers first; Flink later as a stretch | Learn consumer groups, offsets and idempotency directly before a framework hides them |
| D5 | Event schemas | Avro + Schema Registry | Most common in enterprise job descriptions; teaches compatibility modes |
| D6 | LLM | **Decided: free tiers only.** Groq first, falling back to other free providers with OpenAI-compatible APIs (Cerebras, Gemini, OpenRouter `:free`) through one model layer with a shared rate limiter. Small fast models for extraction and memory consolidation; the strongest free model for planning. Cache LLM responses during repeated eval runs. | Every free tier is capped: Groq's `gpt-oss-120b` allows about 8k tokens/min and 200k/day. One provider would throttle deep agents, so the system must be token-frugal and able to fall back. Treat the limit as a design constraint, and a talking point. Gemini's free tier may train on prompts; acceptable here because all data is public or synthetic. |
| D7 | Durability | LangGraph Postgres checkpointer; Temporal as a stretch | Follows the Thoughtworks guidance: native first, then a platform |
| D8 | Local vs. cloud | Everything runs locally in Docker; cloud only in phase 10 | Kafka and Airflow are expensive to host; free tiers change often |
| D9 | Observability | **Decided: LangSmith** (free Developer plan: 1 seat, 5k traces/month, hard-capped until a card is added) for agent traces, datasets, evals, Playground and annotation. LangGraph Studio for stepping through graphs by hand. Prometheus/Grafana for infrastructure. | LangSmith is hosted, so it costs no RAM, unlike self-hosted Langfuse, which needs ClickHouse, Redis and MinIO. Traces are sampled under load. |
| D10 | Who writes code | **Decided:** I build each phase; you learn through the phase lab (operate, test by hand, break it, interview pack) | Keeps the focus on system understanding and tooling fluency, which is what interviews probe |

---

## 9. Risks

- **Laptop resources.** 16 GB is workable but not roomy. See section 10.
- **Scope.** This is about 15–20 weeks of evenings. Every phase ends in a shippable, demonstrable
  state, so stopping early still leaves a strong project.
- **Rate limits.** Deep agents multiply LLM calls. Budget tokens per task and measure them, which
  also makes a good talking point.
- **FSA API.** Its reference documentation dates from 2018 and is marked beta. Verify live
  behaviour in phase 2 before building on it.

---

## 10. Machine budget

Checked on 2026-11-30: Intel i7-1065G7 (4 cores, 8 threads), **15.7 GB RAM** (only about 2 GB
free with your current apps open), C: 54 GB free, **D: 168 GB free**, WSL2 present, **Docker not
installed**, Node 24, `uv` installed. The Anaconda `python` on PATH points to a missing install;
we'll use `uv`-managed Python instead.

**One-time setup before phase 0 (needs you, with admin rights):**
1. Install Docker Desktop with the WSL2 backend.
2. In Docker Desktop settings, move the disk image location to **D:**. Images, Kafka logs and
   datasets will take tens of GB, and C: has only 54 GB free.
3. Create `%UserProfile%\.wslconfig` to cap WSL2 at about 9 GB of memory and 4 GB of swap, so
   Windows stays usable.
4. Close heavy apps (browser tabs, IDE extensions) when a big profile is running.

**Compose profiles, with memory (measured where marked):**

| Profile | Services | ≈ RAM |
|---|---|---|
| `core` | Postgres + pgvector, Mongo (single-node replica set); the API runs outside Docker via uv | **0.16 GB measured idle** (estimate was 1.5 GB) |
| `stream` | + Kafka (KRaft, 1 broker, heap capped), Schema Registry, Kafka UI | +1.5 GB |
| `cdc` | + Kafka Connect with Debezium | +1 GB |
| `batch` | + Airflow 3 (single container, LocalExecutor, shares the Postgres) | +1.5–2 GB |
| `metrics` | + Prometheus, Grafana | +0.5 GB |

Phase 2 is the peak at about 6–7 GB. That fits in a 9 GB WSL cap, but not alongside a full
browser session. Airflow and Kafka Connect are the services to pause when not needed.
Everything LLM-related is hosted (Groq, Jina, LangSmith), so it costs no local memory.

Tests run in seconds without Docker, because they use fakes, as in v2.

---

## Sources

- [LangChain Deep Agents overview](https://docs.langchain.com/oss/python/deepagents/overview)
- [Architectural convergence in three LLM agent harnesses (arXiv, Aug 2026)](https://arxiv.org/pdf/2608.23953)
- [Architectural design decisions in AI agent harnesses (arXiv)](https://arxiv.org/pdf/2604.18071)
- [Agent harness best practices: TrueFoundry](https://www.truefoundry.com/blog/agent-harness-best-practices)
- [Harness engineering for agentic coding tools (arXiv)](https://arxiv.org/pdf/2602.14690)
- [Agent memory frameworks compared, 2026: Atlan](https://atlan.com/know/best-ai-agent-memory-frameworks-2026/)
- [Agentic context management (arXiv, Jul 2026)](https://arxiv.org/pdf/2607.21503)
- [Temporal semantic memory for personalised agents (arXiv)](https://arxiv.org/pdf/2601.07468)
- [Agent Skills: architecture and security (arXiv)](https://arxiv.org/html/2602.12430v4)
- [Progressive skill discovery as access control (arXiv)](https://arxiv.org/pdf/2609.28693)
- [Designing agent action spaces](https://www.agent-engineering.ch/articles/designing-agent-action-spaces/)
- [MCP and A2A at SAP](https://architecture.learning.sap.com/docs/ref-arch/76ec36)
- [MCP vs A2A governance: Airia](https://airia.com/blog/ai-agent-interoperability-what-mcp-and-a2a-mean-for-enterprise-governance/)
- [Real-time RAG with CDC: Streamkap](https://streamkap.com/resources-and-guides/real-time-rag-pipelines)
- [RAG for streaming data](https://apxml.com/courses/large-scale-distributed-rag/chapter-6-advanced-rag-architectures-techniques/rag-dynamic-streaming-data)
- [vec-stream: CDC-to-embedding reference project](https://github.com/pinpols/vec-stream)
- [Airflow 3.4 asset-aware scheduling](https://airflow.apache.org/docs/apache-airflow/3.4.0/authoring-and-scheduling/asset-scheduling.html)
- [Airflow 3 on MWAA: AWS](https://aws.amazon.com/blogs/big-data/introducing-apache-airflow-3-on-amazon-mwaa-new-features-and-capabilities)
- [Temporal LangGraph plugin](https://temporal.io/blog/temporal-langgraph-plugin-durable-execution)
- [Thoughtworks Radar: ignoring durability in agent workflows](https://www.thoughtworks.com/radar/techniques/ignoring-durability-in-agent-workflows)
- [What is AI agent observability: ClickHouse](https://clickhouse.com/resources/engineering/what-is-ai-agent-observability)
- [OTel GenAI semantic conventions in practice](https://dev.to/gabrielanhaia/opentelemetry-genai-semantic-conventions-your-llm-traces-should-look-like-this-in-2026-3ff6)
- [LangGraph v1 release notes](https://docs.langchain.com/oss/python/releases/langgraph-v1/index.html)
- [Okta: securing AI agents](https://www.okta.com/blog/ai/future-ai-security-agents/)
- [Multi-tenant agent architectures](https://dev.to/omnithium/multi-tenant-ai-agent-architectures-isolation-routing-and-data-safety-272k)
- [FSA Food Alerts API reference](https://data.food.gov.uk/food-alerts/ui/reference)
- [Chunking strategies benchmark, 36 methods (arXiv, Mar 2026)](https://arxiv.org/html/2603.06976)
- [Chunking techniques: what the benchmarks show (Splunk)](https://www.splunk.com/en_us/blog/artificial-intelligence/chunking-techniques.html)
- [Chunking methods vs. computational cost (KES 2026)](https://www.alphaxiv.org/abs/2606.00881)
- [Memory for autonomous LLM agents: survey (arXiv)](https://arxiv.org/pdf/2603.07670)
- [AI memory benchmarks in 2026 (Mem0, vendor)](https://mem0.ai/blog/ai-memory-benchmarks-in-2026)
- [τ²-bench](https://github.com/sierra-research/tau2-bench) and [tau2-bench-verified](https://github.com/amazon-agi/tau2-bench-verified)
- [Wikimedia EventStreams](https://www.mediawiki.org/wiki/EventStreams)
- [Open Food Facts data and delta exports](https://world-ta.openfoodfacts.org/data)
- [Open Food Facts on Hugging Face](https://huggingface.co/datasets/openfoodfacts/product-database/blob/main/README.md)
- [LangSmith pricing](https://www.langchain.com/pricing-langsmith)
- [LangSmith trace limits](https://support.langchain.com/articles/1066772484-how-do-i-set-trace-limits-in-my-langsmith-workspace)
- [Free LLM APIs compared, 2026 (OpenRouter)](https://openrouter.ai/blog/tutorials/free-llm-apis-compared/)
