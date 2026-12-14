# The morning briefing: fixed workflow, or agent? (phase 7)

**Question.** The managers' daily briefing needs the same facts every morning. Should
code gather them and a model write them up, or should an agent do the whole task?

**Setup.**
- Task: the briefing for Saturday 5 December 2026, three runs each.
- Model: qwen3.8-27b for both. It was chosen for its separate Groq quota.
- Workflow: `app/workflows/briefing`, two SQL queries and one model call.
- Agent: the manager copilot (DR-32), asked for the same thing in one sentence.
- Scored by code against the database: nine facts the briefing must contain.
- Run it with `uv run python experiments/workflow-vs-agent/run.py`.

## Results (2026-12-13)

| | facts (of 9) | tokens (mean) | seconds (mean) |
|---|---|---|---|
| workflow | 9, 9, 9 | 911 | 1 |
| agent | 9, 8, 2 | 35,909 | 271 |

## Read this before quoting the numbers

- **The agent did not make up figures.** The script flags numbers that aren't in the
  data, and it flagged two agent runs. We checked by hand: every one was a correct
  subtraction, such as "down £609.50". `raw.json` calls that field `invented`; it
  means "not in the query results".
- **The 2 is partly our scoring.** In that run the agent wrote the briefing in an
  earlier message and ended with "Briefing delivered above". Only the last message is
  scored, because only the last message would be sent.
- **Most of the 271 seconds is waiting** for the free tier's 8,000 tokens a minute. On
  a paid plan the agent would be several times faster. The token ratio would not change.
- Three runs on one day's data show a size of effect, not a success rate.

## Decision

Workflow for the briefing (DR-40). When the steps are known, an agent spends about 40
times the tokens to rediscover them, and its output varies in ways a recipient would
notice. The copilot stays an agent because its questions aren't known in advance.
