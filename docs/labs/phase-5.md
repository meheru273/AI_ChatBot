# Lab — Phase 5: The harness, and deep agents

**Time:** about 3 hours. **You need:** the `core` profile (Postgres with the phase 1
sales and phase 4 inventory), `.env` with your Groq key, PowerShell at the repo root.
A copilot run costs 20–60k Groq tokens; the free gpt-oss-120b allows about 200k a day,
so plan your runs.

**What phase 5 built:**
- **our own agent harness** (`services/api/app/harness/`): a LangGraph loop with
  four middleware hooks, and six middlewares (planning, a virtual filesystem,
  subagents, compaction, offloading, skills);
- a **token budget** that ends a runaway task with a partial answer;
- the **manager copilot** on that harness, with two subagents (analyst,
  researcher) and tool discovery;
- **durable threads**: a Postgres checkpointer, and a CLI that resumes a killed run;
- a **comparison** with LangChain's `deepagents` on the same tasks and model.

---

## 0. Setup (5 minutes)

```powershell
docker compose --profile core up -d     # applies migration 0005 (schema "agent")
docker compose exec postgres psql -U banchan -d banchan -c "\dn"
```

You should see the `agent` schema, owned by `app_user`. The checkpointer creates its
tables there on first use.

---

## 1. Tour

Read in this order; each file is short.

| Path | Read it for |
|---|---|
| `app/harness/middleware.py` | The whole interface: `tools`, `prompt(state)`, `before_model`, `after_tools` |
| `app/harness/graph.py` | The loop, `prepare -> agent -> tools -> after_tools`, and the token budget |
| `app/harness/state.py` | What gets checkpointed: messages, todos, files, summary, tokens |
| `app/harness/planning.py` | `write_todos`, and the plan rendered into every prompt |
| `app/harness/filesystem.py` | Files in state; `InjectedState` gives tools read access to it |
| `app/harness/subagents.py` | `task`: a fresh graph, the brief as its only input, one message back |
| `app/harness/compaction.py` | The cut that never orphans a tool result |
| `app/harness/offloading.py` | Replacing a message in place by reusing its id |
| `app/copilot/agent.py`, `prompts.py` | The copilot: which middlewares, which subagents |
| `app/copilot/__main__.py` | The CLI: threads, `--resume`, streaming progress |
| `app/db/checkpoints.py` | The checkpointer, and why its tables live in schema `agent` |
| `experiments/harness-comparison/` | Ours against deepagents |
| `docs/architecture.md` | DR-32 (harness), DR-33 (durable threads), DR-34 (comparison) |

Then answer: which hook would you use to add a middleware that redacts phone numbers
from tool results before the model sees them?

---

## 2. Operate

### 2.1 A multi-step task

```powershell
cd services/api
uv run python -m app.copilot --thread fri "Compare sales on Friday 4 December across our three branches. Which was busiest and which quietest, by how much, and which dishes drove the gap?"
```

Watch the progress lines:
- `plan:` the copilot's todo list, updated as it goes;
- `-> task(...)` a brief to the analyst. Read it: is it complete enough for an agent
  that sees nothing else?
- `<- task:` the analyst's answer, which is all the parent ever sees of that work;
- `-> write_file(...)` findings saved to the workspace.

At the end it prints the tokens used by the whole thread, subagents included.

### 2.2 Look inside the thread

```powershell
uv run python -c "import asyncio, sys
from app.copilot.agent import build_copilot
from app.db.checkpoints import open_checkpointer
async def main():
    async with open_checkpointer() as saver:
        s = (await build_copilot(checkpointer=saver).aget_state({'configurable': {'thread_id': 'banchan:fri'}})).values
        print('todos:', s.get('todos')); print('files:', list(s.get('files', {}))); print('tokens:', s.get('tokens_used'))
asyncio.run(main(), loop_factory=asyncio.SelectorEventLoop)"
```

The plan, the workspace and the token count are all in Postgres. Look at the raw
tables too: `SELECT thread_id, count(*) FROM agent.checkpoints GROUP BY 1;` (as the
owner, `-c "SET search_path=agent" ...` or with the schema prefix).

### 2.3 Kill it and resume

Start a task that takes several steps, and press **Ctrl+C** after the first
`<- task:` line:

```powershell
uv run python -m app.copilot --thread reorder "What is below par at Uxbridge? Draft purchase orders to bring each item back above par."
# Ctrl+C after a few steps
uv run python -m app.copilot --resume reorder
```

