# Lab — Phase 7: Workflows, approvals and undo

**Time:** about 2 hours. **You need:** the `core` and `stream` profiles, your `.env`,
PowerShell.

**What phase 7 built:**
- the **recall responder**: wakes on a real food alert, works out which dishes are
  affected, asks a person, and takes them off sale;
- an **approval queue** in Postgres, with undo;
- the **daily briefing**, whose numbers are checked by code before it's sent;
- two measurements: the recall matching on 20 real alerts, and workflow against agent.

---

## 0. Setup

```powershell
docker compose --profile core --profile stream up -d
cd services/stream; uv run python -m stream.admin.topics; cd ../api
uv run python -m app.workflows.recall      # terminal 1: the responder
```

Use a second terminal in `services/api` for everything else.

---

## 1. Tour

| Path | Read it for |
|---|---|
| `app/workflows/recall/graph.py` | The steps. Only `match` and `verify` use a model |
| `app/workflows/recall/matching.py` | The enum built for each call, and the story of why (DR-38) |
| `app/workflows/recall/execute.py` | The saga: do, and put back |
| `app/workflows/actions.py` | `decide`: one `UPDATE` that only works once |
| `app/workflows/recall/runner.py` | How a decision reaches a paused graph |
| `app/workflows/briefing/write.py` | Generate, check in code, try again, or use a template |
| `docs/architecture.md` | DR-38 to DR-40 |

Then answer: can the model in this workflow take a dish off sale?

---

## 2. Operate

### 2.1 A real recall

FSA-FAFA-03-2026 is a real alert about eggs from a supplier in our seed data.

```powershell
cd ../stream; uv run python -m stream.ingest.fsa FSA-FAFA-03-2026; cd ../api
uv run python -m app.workflows.approve            # the queue
```

Terminal 1 logs the alert; the queue shows a proposal naming the egg dishes. (If it
doesn't, this alert was handled in an earlier run: the same alert is only ever one
proposal. List everything with
`SELECT status, summary FROM agent_actions` in psql.)

### 2.2 Decide, and see it happen

```powershell
uv run python -m app.workflows.approve <id> yes --by you
docker compose exec mongo mongosh --quiet menu --eval "db.menuitems.find({isAvailable:false},{name:1,_id:0}).toArray()"
uv run python -m app.workflows.approve <id> no --by someone-else
```

The last one is refused: the first decision stands.

### 2.3 Undo

```powershell
uv run python -m app.workflows.approve <id> undo --by you
```

Run the Mongo query again: the dishes are back.

### 2.4 The briefing

```powershell
uv run python -m app.workflows.briefing 2026-12-05
```

Check two of its numbers yourself with a `sales_report`-style query or the copilot.

---

## 3. Test by hand

1. `uv run pytest tests/test_recall_workflow.py tests/test_briefing.py tests/integration/test_actions.py -v`
2. `uv run python -m evals.recall.run`: 20 real alerts, 4 of which matter to us.
   Expect 0 missed and 0 false.
3. Read `experiments/workflow-vs-agent/results.md`. Which claim in it would be unfair to
   repeat without its caveat?

---

## 4. Break it

1. **Crash between approval and action.** Stop terminal 1. Approve a proposal. Nothing
   happens. Start terminal 1 again: it finishes the job. Where was the decision kept?
2. **Two managers at once.** Run `yes` and `no` for the same proposal in two terminals as
   close together as you can. Exactly one wins, every time. Find the SQL that does it.
3. **Lie to the briefing.** In `briefing/write.py`, find the number check. Make the prompt
   ask for "a forecast of tomorrow's revenue". What gets sent? Undo the change.

---

## 5. Check yourself

1. When is a workflow better than an agent?
2. Why does the API only record a decision?
3. What is a saga, and why is one needed here?
4. Why is the list of dishes stored in the action instead of worked out again for undo?
5. What went wrong with the first matching version, and what is the general rule?
6. Why does an updated alert need a second approval?

<details>
<summary>Answers</summary>

1. When you can write the steps down in advance. It's cheaper, faster, and can be tested
   step by step. An agent earns its cost when the next step depends on what was found.
2. If the API acted and crashed half-way, the action would be lost. A stored decision
   survives, and the worker finishes it.
3. A change across systems with no shared transaction: each step has a step that undoes
   it. Postgres and Mongo can't commit together.
4. Things change in between. Working it out again could put back a dish that someone else
   took off sale for another reason.
5. The model wrote a product name where an id belonged, and a filter dropped it without a
   word: a missed recall. Never drop a model's answer silently. Better, make a wrong
   answer impossible.
6. It may list more products. Approval covers what the person saw.

</details>

---

## 6. Interview pack

**Three-sentence version.**
> I built an ambient agent that reacts to real Food Standards Agency alerts: it matches them
> to our ingredients, finds the dishes, and asks a manager before taking them off sale, with
> undo. The order of steps is fixed in code and a model is used only for two judgements. I
> measured the same idea on a daily briefing, where a workflow used about 40 times fewer
> tokens than an agent and never missed a fact.

**Likely follow-ups.**
- *"Why not let the agent decide?"* It's food safety: the cost of a wrong action is high and
  a person can check the proposal in seconds.
- *"How do you know the matching works?"* 20 real alerts, three runs: none missed, no false
  alarms. Only four are positive, so it's a regression test more than a proof.
- *"Tell me about a bug."* The silently dropped match (DR-38).

**Numbers.** Matching: 0 of 4 missed, 0 of 16 false. Briefing: 911 tokens against about
36,000; 9, 9, 9 facts against 9, 8, 2.
