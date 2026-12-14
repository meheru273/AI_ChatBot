# Banchan Assistant — Hybrid RAG for a Restaurant

A conversational assistant for a Korean restaurant, built as a **LangGraph agent that
routes between semantic retrieval and structured database queries** depending on what
the question actually needs.

The central idea is that vector search is the wrong tool for a lot of restaurant
questions. "What's under £6" is a numeric predicate. "I'm allergic to sesame" has to
be exact — a near miss in embedding space is a safety problem, not a ranking problem.
So the agent has both paths and chooses.

| Question | Route | Why |
|---|---|---|
| "How much is bibimbap?" | MongoDB query | Exact value |
| "What's under £6?" | MongoDB `$lt` | Numeric predicate |
| "I'm allergic to sesame" | MongoDB `$nin` | Must be exact, never approximate |
| "Something warm and spicy" | Hybrid retrieval | Fuzzy intent, no keyword overlap |
| "Japchae vs gimbap?" | Hybrid retrieval | Comparative, needs prose |
| "Do you deliver to UB7?" | Hybrid retrieval over the knowledge base | Not in the database |

Since v3 it is growing into a multi-tenant restaurant-operations platform
(`docs/roadmap.md`). Each phase ends with a hands-on lab in `docs/labs/`.

| Phase | What it added |
|---|---|
| 1. Event backbone | Kafka (KRaft) + Avro contracts, an order simulator, a sales aggregator with exactly-once effect |
| 2. Ingestion | Debezium CDC from Mongo, an idempotent embedding worker into pgvector, Airflow 3 for FSA alerts and supplier PDFs |
| 3. Retrieval v2 | Dense, keyword, hybrid (RRF) and reranked retrievers, measured on 73 labelled questions; a recall gate in CI |
| 4. Tools and MCP | Role-scoped tools, tool discovery, five MCP servers, sales and inventory tools, skills, a Groq fallback chain |
| 5. Harness | Our own agent harness (planning, files, subagents, compaction, offloading, skills), a manager copilot on durable Postgres threads |
| 6. Memory | Typed facts with two time axes, written in the chat and by a Kafka worker; guests can see and erase them |
| 7. Workflows | A recall responder that asks before it acts and can undo, and a daily briefing whose numbers are checked in code |
| 8. Evals and metrics | 27 recorded agent evals that gate CI without an API key, Prometheus and Grafana, sampled traces |
| 9. Security | Signed identity, a policy and audit check on every tool call, an MCP gateway, a [threat model](docs/threat-model.md) |
| 10. Deployment | One image, two Helm charts, one command to a local Kubernetes cluster, [runbooks](docs/runbooks.md) |

---

## Architecture

```
apps/chat-ui (React 19)
   │  POST /chat/stream    Server-Sent Events
   ▼
FastAPI  ──  concierge (LangGraph)  ──▶  Groq: gpt-oss-120b → qwen3.8-27b → gpt-oss-20b
                    │
       ┌────────────┼─────────────────────┬──────────────────┐
       ▼            ▼                     ▼                  ▼
  find_dishes   get_restaurant_info   search_knowledge   web_search / read_webpage
       │                                  │              (Jina search + reader)
       ▼                                  ▼
  MongoDB (menu)              pgvector hybrid + reranker (FAISS on the deploy)

manager copilot (our harness, durable threads in Postgres)
  ├─ subagents: analyst (sales_report, check_stock), researcher (search_knowledge, web)
  └─ discovers on demand: create_purchase_order, find_dishes, ...

workers (Kafka): indexer · sales aggregator · memory · recall responder ──▶ a person approves

MCP gateway (localhost:8100, token required): menu · knowledge · ordering-analytics · inventory · web

every tool call, from any of these: role and argument policy ──▶ audit.v1 ──▶ the tool
```

### Retrieval

The index covers two sources: every menu item rendered as a prose passage
(name, description, category, price, dietary labels, allergens), and a hand-written
knowledge base in `services/api/data/knowledge/` covering the allergen policy, a Korean
food glossary, delivery terms, restaurant details, and an FAQ.

