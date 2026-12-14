# Guest memory: what should the model be given? (phase 6)

**Question.** A guest comes back. Compare four ways to supply what they said before:
nothing, plain retrieval over old messages, our typed memory, and the full history.

**Setup.**
- Six guests, 18 past sessions, 27 questions with phrase-checked answers: `evals/memory/`.
- Question types: recall, what happened when (episodic), things never said (abstain),
  changed facts (update), and "was it ever true" (temporal).
- The long version adds eight forgettable chats per guest.
- Typed memory was built by the real worker with gpt-oss-20b.
- Run it with `uv run python -m evals.memory.run` (add `--long`).

## Results (2026-12-13)

Short histories, answers by gpt-oss-20b:

| variant | correct | context tokens |
|---|---|---|
| no memory | 6/27 | 0 |
| plain retrieval | 25/27 | 140 |
| **typed memory** | **27/27** | 190 |
| full history | 26/27 | 216 |

Long histories, answers by qwen3.8-27b:

| variant | correct | recall | episodic | abstain | update | temporal | context tokens |
|---|---|---|---|---|---|---|---|
| no memory | 6/27 | 1/12 | 0/4 | 5/5 | 0/3 | 0/3 | 0 |
| plain retrieval | 24/27 | 11/12 | 2/4 | 5/5 | 3/3 | 3/3 | 143 |
| typed memory | 21/27 | 9/12 | 2/4 | 5/5 | 3/3 | 2/3 | 277 |
| **full history** | **26/27** | 12/12 | 3/4 | 5/5 | 3/3 | 3/3 | 639 |

## Read this before quoting the numbers

- **The two tables can't be compared with each other.** gpt-oss-20b ran out of its daily
  quota, so another model answered the long set. Length and model changed together.
- **Two of typed memory's six misses are not missing data.** Asked for Mina's and Priya's
  allergies, qwen said "I don't know". For Mina we checked: the allergy was in the
  prompt three times. The section says "on file, NOT confirmed today", which is right
  for serving food and seems to make this model hold back. An earlier wording of the
  section gave the same answer. Qwen is also the chat's first fallback, so this matters.
- **At least one miss is real loss.** The worker never stored how spicy Lena likes her food.
- **The set is small and we wrote it.** We have not run LongMemEval or LoCoMo, and have
  not compared an off-the-shelf memory library.

## Decision

Keep typed memory (DR-35), but not because it answers better: it doesn't, at this size.
Full history is the most accurate and costs 640 tokens. Typed memory is kept because it
stays bounded as history grows, can say what was true or believed on a given date, can
be erased per person, and lets code enforce the allergy rule.

Next time: answer the long set with gpt-oss-20b, and store the taste facts the worker
missed.