The resume prints `Resuming reorder at: ...` with the step it was in, and carries on.
Check `SELECT * FROM purchase_orders;`: each item has exactly one draft, even if the
kill landed between drafting one and reporting it. That's the idempotency key
(DR-28) doing the work that resume can't. Delete the drafts afterwards.

### 2.4 Studio

`uv run langgraph dev` now serves three graphs: `concierge` (customer), `manager`
(phase 4: a plain loop with discovery) and `copilot` (phase 5: the harness). Ask
`manager` and `copilot` the same question from 2.1 and compare the graphs Studio
draws: the copilot has the `prepare` and `after_tools` nodes where the middlewares
run. In the copilot's state panel, watch `todos`, `files` and `tokens_used` change
step by step. Which run used fewer tokens? (`tokens_used` for the copilot; for
`manager`, the counts are in LangSmith if it is configured.)

Studio keeps threads in its own in-memory checkpointer, not in schema `agent`:
a Studio thread does not survive `langgraph dev` restarting, but a CLI thread does.

### 2.5 The comparison

Read `experiments/harness-comparison/results.md`. In short, on gpt-oss-20b:

| task | ours | deepagents |
|---|---|---|
| Friday comparison | correct, 11.7k tokens, 29 s | correct, 17.9k tokens, 81 s |
| Reorder (after the prompt fix) | 3/5 correct, mean 14.8k tokens | 1/4 correct, mean 21.7k tokens |

Before reading on, answer: why is "3/5 against 1/4" not enough to say ours is more
reliable? (The run counts are small, and only ours had the reorder skill.) Then
read about the first reorder run: our copilot wrote the order into a *file*
instead of calling the tool. What in the harness made that failure possible, and
what fixed it?

To re-run it (on gpt-oss-20b, so it doesn't spend the production model's day):

```powershell
$env:PYTHONPATH = "services/api"
uv run python experiments/harness-comparison/run.py
```

---

## 3. Test by hand

