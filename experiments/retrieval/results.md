# Retriever comparison (phase 3)

**Question.** Which retriever should the knowledge tool use? The options are
the v2 FAISS index, pgvector dense, Postgres full-text keyword search, a
hybrid of the two, or hybrid with a cross-encoder reranker.

**Setup.**
- The labelled set has 73 questions (`services/api/evals/retrieval/questions.jsonl`), spread across:
  - knowledge-base prose;
  - menu items;
  - restaurant facts;
  - supplier spec sheets;
  - conversational phrasings ("something sweet and icy for dessert");
  - one bare product code (`HP-SOY-18`).
- The pgvector retrievers search the live `chunks` table (68 chunks, built in phase 2). FAISS searches the v2 index built by `scripts.build_index`.
- A hit is relevant if it comes from the labelled source and contains the labelled phrase (case and whitespace ignored).
- Run it with `uv run python -m evals.retrieval.run` from `services/api`.

## Results (2026-12-07)

| retriever | recall@1 | recall@4 | recall@10 | MRR@10 | mean latency |
|---|---|---|---|---|---|
| faiss (v2) | 0.62 | 0.86 | 0.89 | 0.727 | 665 ms |
| dense (pgvector HNSW) | 0.67 | 0.96 | 0.99 | 0.802 | 697 ms |
| keyword (tsvector) | 0.59 | 0.86 | 0.92 | 0.713 | 4 ms |
| hybrid (RRF) | 0.77 | 0.97 | 1.00 | 0.859 | 857 ms |
| **hybrid + rerank** | **0.79** | **1.00** | 1.00 | **0.893** | 1315 ms |

recall@k is the share of questions with a relevant chunk in the top k. The
agent reads the top 4, so recall@4 is the number that matters most.

## What it shows

- **FAISS loses mostly on coverage, not on quality.** Seven of its ten misses are supplier-spec questions. Those documents exist only in the phase-2 streaming index. This is the point of moving the index to Postgres: one index that every source feeds.
- **Dense and keyword fail on different questions.**
  - Keyword misses paraphrases: "milder" against "spice levels", "rewards card" against "loyalty scheme", "wheelchair" against "step-free access".
  - Dense misses a rare Korean term ("saeujeot", which sits in one line of the allergen page) and two FAQ answers whose chunk shares few words with the question.
  - Because the two fail in different places, fusing them works. Hybrid has two misses at k=4, against three for dense and ten for keyword.
- **Reranking fixes the last two.** It reads each candidate together with the question, which gets "sweet and icy" to patbingsu and finds the kimchi answer in the FAQ.
- **Where the time goes.**
  - Dense latency is almost all one Jina embedding call. The vector search itself takes milliseconds.
  - Keyword is 4 ms because it makes no API call at all.
  - The rerank adds one more call, about 460 ms.

## Decision

**Default to `hybrid_rerank`.**
- An agent turn already spends several seconds in the LLM, so 1.3 s of retrieval is a fair price for no misses at k=4.
- If the reranker fails, it serves the hybrid order instead (with a warning in the log), so a Jina outage costs quality, not availability.
- The Render deploy has no Postgres, so it keeps `RETRIEVER=faiss`.

**Caveats.**
- With 73 questions, one question is worth 0.014.
- The set was written by the same person who wrote the corpus, so the phrasings are kinder than real users'.
- Phase 7's evaluation work should grow this set from real conversation logs.
