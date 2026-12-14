# Lab — Phase 4: Tool design and MCP

**Time:** about 2 hours. **You need:** the `core` profile, `.env` with your Groq and
Jina keys, PowerShell at the repo root. Optional: Claude Desktop or Node (for the MCP
Inspector).

**What phase 4 built:**
- the three v2 menu tools rewritten against the tool-design checklist as one,
  `find_dishes`, and the routing accuracy measured before and after;
- a **role-scoped tool registry**: the concierge holds exactly five tools; the
  manager starts with three and **discovers** the rest with `find_tools`;
- the platform's first **sales** and **inventory** tools, including its first tool
  that writes (`create_purchase_order`, idempotent);
- **five MCP servers** built from the same tool definitions;
- the first **skills** (`services/api/skills/`), loaded on demand;
- a **fallback chain** across Groq's free models (D6).

---

## 0. Setup (5 minutes)

```powershell
docker compose --profile core up -d     # applies migration 0004 and the inventory seed
docker compose exec postgres psql -U banchan -d banchan -c "SELECT b.name, s.ingredient_id, s.on_hand, s.par_level FROM stock_levels s JOIN branches b ON b.id = s.branch_id WHERE s.on_hand < s.par_level"
```

Three rows: Uxbridge is short of gochujang and rice cakes, Hayes of sesame oil. The
sales tables need the phase 1 week of orders. If `SELECT count(*) FROM sales_windows`
is 0, run the simulator from lab 1 first.

---

## 1. Tour

| Path | What it is |
|---|---|
| `services/api/app/tools/__init__.py` | The registry: each tool once, with its domain and the roles that get it bound or discoverable |
| `.../tools/menu.py` | `find_dishes`: the checklist rewrite. Read its module docstring first. |
| `.../tools/analytics.py` | `sales_report`: one tool with a `group_by`, not five reports |
| `.../tools/inventory.py` | `check_stock`, and `create_purchase_order` with its idempotency key |
| `.../tools/discovery.py` | `find_tools`: keyword match, returns a LangGraph `Command` that loads tools |
| `.../tools/skills.py`, `services/api/skills/` | Skill files and `read_skill` |
| `.../app/mcp/` | `adapter.py` (BaseTool to MCP), `servers.py` (five servers), `__main__.py` |
| `.../app/agent/llm.py` | `ModelChain`: the fallback chain |
| `platform/postgres/migrations/0004_inventory.sql` | Ingredients, stock, purchase orders with RLS |
| `experiments/tool-design/`, `experiments/tool-exposure/` | The two phase-4 experiments |
| `docs/architecture.md` | DR-28 (checklist), DR-29 (roles, discovery), DR-30 (MCP), DR-31 (fallbacks) |

Open `menu.py` and find each checklist item in the code: consolidation, the
`detail` mode, the page with its "call again with offset=" line, the unknown-allergen
error. Then answer: why does `find_dishes` with no arguments list categories instead
of every dish?

---

## 2. Operate

### 2.1 The tools by hand

```powershell
cd services/api
uv run python -c "from datetime import date; from app.tools.analytics import report; print(report(date(2026,11,30), date(2026,12,6), 'weekday', 'Uxbridge'))"
uv run python -c "from app.tools.inventory import check_stock; print(check_stock(below_par_only=True))"
```