1. `uv run pytest tests/test_harness.py -v`: one test per middleware, all with
   scripted models. Read `test_a_subagent_returns_only_its_answer_and_its_tokens_count`:
   it checks isolation (the parent never sees the subagent's tool output) *and*
   accounting (the subagent's tokens still count).
2. `uv run pytest tests/integration/test_resume.py -v`: the kill-and-resume proof.
   Read how the kill is simulated: a `BaseException`, which no `except Exception`
   catches, like Ctrl+C.
3. Budget: run a copilot task with the budget set low. Temporarily change
   `TOKEN_BUDGET` in `app/copilot/agent.py` to `8000` and ask the Friday question.
   The log warns `token budget 8000 spent; forcing an answer`, and the answer says what
   it couldn't finish. Put it back.

---

## 4. Break it

1. **Orphan a tool result.** In `compaction.py`, delete the `while ... ToolMessage`
   loop. Run `tests/test_harness.py`: the compaction test fails on its last
   assertion. With a real model, the API would reject the next call: a tool result
   whose call is gone. Revert.
2. **Leak the subagent's context.** In `subagents.py`, return the subagent's whole
   message list as the tool result instead of the last message. Run the harness
   tests. Which assertion catches it, and what would it cost in tokens per
   delegation? Revert.
3. **No idempotency.** Pass `idempotency_key=str(uuid.uuid4())` in
   `create_purchase_order` (a new key every call), then repeat 2.3 and kill the run
   right after a `-> create_purchase_order` line. Resume. Are there now two drafts for
   one item? That's at-least-once execution without an idempotent write. Revert.
4. **Lose the checkpointer.** Run the copilot CLI with Postgres stopped
   (`docker compose stop postgres`). It fails at startup, not mid-task, because the
   checkpointer opens first. Is failing fast the right call for a copilot? What
   would you do for the customer chat? Start Postgres again.

---

## 5. Check yourself

1. What are the harness's four hooks, and which middleware uses which?
2. Why is planning a *tool*, when the plan has no effect on the world?
3. Why keep files in graph state instead of on disk?
4. What does a subagent buy, and what does it cost?
5. Compaction vs offloading: what does each fix, and when does each trigger?
6. How does the token budget stop a task, and why can it overshoot?
7. After a kill, which step runs again on resume, and what makes that safe?
8. Why does the checkpointer get its own schema?
9. When would you use deepagents instead of this harness?
10. Name one thing the harness does *not* do yet that a production copilot needs.

<details>
<summary>Answers</summary>

1. `tools` (Planning, Filesystem, Subagents, Skills), `prompt` (Planning,
   Filesystem, Subagents, Compaction's summary, Skills), `before_model`
   (Compaction), `after_tools` (Offloading).
2. Because its value is in the context: the plan is re-rendered into every prompt,
   so the model can't lose track after many tool calls, and an observer can see
   progress. Writing it is an explicit commitment the model then follows.
3. It's checkpointed with the thread (a resumed run gets its notes back), it's
   isolated per thread, and it can't touch the host's real files: no path
   traversal, no sandbox needed.
4. Context isolation: a multi-call investigation costs the parent only the answer's
   tokens, so the parent stays small enough to plan. The cost is that the subagent
   starts from zero: the brief must be complete. There's also an extra model call
   to write the brief, and a subagent can't ask follow-up questions.
5. Compaction fixes a long *history*: past a token threshold, before a model call,
   old turns become a summary. Offloading fixes one *big result*: after tools run,
   a result over a size limit goes to a file and leaves a preview. One is about
   accumulation, the other about a single spike.
6. Before each model call, if `tokens_used` has reached the budget, the call gets no
   tools and an instruction to answer now. The check happens before a call, so the
   call that crosses the line still completes: the overshoot is at most one call's
   tokens.
7. The step that was running when the process died: its result was never
   checkpointed. Completed steps are not repeated. It's safe only if that step's
   side effects are idempotent, which is why the purchase-order write has an
   idempotency key. This is the same at-least-once logic as the Kafka consumers.
8. `setup()` creates and migrates tables. Giving the app role its own schema lets it
   do that without CREATE rights on `public`, where the RLS-protected tables live.
9. When the defaults fit and time matters more than control: it gives you planning,
   files, subagents and summarisation in a dozen lines, plus features ours lacks
   (sandboxed execution backends, more file tools, human-in-the-loop hooks). Ours
   wins where you need to explain and test every behaviour, keep prompts small for
   a tight token budget, or plug in your own discovery and budgets. Measured
   (DR-34): about a third fewer tokens, for about 650 lines of our own code.
10. Any of: human approval interrupts for writes (phase 7); a tenant check on thread
    access (phase 9); long-term memory across threads (phase 6); streaming partial
    answers to a UI; per-subagent budgets; evals of task success (phase 8).

</details>

---

## 6. Interview pack

**Three-sentence version.**
> I built my own agent harness on LangGraph: an agent loop with four middleware
> hooks, and six capabilities on top (planning, a virtual filesystem, subagents
> with isolated context, compaction, offloading of large tool results, and skills),
> each one unit-tested with scripted models. The manager copilot runs on it inside a
> token budget, on durable Postgres threads: a run killed mid-task resumes from its
> last step, and idempotent writes make the re-executed step safe. I then ran the
> same tasks on LangChain's deepagents and compared tokens, calls, time and success.

**Likely follow-ups.**
- *"Why build your own instead of using deepagents?"* To understand and test every
  behaviour, and to fit a free-tier budget: see the comparison numbers. Then the
  honest part: deepagents has features mine lacks, and for many teams it's the
  right default.
- *"How does resume work?"* A checkpoint after every graph step, keyed by thread.
  Resuming re-runs only the step that was in flight, which is at-least-once, so
  writes need idempotency keys.
- *"How do you keep context small?"* Subagents (isolation), offloading (big
  results become files), compaction (old turns become a summary), and discovery
  (tools bound only when needed). Each is measured or tested.
- *"What breaks?"* The quality of the subagent brief, and compaction losing a detail
  the summary dropped. Both are why the copilot saves findings to files as it goes.
  And a capability can create a shortcut: with a filesystem, a small model wrote a
  purchase order into a file and called the job done. Success checks must look at
  side effects, not the answer.

**Numbers.**
- Harness: 651 lines in `app/harness/`, one test per middleware, 7 tests, no LLM calls.
- Copilot: token budget 60k per thread; two subagents.
- Comparison with deepagents (same model, tools and prompt): about a third fewer
  tokens on average (11.7k vs 17.9k on one task; mean 14.8k vs 21.7k on another).
  Task success was too close to call on a handful of runs.
- A real failure, found and fixed: the model "drafted" an order into the virtual
  filesystem instead of calling the tool. The check is a database query, not the
  answer's wording, so it was caught.
