# Saving memories during the chat, or after it? (phase 6)

**Question.** The chat model can save a fact the moment it's said (`remember`), or a
worker can read the finished conversation later. Which facts does each catch?

**Setup.**
- The memory eval's six guests, 15 facts we expect to be remembered.
- In chat: gpt-oss-120b with only `remember` bound, one guest message at a time.
- After: the real worker (gpt-oss-20b), from `experiments/memory/raw.json`.
- Run it with `PYTHONPATH=services/api uv run python experiments/memory-writes/run.py`.

## Results (2026-12-13)

| | facts caught | cost |
|---|---|---|
| in the chat | 8 of 15 | one more model call, 0.8 s (median of 18) |
| by the worker | 14 of 15 | nothing the guest can feel; minutes late |

- **In chat, it saved** every allergy of the guest's own, every diet and the name. It
  **missed** most passing remarks: likes, spice level, "lunch for 12 every Tuesday".
- **In chat, it saved one false fact.** Mina said "my daughter can't have milk" and the
  model stored an allergy to milk for *Mina*. The worker stored it as a household fact.
  We have since told `remember` that someone else's allergy is a household fact. The
  table was measured before that change.
- **The worker missed one:** that Priya now dislikes kimchi. It only ended "likes kimchi".

## Read this before quoting the numbers

- The worker gets an easier job: the whole conversation, and no other task.
- The chat side ran with only one tool bound. In the real app, next to a menu search, the
  model has also skipped `remember` for a stated allergy. Real numbers will be lower.
- The two sides used different models, the ones each uses in production.
- The scorer first required a fact to be still true. That unfairly failed the worker for
  saving Lena's peanut allergy and then correctly ending it. Fixed, and the row rescored.

## Decision

Both (DR-36). The worker is the one we rely on; the chat path makes an allergy available
within the same visit, when it works.