(The console may show `£` and `•` garbled; it's only the terminal encoding.) Try a
branch that doesn't exist, and a range with no data. Read the errors as the model
would: does each tell it what to do next?

### 2.2 Idempotency

```powershell
uv run python -c "from app.tools.inventory import create_purchase_order as po; print(po('Uxbridge','gochujang',4)); print(po('Uxbridge','gochujang',4))"
```

The second call says `Already placed under key 'Uxbridge:gochujang:<today>'` and
creates nothing. Check: `SELECT idempotency_key, quantity, status FROM purchase_orders;`
gives one row. Delete it afterwards (`DELETE FROM purchase_orders;` as the owner).

### 2.3 The MCP servers

```powershell
uv run python -m app.mcp       # serves all five on http://localhost:8100/<domain>/mcp
```

In a second terminal, list and call tools over the protocol:

```powershell
uv run python -c "import asyncio; from mcp import Client
async def main():
    async with Client('http://127.0.0.1:8100/inventory/mcp') as c:
        for t in (await c.list_tools()).tools: print(t.name, t.annotations.read_only_hint)
        print((await c.call_tool('check_stock', {'below_par_only': True})).content[0].text)
asyncio.run(main())"
```

`create_purchase_order` reports `read_only_hint False`: that hint tells a client such
as Claude Desktop to ask a human before calling it. Optional: with Node installed,
`npx @modelcontextprotocol/inspector` gives a browser UI; connect it to
`http://127.0.0.1:8100/menu/mcp` (transport: Streamable HTTP).

Optional, Claude Desktop: add a server to its config (`claude_desktop_config.json`):

```json
{"mcpServers": {"banchan-menu": {
  "command": "uv",
  "args": ["--directory", "D:/Documents/Banchan Korean Restaurant/Bancha RAG app/services/api",
           "run", "python", "-m", "app.mcp", "menu", "--stdio"]}}}
```

Ask Claude "what vegan dishes does Banchan have under £6?" and watch it call
`find_dishes`. The same code serves our agent in-process and Claude over stdio.

### 2.4 Discovery in Studio

`uv run langgraph dev`, then pick the **manager** graph. Ask: "How many orders did
each branch take on Friday 4 December?" Step through it:
1. the first model call has three tools;
2. it calls `find_tools` ("sales by branch");
3. the state gains `loaded_tools: ["sales_report", ...]`;
4. the next call has `sales_report` bound, and uses it.

### 2.5 The experiments

Read `experiments/tool-design/results.md` and `experiments/tool-exposure/results.md`.
To re-run the routing experiment (about 130k Groq tokens, 20 minutes; it uses most of
a day's free gpt-oss-120b quota):

```powershell
$env:PYTHONPATH = "services/api"
uv run python experiments/tool-design/run.py
```

`uv run python experiments/tool-exposure/run.py` is free: it only counts tokens.

---

## 3. Test by hand

1. `uv run pytest tests/test_tools.py tests/test_mcp.py tests/test_discovery.py tests/test_llm.py -v`.
   Read the names; they're the contract. Which test proves a customer agent can't
   hold `create_purchase_order`?
2. `uv run pytest tests/integration/test_operations_tools.py -v`: the inventory
   and analytics tools through RLS.
3. In the chat UI or Studio (concierge), ask "I'm allergic to sesame and want
   something under £8". Check whether it makes **one** `find_dishes` call with both
   filters (`exclude_allergens` and `max_price`). If it makes two calls, or drops a
   filter, that is a routing miss worth adding to `experiments/tool-design/cases.jsonl`.

---

## 4. Break it

1. **Give the customer a write tool.** In the registry, add `"customer"` to
   `create_purchase_order`'s core roles. Run `tests/test_tools.py`:
   `test_customers_never_hold_sales_or_ordering_tools` fails. That test is the
   policy, written down. Revert.
2. **Drop an allergen silently.** In `menu.py`, comment out the `if unknown:` block
   so unknown allergens are passed through. Run the tools tests and see which one
   catches it. Then ask yourself what the customer would have been told about
   "shellfish" (not one of the 14 regulated names: the right one is "crustaceans"
   or "molluscs"). Revert.
3. **Break discovery.** In `discovery.py`, empty `_STOPWORDS`. Run
   `tests/test_discovery.py`. "which ingredients are low in stock" now ranks
   `sales_report` first, because "which" matches "which dishes" in its description.
   This is the bug the test found while phase 4 was being built (DR-29). Revert.
4. **Exhaust the primary model.** Set `GROQ_MODEL=openai/gpt-oss-120b-nope` in
   `.env`, restart the API and ask anything. It fails, not falls back. Why? (A
   model that doesn't exist is a 404, not a capacity error. The chain only falls
   back on 429, 5xx and connection errors.) Revert.

---

## 5. Check yourself

1. Name four items of the tool-design checklist and where `find_dishes` applies each.
2. Why consolidate three menu tools into one, when "one tool per operation" sounds cleaner?
3. Why scope tools at registration rather than telling the model "don't use X"?
4. What does `find_tools` save, what does it cost, and why doesn't the concierge use it?
5. How does `create_purchase_order` stay safe when retried? What's the default key, and why that?
6. Why does the agent call tools in-process while external clients use MCP?
7. How can the MCP schema and the agent's schema never drift apart?
8. Which errors does the fallback chain fall back on, and why not on all of them?
9. What's progressive disclosure, and where does phase 4 use it twice?
10. The routing experiment changed two things at once: tools and prompt. Is that a flaw?

<details>
<summary>Answers</summary>

1. Consolidate rather than mirror the API (one tool for "which dishes?"); concise by
   default with a detailed mode (`detail="full"`); pagination and truncation (8 per
   page, "call again with offset=N"); actionable errors (unknown allergen lists the
   valid 14; no match says to relax a filter). Plus a description written for
   routing ("ALWAYS for allergy questions").
2. Tools mirror the user's intent, not the database's queries. With three, the model
   had to choose, and "vegan under £6 with no sesame" spanned two. Each extra
   similar tool is another way to route wrongly, and another schema on every call.
3. A tool the agent doesn't hold can't be called, whatever a prompt injection says;
   a prohibition in the prompt is a request. The ToolNode only contains the role's
   tools, so even a hallucinated call fails.
4. It saves schema tokens on every call: about 1,420 per call for the manager
   (1,787 against 365). It costs one extra round trip when a tool is needed. The
   concierge's five tools are in play in most conversations, so it would pay the
   cost without the saving.
5. An idempotency key, unique per tenant, enforced by the database
   (`ON CONFLICT DO NOTHING`). A repeat returns the existing draft. The default key
   is branch + ingredient + day, the natural identity of "reorder this today", so
   even a retry with new arguments from a confused model doesn't double-order.
6. Same process, same team: MCP would add serialisation, a hop and a failure mode for
   nothing. MCP is for crossing a boundary (Claude Desktop, other teams' agents),
   where a standard protocol earns its cost.
7. One definition. The adapter builds the MCP handler's signature from the
   BaseTool's own argument schema, and a test compares every server's listed
   schema with the registry over the real protocol.
8. Rate limits (429), server errors (5xx) and connection errors: capacity problems,
   which another model can absorb. A bad request would fail identically on every
   model, so falling back just triples the time to the same error.
9. Showing a short index and loading the detail only when needed. Tools: three
   bound, the rest found with `find_tools`. Skills: names and descriptions in the
   prompt, the body via `read_skill`.
10. It's deliberate: the experiment compares the v2 design with the v3 design, and a
    tool set is only usable with a prompt written for it. It can't say how much of
    the change is due to the tools and how much to the prompt. Separating them would
    need a third variant: v3 tools with a minimally edited v2 prompt.

</details>

---

## 6. Interview pack

**Three-sentence version.**
> I redesigned the agent's tools against a tool-design checklist: consolidated by
> intent, concise by default, paginated, with errors that say what to do next. Then I
> measured routing accuracy before and after on the production model. Tools are
> scoped by role at registration, so the customer agent holds five tools and none
> that write, while the manager copilot discovers the rest on demand, which cuts its
> schema overhead from about 1,800 to 365 tokens per call. The same definitions are
> served over MCP, so Claude Desktop or another team's agent gets exactly the
> contract our agent uses.

**Likely follow-ups.**
- *"How did you measure routing?"* 24 customer questions with allowed first tools,
  one call per question per variant at temperature 0, nothing executed. A case is
  right if every tool called is allowed. Result: no difference (23/24 each). The
  v2 prompt's routing rules had already done the work. The useful finding was the
  shared miss, which a one-sentence description fix solved.
- *"So was the rewrite worth it?"* Not for routing, and it costs about 7% more
  prompt tokens. It was worth it for five tools instead of seven, combined queries
  in one call, paging and visible unavailability. And I'd say plainly which of
  those I haven't measured yet.
- *"How do you make an agent's write safe?"* Idempotency key in the database,
  drafts rather than actions, a read-only hint for MCP clients, and (phase 7) human
  approval.
- *"Why not just give the model all the tools?"* Tokens on every call, and routing
  gets worse as similar tools pile up. The numbers are in the exposure experiment.
- *"Production gaps?"* MCP auth and per-caller tenant (phase 9 gateway); keyword
  tool search would need embeddings at hundreds of tools.

**Numbers.**
- Concierge: 7 tools down to 5. Menu tools: 3 down to 1 (650 down to 536 schema tokens).
- Manager: 9 tools bound = 1,787 tokens per call; core + `find_tools` = 365.
- Routing, v2 against v3: 23/24 each, with the same miss. v3 cost 2,020 prompt tokens per call
  against 1,893 (Groq's count). One description sentence fixed the shared miss.
- The honest headline: the redesign didn't improve routing on this set, and cost tokens.
  It was kept for reasons the experiment doesn't measure, which are named in DR-28.
