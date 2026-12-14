# Lab — Phase 6: Memory

**Time:** about 2 hours. **You need:** the `core` and `stream` profiles, `.env` with your
Groq and Jina keys and a `JWT_SECRET` (see `.env.example`), PowerShell.

**What phase 6 built:**
- **facts** about each guest in Postgres, with the dates they were true and the dates we
  believed them;
- a **worker** that reads finished conversations from Kafka and extracts facts;
- the **`remember` tool**, for saving something during the chat;
- **procedures**: standing instructions the manager gives the copilot;
- **show me** and **forget me** for guests;
- a **memory eval** comparing four ways to remember.

---

## 0. Setup

```powershell
docker compose --profile core --profile stream up -d
cd services/stream; uv run python -m stream.admin.topics; cd ../api
uv run uvicorn app.main:app                # terminal 1
uv run python -m app.memory                # terminal 2: the memory worker
```

In terminal 3, sign in as a guest (phase 9 explains the token):

```powershell
cd services/api
$mina = "Bearer " + (uv run python -m app.security mina)
function chat($text, $thread) {
  $body = @{ thread_id = $thread; messages = @(@{ role = "user"; content = $text }) } | ConvertTo-Json -Depth 4
  (Invoke-RestMethod localhost:8000/chat -Method Post -Headers @{ Authorization = $mina } -ContentType "application/json" -Body $body).response
}
```

---

## 1. Tour

| Path | Read it for |
|---|---|
| `platform/postgres/migrations/0006_memory.sql` | The tables. Find the index that allows one current fact per slot |
| `services/api/app/memory/facts.py` | Attributes, slots, importance |
| `services/api/app/memory/store.py` | `save_fact` (how one fact ends another), `recall_facts` (the score) |
| `services/api/app/memory/consolidate.py` | When a conversation counts as finished |
| `services/api/app/memory/recall.py` | What the model is told, and the allergy rule |
| `services/api/app/tools/memory.py` | `remember`; notice it has no user argument |
| `docs/architecture.md` | DR-35 to DR-37, DR-45 |

Then answer: which slot do "likes kimchi" and "dislikes kimchi" share, and why?

---

## 2. Operate

### 2.1 Be remembered

```powershell
chat "Hi, I'm vegan and I love anything spicy. What do you suggest?" "visit-1"
Invoke-RestMethod localhost:8000/memory/me -Headers @{ Authorization = $mina }
```

The second command may already show a fact, saved by `remember`. Or it shows nothing: the
chat model doesn't always call it. Wait a little over two minutes, watch terminal 2, and
run the second command again. Now the worker has read the conversation.

### 2.2 Change your mind

```powershell
chat "I've started eating eggs and dairy again, so I'm vegetarian now." "visit-2"
```

After the worker has run, look at the table itself:

```powershell
docker compose exec postgres psql -U banchan -d banchan -c "SELECT attribute, value, valid_from::date, valid_to::date, recorded_at::time(0), superseded_at::time(0) FROM memory_facts WHERE user_id='mina' ORDER BY recorded_at"
```

"Vegan" appears twice. One row says what we believed at first (no end date). It was
superseded by a row that says when it ended. Nothing was overwritten.

### 2.3 An allergy is never used silently

```powershell
chat "I'm allergic to sesame, please remember that." "visit-3"
chat "What should I have for lunch?" "visit-4"
```

In the second answer the agent must *ask* whether the allergy is still right before it
recommends anything.

### 2.4 Be forgotten

```powershell
Invoke-RestMethod localhost:8000/memory/me -Method Delete -Headers @{ Authorization = $mina }
```

Then look at `SELECT * FROM memory_erasures`. There's a hash and a time, no name.

### 2.5 Teach the copilot

```powershell
uv run python -m app.copilot "From now on, always give revenue without pennies."
uv run python -m app.copilot "What did Hayes take on Friday 4 December?"
```

The second run is a new thread. It knows because the instruction is in `procedures`.

---

## 3. Test by hand

1. `uv run pytest tests/test_memory.py tests/integration/test_memory_store.py -v`
2. Read `experiments/memory/results.md`. Our own memory did **not** win the long test.
   Write down, in one sentence, why we keep it anyway.
3. `uv run python -m evals.memory.run` repeats the short test (about 60k tokens of the
   gpt-oss-20b quota).

---

## 4. Break it

1. **Two truths.** In psql, as the owner, insert a second current `diet` for a guest who
   has one. Which index stops you?
2. **Lose the worker.** Stop terminal 2, chat, and start it again after three minutes.
   Nothing is lost. Where was the conversation in the meantime?
3. **Come back from the dead.** Erase yourself, then reset the worker's offsets to the
   start of the topic (stop it first):
   `docker compose exec kafka /opt/kafka/bin/kafka-consumer-groups.sh --bootstrap-server localhost:9092 --group memory-consolidator --topic conversation.turns.v1 --reset-offsets --to-earliest --execute`.
   Start it. Do your facts return? Find the line that prevents it.
   (If the group name differs, list them with `--list`.)

---

## 5. Check yourself

1. What is a slot, and what would go wrong without it?
2. What question does `valid_from` answer that `recorded_at` can't?
3. Why are allergies left out of the ranking?
4. Why must the agent confirm a remembered allergy rather than just apply it?
5. Why two ways to write memories?
6. Why store a hash when a guest asks to be forgotten?
7. When is it better to put the whole history in the prompt?

<details>
<summary>Answers</summary>

1. A group of facts that can't all be true. Without it "vegan" and "vegetarian" both come
   back, and the model picks one.
2. When it was true in the world. `recorded_at` says when we learned it, which is often
   later.
3. A ranking can leave them out when a question doesn't resemble them. "What's for lunch?"
   isn't similar to "allergic to sesame".
4. It may be out of date or incomplete. Filtering silently would also let the guest think
   we had checked everything.
5. In the chat is immediate but unreliable: 8 of 15 facts. The worker is late but
   thorough: 14 of 15.
6. Kafka still holds the messages for up to a day. Without the list, a replay would
   restore them. The hash lets us recognise the person without keeping their name.
7. While it's short. At about 640 tokens it was the most accurate choice in our test. It
   stops being sensible when the history grows without limit, or when you need to delete
   or date facts.

</details>

---

## 6. Interview pack

**Three-sentence version.**
> I built long-term memory for a restaurant assistant as typed facts in Postgres with two
> time axes, so it knows both what was true and what we believed at the time. Facts are
> written during the chat and by a Kafka worker afterwards, and guests can see or erase
> everything. I tested it against plain retrieval and full history, and at small sizes
> full history was more accurate, so I can say exactly what the extra machinery is for.

**Likely follow-ups.**
- *"Why not just a vector store?"* It returns old and new versions of a fact together. Ours
  ends the old one.
- *"What surprised you?"* The chat model saved a daughter's milk allergy as the guest's
  own. And the "not confirmed today" warning made one model deny knowing the allergy.
- *"What haven't you done?"* Standard benchmarks (LongMemEval, LoCoMo), or a comparison with
  a memory library.

**Numbers.** 27 questions: short histories 27 (ours), 25 (retrieval), 26 (full history);
long histories with another model 21, 24, 26. Facts caught: 8 of 15 in the chat, 14 of 15
by the worker. In-chat save: 0.8 s extra.
