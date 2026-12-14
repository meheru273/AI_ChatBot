# Lab — Phase 3: Retrieval v2

**Time:** about 2 hours. **You need:** the phase 2 stack with a populated `chunks`
table, `JINA_API_KEY` in `.env`, and PowerShell at the repo root.

**What phase 3 built:**
- the knowledge tool now searches the **pgvector** index through a swappable
  **retriever**: dense, keyword, hybrid (RRF), or hybrid plus a **cross-encoder
  reranker**;
- a **labelled question set** (73 questions) with recall@k and MRR, and a tool that
  checks the labels themselves;
- two experiments, one on **retrievers** and one on **chunking**;
- a **CI gate** that scores the real SQL retrievers on a frozen index, with no API
  key.

The headline: hybrid + rerank has a relevant chunk in the top 4 for **73 of 73**
questions. FAISS manages 63, dense 70, keyword 63, hybrid 71.

---

## 0. Setup (5 minutes)

Only Postgres is needed for retrieval. If the chunks are already there from phase 2,
the core profile is enough:

```powershell
docker compose --profile core up -d
docker compose exec postgres psql -U banchan -d banchan -c "SELECT doc_type, count(*) FROM chunks GROUP BY 1"
```

You should see knowledge 40, menu_item 20, restaurant 1, supplier_doc 7. If the table
is empty, run phase 2's setup first.

---

## 1. Tour

| Path | What it is |
|---|---|
| `services/api/app/rag/retrievers/base.py` | The `Retriever` protocol: one method, `search(query, k, doc_type)` |
| `.../retrievers/pg.py` | Dense (HNSW cosine) and keyword (`tsvector`, OR-ed terms). Both run inside `tenant_tx`, so RLS scopes every search. |
| `.../retrievers/hybrid.py` | Reciprocal rank fusion, 15 lines |
| `.../retrievers/rerank.py` | Jina cross-encoder over the top 20; falls back to the hybrid order if the API fails |
| `.../retrievers/__init__.py` | `build_retriever(name)`, chosen by `RETRIEVER` in `.env` |
| `services/api/evals/retrieval/` | `questions.jsonl`, `dataset.py` (what counts as relevant), `metrics.py`, `run.py`, `check_labels.py`, `freeze.py` |
| `services/api/evals/retrieval/fixture/` | Frozen chunks and question embeddings, for CI |
| `services/api/tests/integration/test_retrieval_quality.py` | The quality gate |
| `experiments/retrieval/`, `experiments/chunking/` | The two experiments and their write-ups |
| `docs/architecture.md` | DR-25 (retrievers), DR-26 (labels and the gate), DR-27 (chunking) |

Read `hybrid.py` first; it's the shortest. Then answer this: why does `rrf` key chunks
by id and not by score?

---

## 2. Operate

### 2.1 Run the evaluation

```powershell
cd services/api
uv run python -m evals.retrieval.check_labels
uv run python -m evals.retrieval.run
```

`check_labels` should print `0 broken labels over 68 chunks`. `run` takes about five
minutes; most of that is one Jina call per question per retriever. Compare your table
with `experiments/retrieval/results.md`. The numbers should match to within a question:
HNSW is approximate, and the reranker isn't perfectly deterministic.

To run just the cheap one: `uv run python -m evals.retrieval.run keyword` (4 ms per
question, no API calls).

### 2.2 Read the misses

Below the table, `run` lists each retriever's misses at k=4. Put the dense and keyword
lists side by side:
- keyword misses *paraphrases*: "rewards card" when the FAQ says "loyalty scheme";
- dense misses a *rare exact word*: "saeujeot".

Different failures are why fusion helps. Find one question that hybrid gets right but
dense alone misses.

### 2.3 Keyword search in SQL

```sql
-- docker compose exec postgres psql -U banchan -d banchan
SELECT plainto_tsquery('english', 'Is there somewhere to park the car?');
--  'somewher' & 'park' & 'car'

SELECT count(*) FROM chunks
WHERE search @@ plainto_tsquery('english', 'Is there somewhere to park the car?');
--  0      every word required: nothing matches

SELECT id, round(ts_rank_cd(search, q)::numeric, 3)
FROM chunks,
     to_tsquery('english', replace(plainto_tsquery('english',
        'Is there somewhere to park the car?')::text, '&', '|')) q
WHERE search @@ q ORDER BY 2 DESC LIMIT 3;
```

