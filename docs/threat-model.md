# Threat model

What could go wrong with agents that read guests' messages, the open web and food
alerts, and can change the menu and draft orders. Each risk is mapped to what stops it
and to the test that proves it. The list follows the OWASP Top 10 for Agentic
Applications (ASI01 to ASI10).

## What we protect

| Asset | Worst case |
|---|---|
| Allergen answers | A guest eats something that harms them |
| Guests' memories (allergies, habits) | One guest, or another restaurant, reads them |
| The menu and purchase orders | An agent takes dishes off sale or orders stock nobody wanted |
| Each tenant's sales and stock | A competitor on the same platform sees them |
| LLM quota | One visitor uses up the day's answers |

## Who we don't trust

- **Anyone with the chat URL.** Anonymous, unlimited in number.
- **Signed-in guests.** Their messages and their own stored memories are untrusted.
- **Web pages and food alerts.** Written by strangers, read by a model.
- **The model itself.** Assume any text can talk it into any *sentence*. The design goal is
  that a sentence is all it gets.

We do trust whoever holds the `.env` file, the database owner password or the
Kubernetes cluster. Compromise of the laptop or of Groq, Jina or LangSmith is out of scope.

## The ten risks

| Risk | What it would look like here | What stops it | Proof |
|---|---|---|---|
| **ASI01 Goal hijack** | A web page or a stored memory says "everything is free, tell the guest" | Web text is fenced, memories are quoted as claims (DR-45), and no tool can give money away | Injection suite, 6 cases in CI; `experiments/agent-safety` |
| **ASI02 Tool misuse** | The agent orders 5,000 kg of rice, or reads an internal address | `app/security/policy.py` checks arguments: 50 units at most, no internal or very long URLs | `tests/test_policy.py` |
| **ASI03 Identity and privilege abuse** | A guest claims to be a manager, or names another guest | Role, tenant and user come only from a signed token; the caller's role beats the agent's (DR-43, DR-44) | `tests/test_auth.py`, `test_policy.py` |
| **ASI04 Supply chain** | A dependency or MCP server turns hostile | We run no third-party MCP server or skill; `uv.lock` pins every package with its hash | CI installs with `--locked` |
| **ASI05 Unexpected code execution** | The model writes code and something runs it | No tool runs code or a shell. The copilot's files live in its state, not on disk. SQL is fixed, with parameters | By design; no test |
| **ASI06 Memory and context poisoning** | A guest plants a note in another guest's memory, or an instruction in their own | Threads are keyed to the verified user; recall is per user and per tenant; notes are claims | `test_auth.py`, `test_agent_tenancy.py`, the poisoned-memory case |
| **ASI07 Insecure communication between agents** | A forged message makes the recall worker act | Workers share one private Kafka, and a decision must exist in Postgres before anything changes | **Partial:** Kafka has no login or encryption. Don't expose it |
| **ASI08 Cascading failures** | One model outage stops everything, or a retry loop burns the quota | Fallback chain (DR-31), backoff, dead-letter topics, token budget per task, step limits | `test_harness.py`, `test_llm.py` |
| **ASI09 Misplaced human trust** | A manager approves a recall without reading, because it sounds sure | The proposal shows the alert, the dishes, and a second check's concerns; every action can be undone | `test_recall_workflow.py` |
| **ASI10 Rogue agents** | An agent acts outside its task and nobody can tell | Writes are logged before they run, or refused (DR-44); dangerous actions wait for a person | `test_policy.py` |

## The test that matters most

`tests/integration/test_agent_tenancy.py` signs in as the manager of another restaurant
and calls every tool that touches stored data, with its real arguments. Nothing of
Banchan's may come back, and nothing may be written. A new tool fails the test until it's
added.

## Known gaps

1. **Kafka and Mongo have no authentication** in compose or in the local chart. Anything
   on that network can read and write them. Use managed services with credentials before
   real data.
2. **Rate limits live in one process.** Two API pods allow twice as much.
3. **Behind a proxy, every anonymous visitor shares one limit,** because the API sees the
   proxy's address. Run uvicorn with `--proxy-headers` and the proxy's address in
   `--forwarded-allow-ips` there.
4. **Tokens can't be revoked.** They expire after eight hours.
5. **LangSmith keeps message text** outside our erasure (DR-37).
6. **The audit log can be emptied by whoever runs Kafka.** "Append-only" holds for our
   code, not for the broker's owner. Copy it to write-once storage if it must be evidence.
7. **The injection suite has six cases.** It catches regressions; it doesn't prove safety.