Locally (v3), the index is the pgvector `chunks` table, kept in step with its sources
by the phase 2 embedding worker. Search is hybrid (dense + Postgres full text, fused
with reciprocal rank fusion) and then reranked by a cross-encoder: recall@4 of 1.00 on
the 73-question set, against 0.86 for the v2 FAISS index (`experiments/retrieval`).
The Render deploy has no Postgres and keeps FAISS (`RETRIEVER=faiss`).

### Pluggable embeddings

| `EMBEDDING_PROVIDER` | Model | Dim | Notes |
|---|---|---|---|
| `jina` *(default)* | `jina-embeddings-v3` | 1024 | Free tier, no card, usable rate limit |
| `voyage` | `voyage-3-lite` | 512 | MongoDB's own provider; free tier is 3 req/min without a card |
| `openai` | `text-embedding-3-small` | 1536 | Paid |
| `local` | `all-MiniLM-L6-v2` | 384 | Offline, but installs torch (~2 GB) — not viable on serverless or small instances |

Both hosted providers encode passages and queries **asymmetrically** — Jina via
`task=retrieval.passage` / `retrieval.query`, Voyage via `input_type`. They share a
REST base class, so adding another is a request-body method.

The index records the provider, model and dimension it was built with. Loading it
under a different configuration raises a clear "rebuild the index" error instead of
crashing inside FAISS — or worse, silently returning confident nonsense when the two
models happen to share a dimension.

---

## Running it

