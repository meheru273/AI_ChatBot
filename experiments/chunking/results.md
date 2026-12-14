# Chunking strategies (phase 3)

**Question.** Does a different way of cutting the knowledge base into chunks
retrieve better than the current recursive 500/50 splitter?

**Setup.**
- The corpus is the five knowledge-base markdown files.
- Every variant is embedded with jina-embeddings-v3 and scored with exact cosine search.
- Questions: the 57 labelled questions whose answers live in the knowledge base (`services/api/evals/retrieval/questions.jsonl`).
- Only the chunker changes between runs. The model, the questions and the metric stay the same.
- Labels are a source plus a phrase, so they hold whichever chunker is used.
- Run it with `uv run python experiments/chunking/run.py`, from the repo root with `PYTHONPATH=services/api`.

## Results (2026-12-07)

| chunker | chunks | mean chars | recall@1 | recall@4 | MRR@10 |
|---|---|---|---|---|---|
| fixed 500, no overlap | 29 | 447 | 0.68 | 0.86 | 0.760 |
| recursive 250/25 | 89 | 144 | 0.82 | 0.91 | 0.875 |
| **recursive 500/50 (current)** | 40 | 322 | 0.79 | 0.96 | 0.869 |
| recursive 1000/100 | 17 | 764 | 0.61 | 0.91 | 0.743 |
| markdown sections | 38 | 345 | 0.77 | 0.98 | 0.857 |
| heading-prefixed 500/50 | 49 | 293 | 0.81 | 0.98 | 0.881 |
| recursive 500/50 + late chunking | 40 | 322 | 0.60 | 0.81 | 0.694 |

With 57 questions, one question is worth 0.0175. The current splitter,
markdown sections and heading-prefixed are **one question apart** at recall@4.

## What it shows

- **Size matters more than strategy.**
  - At 1000 characters, recall@1 falls to 0.61. One vector has to stand for several topics, so it matches none of them sharply.
  - At 250 characters, the top-1 hit is the best of all (0.82). But recall@4 drops, because a small piece often loses the words that tie it to the question ("Yes, every two weeks" without the word "kimchi").
- **Fixed-size splitting is clearly worse.** It cuts mid-sentence and sometimes through the labelled phrase itself. That is a real failure, not just how the scoring works: a chunk that cuts the answer in half cannot carry it.
- **Structure-aware splitting is a small gain at best.** Markdown sections and heading prefixes each fix one miss of the current splitter. Heading-prefixing has the best MRR. The cost is nine more chunks, and it needs no LLM call (contextual retrieval would need one).
- **Late chunking was the surprise: it was clearly worse here.**
  - The documents are short, and each one covers a single theme ("Allergens", "Glossary").
  - Conditioning every chunk on the whole document pulls all of a document's chunk vectors towards the document's average.
  - That helps pick the right document, but hurts picking the right chunk within it.
  - Late chunking is built for long documents with pronouns and back-references. A 3 KB FAQ has very few of those.

## Decision

**Keep recursive 500/50.** The two variants that look better win by a single
question out of 57. That is inside the noise of a set this small, and
switching would mean re-indexing and changing two ingest paths (DR-27). We
would revisit it if the knowledge base grows into long documents with
cross-references: that is where heading prefixes and late chunking should
start to pay off. When that happens, re-run this experiment rather than
assume.