The OR-ed query finds 4 chunks. Two of the top three are **supplier spec sheets**.
Why? Look at their text: the supplier's address is "Unit 4 Park Royal". Keyword
search matches words, not meaning. That's its weakness, and also why it never misses
an exact product code.

### 2.4 Switch the retriever

Set `RETRIEVER=keyword` in `.env`, start the API (`uv run uvicorn app.main:app`), and
open <http://localhost:8000/health>: `"retriever": "keyword"`. Ask the chat UI or
Studio "Do you have a rewards card?". Then set `RETRIEVER=hybrid_rerank`, restart, and
ask again. Watch the tool output in LangSmith or the server log: the chunks the agent
was given are different.

---

## 3. Test by hand

1. **The gate.** `uv run pytest tests/integration/test_retrieval_quality.py -v`. Five
   tests: the fixture matches the question set, three recall floors, and "hybrid beats
   both". About 20 s, with no API calls.
2. **The fallback.** In `rerank.py`, temporarily change `RERANK_URL` to
   `https://api.jina.ai/v1/nope`, then run
   `uv run python -m evals.retrieval.run hybrid_rerank`. Every question logs `Rerank
   failed, serving first-stage order`, and the scores come out as plain hybrid's. A
   reranker outage costs quality, not availability. Put the URL back.
   (`tests/test_retrievers.py` checks the same thing without a network.)
3. **Re-freeze.** `uv run python -m evals.retrieval.freeze` rewrites the two fixture
   files. `git diff --stat` shows whether anything changed; it should only change when
   the corpus or the questions do.

---

## 4. Break it

