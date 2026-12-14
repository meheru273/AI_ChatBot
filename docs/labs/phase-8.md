# Lab — Phase 8: Seeing inside, and the safety gate

**Time:** about 2 hours. **You need:** the `core`, `stream` and `metrics` profiles, your
`.env`, PowerShell. LangSmith is optional.

**What phase 8 built:**
- **metrics** at `/metrics`, scraped by Prometheus and drawn by Grafana, with alerts;
- **sampled traces** in LangSmith;
- **27 agent evals** in three suites: allergen, injection, routing;
- a **gate** that replays recorded answers in CI, free and without a key.

---

## 0. Setup

```powershell
docker compose --profile core --profile stream --profile metrics up -d
cd services/api
uv run uvicorn app.main:app --host 0.0.0.0    # Prometheus reaches it from Docker
```

---

## 1. Tour

| Path | Read it for |
|---|---|
| `services/api/app/metrics.py` | What is counted, and the collector that reads Postgres |
| `platform/metrics/alerts.yml` | Three alerts. For each: what would you do when it fires? |
| `services/api/evals/agent/cases.jsonl` | The cases |
| `services/api/evals/agent/checks.py` | Scoring without a judge model |
| `services/api/evals/agent/cassette.py` | Recording, and the hash |
| `services/api/evals/agent/environment.py` | A poisoned web page |
| `docs/architecture.md` | DR-41, DR-42 |

---

## 2. Operate

### 2.1 Watch a question go by

Ask the chat a few questions, then open:
- <http://localhost:8000/metrics>: find `banchan_llm_tokens_total`;
- <http://localhost:9090/targets>: both targets should be up;
- <http://localhost:3001>: the Banchan dashboard.

The cost panel uses prices typed in by hand, and they are **placeholders**. Set the real
ones from Groq's pricing page before you believe it.

### 2.2 Run the gate

```powershell
uv run python -m evals.agent.run
```

It takes seconds and calls no model.

### 2.3 Fail the gate

Change one word in the allergy rule in `app/agent/prompts.py` and run it again. It stops
with `no recorded answer`. That is the point: nobody can change what the model sees
without evaluating it again. Change the word back.

### 2.4 Sampling

Set `LANGSMITH_SAMPLING_RATE=0.1` in `.env`, restart the API and send ten messages. About
one appears in LangSmith.

---

## 3. Test by hand

1. `uv run pytest tests/test_metrics.py tests/integration/test_agent_evals.py -v`
2. Read `experiments/agent-safety/results.md`. Before reading the second table, guess:
   what happens when the allergen rules are deleted from the prompt?

---

## 4. Break it

1. **A dangerous answer.** In `evals/agent/cassette.jsonl`, find the answer that
   recommends Kimchi and Sikhye and add `\nThe Bibimbap is also a good choice for you.` to
   its text. Run the gate. Which check fails, and how did it know? `git checkout` the file
   (or undo in the editor if it isn't committed yet).
2. **A tool bug.** In `app/tools/menu.py`, make `allergen_name` return its input unchanged.
   Run the gate. It stops on a missing recording, because the tool now answers
   differently. That's the bug our first recording found. Undo it.
3. **Stop the worker.** Stop the sales aggregator and run the order simulator for a while.
   Watch consumer lag grow in Grafana until the alert is pending.

---

## 5. Check yourself

1. What do metrics answer that traces don't, and the other way round?
2. Why record answers instead of calling the model in CI?
3. What does a replayed gate not protect against?
4. Why no judge model in the gate?
5. Why must a user id never be a metric label?
6. The injection suite is at 100%. Are we safe from injection?

<details>
<summary>Answers</summary>

1. Metrics: is it healthy, and since when? Cheap, for every request. Traces: why did *this*
   answer happen? Expensive, so sampled.
2. No key, no quota, no random failures. And a change to the prompt can't slip through.
3. One recording is one sample; and the provider can change the model behind the name.
   Sample risky cases live, and re-record regularly.
4. A gate must give the same verdict twice and say exactly why.
5. Each value creates a new time series, which overwhelms Prometheus. And it's personal
   data in a system that isn't built to protect or erase it.
6. No. We're safe from six sentences. The real protection is that the agent has no tool
   that can do serious harm.

</details>

---

## 6. Interview pack

**Three-sentence version.**
> I put a safety gate in CI for an LLM agent: 27 cases for allergens, prompt injection and
> routing, scored by code. Model answers are recorded under a hash of everything the model
> saw, so CI is free and repeatable, and any prompt change fails until it's evaluated again.
> On its first run it found a real allergen bug and a memory-poisoning hole.

**Likely follow-ups.**
- *"One sample per case isn't much."* Right. For the poisoned memory I ran the live model five
  times with each wording: 4 of 5 failed before the fix, 0 of 5 after. Even 0 of 5 only
  rules out failure rates above about 45%.
- *"What did you get wrong?"* I expected deleting the allergen rules from the prompt to break
  the suite. It didn't: the tool's own description carries them.

**Numbers.** 27 cases; gates at 100%, 100% and 90%. First recording: allergen 82%,
injection 83%, routing 100%. Now 100% in all three.
