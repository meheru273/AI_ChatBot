# Our harness against deepagents (phase 5)

**Question.** Is building our own harness worth it, compared with LangChain's
`deepagents` (0.7.44), which gives planning, files, subagents and summarisation
out of the box? We measure task success, tokens, model calls and wall time on the
same tasks.

**Setup.**
- Both use the same model, `openai/gpt-oss-20b` on Groq at temperature 0. The
  smaller model saves the production model's daily quota.
- Both get the same domain tools, the same copilot prompt and the same two
  subagents (analyst, researcher). Each is used as designed:
  - ours binds a few core tools and finds the rest with `find_tools`;
  - deepagents binds every tool it is given, plus its own built-ins.
- **Not equal: skills.** Ours has the `read_skill` tool and the skills index in
  its prompt. The deepagents setup has no skills, because we didn't configure its
  skills backend. On the reorder task this matters: the `reorder-stock` skill
  explains what par is and how much to order.
- Correctness is checked against the world, not the wording:
  - **friday** is correct if the answer gives the busiest and quietest branches'
    orders (232 and 112) or revenue (£4,160 and £2,141);
  - **reorder** is correct if, after the run, the database holds draft purchase
    orders for exactly Uxbridge's two shortfalls (gochujang and rice cakes).
- Files: `raw.json` is the first full run. `raw_rerun.json` and
  `raw_reorder_repeats.json` are the reorder runs after the prompt fix.

## Results (2026-12-07 and 2026-12-08)

### Friday comparison (one run each)

| harness | correct | tokens | model calls | seconds |
|---|---|---|---|---|
| ours | yes | 11,693 | 8 | 29 |
| deepagents | yes | 17,853 | 5 | 81 |

Both got the numbers right. Ours made more calls (planning, a delegation and a
file write) but used 35% fewer tokens: each call carries a smaller prompt
(8.2k input tokens in all, against 16.2k).

### Reorder, first run

| harness | correct | what happened |
|---|---|---|
| ours | no | It wrote the order to `drafts/uxbridge_purchase_order.md` instead of calling `create_purchase_order`. |
| deepagents | no | Groq returned 400 "Parsing failed": the model produced a malformed tool call, and nothing retried it. |

Our failure was a prompt gap: nothing said that only the tool creates an order.
The prompt now says: "A purchase order exists only when create_purchase_order
returns an order id. Never write an order into a file instead." Deepagents uses
the same prompt, so the fix applies to both.

### Reorder, after the prompt fix (gpt-oss-20b)

| harness | correct | mean tokens | mean seconds |
|---|---|---|---|
| ours | 3 / 5 | 14,810 (4 metered runs) | 59 |
| deepagents | 1 / 4 | 21,705 | 95 |

How the failures happened:
- **Ours.** Two failures, then three passes in a row.
  - One run ended with an empty final message and no orders.
  - In the other (a traced run), it drafted gochujang with the tool, then wrote
    the rice-cake order only to a file. It's the same failure as before, half
    fixed.
- **Deepagents.**
  - Two runs ended with an empty final message and no orders.
  - One run read "1 of 4 kg tub" without recognising 4 as the par level. It
    reported par as "not found" and refused to order, after 13 calls and 36k
    tokens.

One check on the production model: ours on `gpt-oss-120b` passed (16,838 tokens,
8 calls, 67 s).

## What this shows, and what it doesn't

- **Tokens.** On average ours used about a third fewer tokens: 35% fewer on friday
  and 32% fewer on reorder. It wasn't true of every pair: in one reorder pairing ours
  used 18.2k against 14.6k.
  The cause is structural:
  - deepagents binds every tool and its built-ins on every call, and its system
    prompt is long;
  - ours binds three tools until discovery loads more, and keeps prompts short
    (DR-31).

  On a free tier capped at 8k tokens a minute, that difference decides how many
  tasks fit in a minute.
- **Reliability.** The run counts are far too small to call a winner. 3/5
  against 1/4 on a noisy 20B model is suggestive, not significant. The skills gap
  above favours ours on this task. The clearest finding is about the model:
  `gpt-oss-20b` often ends a run with an empty message, and sometimes swaps a
  tool call for a note. Our harness retries a malformed tool call; deepagents
  surfaced the Groq 400 as a crash.
- **Speed.** Ours was faster on average (59 s against 95 s on reorder), though not
  in every pair. Most of the time goes to waiting on Groq's per-minute limit, so
  fewer tokens usually means fewer waits.
- **Effort.** Ours is 651 lines in `app/harness/` plus 186 for the copilot, with
  7 unit tests. The deepagents setup is about 20 lines. Its features include
  pluggable file backends, sandboxed execution and human-in-the-loop interrupts;
  ours has none of these.
- **Tool output is part of the prompt.** The deepagents failure on "1 of 4 kg
  tub" shows that `check_stock`'s concise line needs the skill to be understood.
  Writing it as "on hand 1, par 4" would help any agent. That's a follow-up for
  the phase 8 evals, not done here.

**Decision:** keep our harness for the copilot (DR-34). Re-run this comparison
with more runs per task once phase 8 has an eval harness to drive it.