1. **AND the keyword terms.** In `pg.py`, change `'&', '|'` to `'&', '&'` (back to
   `plainto_tsquery`'s meaning) and run the gate. `keyword` fails its floor, and the
   assertion lists the questions that went missing. Note what *didn't* fail: hybrid
   still passes, because dense carries it. A component can get much worse without the
   system's score showing it, which is why the gate scores each retriever, not only
   the default. Revert.
2. **Break a label.** Add a line to `questions.jsonl` whose phrase doesn't appear
   anywhere, e.g. `{"q": "Do you sell gift cards?", "relevant": [["Frequently Asked
   Questions", "gift vouchers available"]]}`. Run `check_labels`: it names it. Without
   that check, it would show as a miss for every retriever, which looks exactly like a
   retrieval problem. (The first real run had six of these: phrases wrapped across a
   line in the markdown.) Remove the line.
3. **Fuse scores instead of ranks.** In `hybrid.py`'s `rrf`, replace
   `1.0 / (RRF_K + rank)` with `hit.score` and run the gate. It **stays green**. On
   this corpus, adding raw scores still rewards chunks that appear in both lists, so
   it happens to work. But cosine similarities are several times larger than
   `ts_rank_cd` values, so the weighting between the two sides is an accident of two
   unrelated scales. A new embedding model or a longer document would shift it
   silently. This is a limit of any eval gate: it catches regressions in *these*
   numbers, not every design flaw. RRF is chosen on argument (DR-25), not because the
   gate demands it. Revert.
4. **Chunk too big.** Read `experiments/chunking/results.md`, then predict before you
   look: what happens to recall@1 at 1000 characters, and why?

---

## 5. Check yourself

1. What's the difference between a bi-encoder and a cross-encoder, and why use both?
2. Why does RRF use ranks rather than scores?
3. Why are the labels `(source, phrase)` rather than chunk ids?
4. recall@4 here is a hit rate. Why not "share of relevant chunks retrieved"?
5. Why OR the keyword terms, and why is `ts_rank_cd` not BM25?
6. The CI gate doesn't include the reranker. Why, and what covers it instead?
7. Two chunkers beat the current one by a question. Why didn't we switch?
8. Late chunking did worse here. Explain the mechanism.
9. Dense latency is 700 ms but the HNSW search takes a few ms. Where does the rest go,
   and how would you cut it?
10. With 73 questions, how big a difference between two retrievers would you believe?

<details>
<summary>Answers</summary>

1. A bi-encoder embeds query and document separately, so documents can be embedded
   ahead of time and indexed: fast, but the two texts never "see" each other. A
   cross-encoder reads the pair together: much more accurate, but it has to run once
   per pair at query time, so it can only afford a short candidate list. Retrieve
   broadly with the first, reorder precisely with the second.
2. Cosine similarity and `ts_rank_cd` are on unrelated scales, and their spread changes
   from query to query. Ranks have no scale to calibrate. K=60 dampens the gap between
   rank 1 and rank 2, so a chunk that's decent in both lists beats one that's top in
   one list and absent from the other.
3. Chunk ids change whenever the chunker changes. With id labels, the chunking
   experiment would need relabelling for every variant, and the variants couldn't be
   compared on equal terms.
4. How many chunks contain a phrase depends on chunk size and overlap: a 250-character
   chunker with overlap repeats phrases more often. The agent needs *an* answer in what
   it reads, so "at least one relevant chunk in the top k" is both fair across
   chunkers and closer to what matters.
5. ANDing every word means a conversational question ("is there somewhere to park the
   car") matches nothing. OR plus ranking rewards chunks that match more terms.
   `ts_rank_cd` scores term frequency and proximity, but has no corpus-wide IDF and
   doesn't saturate repeated terms, which are BM25's two main ideas. ParadeDB's
   `pg_search` brings real BM25 into Postgres.
6. It needs a live, paid-for API call, and CI has no key and shouldn't depend on a
   third party's uptime. The reranker is covered by the local eval (`run.py`) and by
   its fallback path, which is plain code.
7. One question in 57 is noise (0.0175). Switching would mean re-indexing and changing
   two ingest paths for a gain the data can't distinguish from chance.
8. Late chunking embeds the whole document, then pools token vectors per chunk, so
   every chunk vector carries document context. These documents are short and
   single-themed, so that context makes a document's chunks look alike. That helps
   choose the document and hurts choosing the chunk within it.
9. In the embedding API call: a network round trip to Jina, about 650 ms. To cut it:
   cache query embeddings (repeated questions are common), embed locally on a GPU box,
   or run the keyword search and the embedding call in parallel.
10. One question is 1.4 points. A gap of one or two questions could easily flip on a
    rephrased set. I'd want around 5 points, a consistent direction across metrics,
    and misses that make sense when read, before believing a difference. That's how
    the retriever choice was made (hybrid+rerank wins on every metric and fixes
    specific, explainable misses), and why the chunker choice wasn't changed.

</details>

---

## 6. Interview pack

**Three-sentence version.**
> I replaced a single FAISS index with a swappable retriever over pgvector and measured
> five variants on a 73-question labelled set. Hybrid search (dense plus Postgres full
> text, fused with reciprocal rank fusion) and a cross-encoder reranker took recall@4
> from 0.86 to 1.00, because dense and keyword search fail on different questions.
> CI gates recall on a frozen index with the real SQL retrievers, so a regression in
> retrieval fails the build like any other bug.

**Likely follow-ups.**
- *"How did you label relevance?"* Source plus phrase, so labels survive a chunker
  change, and a checker that flags labels matching nothing. The first run's worst
  "misses" were label bugs, not retrieval bugs.
- *"Why not just use a bigger embedding model?"* Dense alone already reaches 0.96; its
  misses are rare exact terms, which a lexical index handles natively. A bigger model
  narrows that gap; it doesn't close it.
- *"What did the chunking experiment show?"* Size matters more than strategy, and late
  chunking hurt on short single-topic documents. Alternatives within one question of
  the baseline weren't adopted, because that's noise.
- *"Production concerns?"* Reranker latency (+460 ms) and its availability: it falls
  back to the hybrid order. At scale: real BM25 via `pg_search`, a query-embedding
  cache, and a bigger, log-derived eval set.

**Numbers.**
- recall@4: FAISS 0.86, dense 0.96, keyword 0.86, hybrid 0.97, hybrid+rerank 1.00.
- MRR@10: 0.727 to 0.893.
- Latency: keyword 4 ms, dense 0.7 s, hybrid+rerank 1.3 s.
- Frozen fixture: 268 KB. The gate takes about 20 s and needs no API key.