Needs Docker and [uv](https://docs.astral.sh/uv/).

### Platform (local databases)

```bash
docker compose --profile core up -d   # Postgres (migrated, RLS on) + Mongo (seeded)
```

Compose profiles keep the laptop footprint down: each phase adds a profile, and you
start only the ones you need. Mongo is a local stand-in for the ordering app's Atlas
cluster, seeded with the same menu, so development never touches live data.

### Backend

```bash
uv sync                               # one .venv for the whole workspace
cp .env.example .env                  # then fill in the keys

cd services/api
uv run python -m scripts.build_index  # embed the corpus
uv run uvicorn app.main:app --reload
```

`python -m scripts.build_index --dry-run` reports the corpus without embedding it,
which is the quickest way to check the database connection and chunking.

For `EMBEDDING_PROVIDER=local`, also `uv pip install sentence-transformers`.

### LangGraph Studio

```bash
cd services/api
uv run langgraph dev                  # opens Studio in the browser
```

Studio shows the agent graph and lets you run it, step through nodes and inspect
state. Traces go to LangSmith when `LANGSMITH_API_KEY` is set.

### Manager copilot and MCP servers

```bash
cd services/api
uv run python -m app.copilot "Why was Hayes quieter than Uxbridge on Friday?"
uv run python -m app.copilot --resume <thread>     # continue a killed run
uv run python -m app.mcp                           # five MCP servers on :8100 (bearer token)
```

Both need the `core` profile. The copilot is also in Studio as the `manager` graph.

### The whole platform on Kubernetes

```bash
uv run --no-project python deploy/up.py    # needs docker, kind, kubectl, helm
```

It builds the images, creates a local `kind` cluster and deploys everything; the API is then
at <http://localhost:8001>. Remove it with `kind delete cluster --name banchan`.

### Signing in

Without a token the chat is anonymous. For the other roles, set `JWT_SECRET` in `.env` and:

```bash
cd services/api
uv run python -m app.security mina --role member     # remembered between visits
uv run python -m app.security sana --role manager    # approvals, sales, stock
```

### Frontend

```bash
cd apps/chat-ui
npm install
npm start
```

The API URL comes from `REACT_APP_API_URL` (`apps/chat-ui/.env.development`,
`apps/chat-ui/.env.production`).

### Tests

```bash
cd services/api && uv run pytest     # 294: unit, plus integration tests on the compose stack
cd services/stream && uv run pytest  # 19: windows, simulator, schemas, aggregator
cd apps/chat-ui && npm test          # 17 tests
```

The integration tests need the `core` profile running. Locally they skip without
it; in CI they run against Postgres and Mongo containers and fail rather than skip.
They include a retrieval-quality gate that scores the real SQL retrievers on a frozen
index (no API key needed), a kill-and-resume test for durable threads, the agent safety
gate, and a test that no agent path crosses tenants.

---

## API

| Method | Path | Purpose |
|---|---|---|
| `GET` | `/` | Liveness |
| `GET` | `/health` | Readiness — reports Mongo, index size, embedding provider, tools |
| `POST` | `/chat` | Buffered reply, one JSON body |
| `POST` | `/chat/stream` | Server-Sent Events |

### SSE event protocol

```
event: token       data: {"content": "..."}       incremental output
event: tool_start  data: {"tool": "search_menu"}  a tool began
event: tool_end    data: {"tool": "search_menu"}  a tool returned
event: done        data: {"content": "..."}       full answer, terminal
event: error       data: {"message": "..."}       failure, terminal
```

`error` matters: the HTTP status is committed the moment the stream opens, so a
failure after that point cannot become a 500. Without an in-stream error event the
client waits forever for a `done` that never comes.

---

## Data

MongoDB Atlas, shared with the [Banchan Korean Restaurant](https://github.com/meheru273)
ordering app — `menuitems`, `categories` and `restaurants`. The assistant connects
with a **read-only** user; it never writes.

Menu items carry structured `allergens` (the 14 UK-regulated values) and `dietary`
flags, which is what makes exact allergen filtering possible.

---

## Layout

A monorepo organised by role, set up as one uv workspace (see `docs/architecture.md`
DR-13).

```
apps/
  chat-ui/            React frontend
services/
  api/                FastAPI + agents
    app/
      api/routes/     chat.py (SSE), health.py
      agent/          the concierge: graph.py, prompts.py, llm.py (fallback chain), state.py
      harness/        our agent harness and its middlewares (phase 5)
      copilot/        the manager copilot on the harness; CLI with durable threads
      tools/          the role-scoped registry, every tool, discovery, skills
      mcp/            five MCP servers built from the registry
      indexing/       the embedding worker (phase 2)
      rag/            embeddings, retrievers/ (dense, keyword, hybrid, rerank), FAISS
      db/             mongo, postgres (pool, RLS-scoped queries), checkpoints
      config.py       all environment variables, declared once
      tracing.py      LangSmith setup
    data/knowledge/   the corpus, as markdown
    evals/retrieval/  labelled questions, metrics, the frozen CI fixture
    skills/           SKILL.md playbooks the copilot loads on demand
    scripts/          build_index.py, measure_freshness.py
    tests/            unit tests; integration/ needs the compose stack
    langgraph.json    LangGraph Studio entry point
  stream/             Kafka contracts, simulator, aggregator, ingestion jobs
platform/
  postgres/           migrate.sh, migrations/, dev seed
  connect/            the Debezium connector config
  airflow/            image and DAGs
  mongo/              seed.js (local copy of the ordering app's menu)
compose.yaml          local platform, grouped into profiles
data/                 supplier spec PDFs (synthetic)
experiments/          one folder per experiment: run.py and results.md
docs/                 roadmap.md, architecture.md (decision records), labs/
```

---

## Deployment

Backend on **Render** (`render.yaml`), frontend on **Vercel**. The FAISS index is
built during the Render build step, not at request time.

Vercel's Python runtime is not suitable for the backend: the 250 MB function limit
and the absence of a warm process mean the index and connection pool would be rebuilt
on every cold start.

---

## Tech

LangGraph · LangChain · Groq (gpt-oss-120b, qwen3.8-27b, gpt-oss-20b) · MCP ·
Kafka (KRaft) · Schema Registry (Avro) · Debezium · Airflow 3 · Postgres + pgvector ·
FAISS · Jina embeddings and reranker · FastAPI · sse-starlette · MongoDB (Motor) ·
React 19 · pytest
