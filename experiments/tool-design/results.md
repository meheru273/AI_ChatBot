# Tool design: v2 tools against tools rewritten to the checklist (phase 4)

**Question.** Does replacing the three v2 menu tools (`search_menu`, `filter_menu`,
`list_menu_categories`) with one consolidated `find_dishes` route customer questions
better, and what does it cost in prompt tokens?

**Setup.**
- Two variants, each a tool set with the system prompt written for it:
  - **v2** has seven tools. They were frozen in `v2_tools.json` before the rewrite.
  - **v3** has five, taken from the live registry.
- There are 24 customer questions (`cases.jsonl`), each with the tools allowed for its first call. They cover allergens, named dishes, filters, browsing, restaurant facts, knowledge and web questions.
- The model is `openai/gpt-oss-120b` on Groq at temperature 0, with one call per question per variant.
- Only the first response is read, and nothing is executed. A case counts as correct if the model calls at least one tool and every tool it calls is allowed.
- Prompt tokens are Groq's own count (`usage.input_tokens`).

## Results (2026-12-07)

| variant | routed correctly | prompt tokens per call |
|---|---|---|
| v2 (7 tools) | 23/24 | 1,893 |
| v3 (5 tools) | 23/24 | 2,020 |

| intent | v2 | v3 |
|---|---|---|
| allergen | 5/5 | 5/5 |
| named dish | 4/4 | 4/4 |
| filter | 4/4 | 4/4 |
| browse | 2/2 | 2/2 |
| restaurant | 3/3 | 3/3 |
| knowledge | 3/4 | 3/4 |
| web | 2/2 | 2/2 |

The per-question log is in `full_run.log`.

## What it shows

- **No routing difference on this set.** v2 was already at 23 of 24: the v2 prompt's explicit routing rules leave little for a tool redesign to fix. With 24 questions, one question is 4 points, so a small real difference couldn't be seen anyway.
- **Both variants missed the same question.** "Can I pay cash on delivery?" went to `get_restaurant_info` instead of `search_knowledge`. That is a *description* problem, shared by both designs: the restaurant tool's description lists what it has, and says nothing about what it doesn't have.
- **v3 costs more tokens per call, not fewer.** The surprise: tiktoken counts v3's tool schemas as smaller (1,064 tokens against 1,183). But Groq's count of the real prompt is 127 tokens *higher*. The likely cause is that the chat template renders a schema with many optional, typed, defaulted parameters (`find_dishes` has twelve) more verbosely than three small schemas. So count tokens the way the provider does, not the way the JSON looks.

## Follow-up: fixing the shared miss

We added one sentence to `get_restaurant_info`'s description: "It has no payment,
refund or ordering policies: those are in search_knowledge." Then we re-ran v3 on the
restaurant and knowledge questions (`run.py v3 restaurant,knowledge`, kept in
`raw_subset.json`):

| intent | before | after |
|---|---|---|
| restaurant | 3/3 | 3/3 |
| knowledge | 3/4 | **4/4** |

The cash question now goes to `search_knowledge`, and the other six are unchanged.
This is one deterministic re-run on seven questions: evidence that the fix works and
broke nothing nearby, not a new accuracy figure.

## Decision

**Keep v3.** Routing is equal and v3 costs about 7% more prompt tokens per call. It
stays because of what this experiment doesn't measure:
- the concierge must hold five tools (the phase 4 goal);
- a combined question ("vegan, under £6, no sesame") is one call in one tool, by construction;
- unavailable dishes are shown and marked instead of filtered out;
- long lists are paged.

The claim that combined questions need fewer calls is **untested**. It needs a
multi-turn run with tools actually executed, which is the next experiment to run when
the Groq budget allows. The lesson worth keeping is the follow-up: the cheapest
routing fix was one sentence in a description, found by reading the misses.
