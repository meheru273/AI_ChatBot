# Tool exposure: bind everything, or discover on demand (phase 4)

**Question.** What does it cost the manager copilot, per model call, to bind every
tool it may use, compared with binding three and discovering the rest through
`find_tools`?

**Setup.**
- The tool schemas are converted exactly as LangChain sends them (`convert_to_openai_tool`).
- They are counted with tiktoken's `o200k_base`, the gpt-oss tokenizer family. There are no API calls.
- Caveat from the tool-design experiment: Groq's real count of a rendered schema can be higher than the JSON count. Treat these as lower bounds.
- Run it with `uv run python experiments/tool-exposure/run.py`.

## Results (2026-12-07)

| manager binds | tools | schema tokens per call |
|---|---|---|
| every tool | 9 | 1,787 |
| core + `find_tools` | 3 | 365 |

Per tool: `find_dishes` 535, `sales_report` 280, `create_purchase_order` 222,
`search_knowledge` 168, `web_search` 162, `check_stock` 133, `read_webpage` 111,
`find_tools` 108, `read_skill` 89, `get_restaurant_info` 87.

## What it shows

- **Discovery saves about 1,420 tokens on every call that doesn't need the extra tools.** Groq's free gpt-oss-120b allows 8,000 tokens a minute, so that is roughly a fifth of a minute's budget per call.
- **It costs one model round trip when a tool is needed:** the `find_tools` call plus its result, roughly the size of the prompt again. Discovery wins when a task makes more than about two calls without needing most tools. That is typical of the copilot, whose tasks each touch one or two domains.
- **One tool dominates.** `find_dishes` alone is 30% of the full set, because it is the consolidated menu tool with twelve parameters. Consolidating saves tool *count*, but the schema gets bigger (see the tool-design experiment).

## Decision

Keep discovery for the manager, and keep all five tools bound for the concierge (whose
tools are nearly all used in a typical conversation). Not measured yet: routing
accuracy with discovery against everything bound. It needs multi-step copilot tasks
with known right answers, which phase 8's agent evals will provide.
