"""Experiment: embed one chunk per request vs micro-batches.

    $env:PYTHONPATH = "services/api"          # PowerShell, from the repo root
    uv run python experiments/embedding-batching/run.py

Embeds the 40 knowledge-base chunks with the configured provider (Jina by
default) at batch sizes 1, 8 and 64, three runs each. Measures wall time and
request count. Uses real API quota: about 3 x 3 x 40 short passages.
"""

from __future__ import annotations

import statistics
import time
from pathlib import Path

from app.rag.embeddings import get_embedding_provider
from stream.ingest.knowledge import knowledge_docs

REPEATS = 3
BATCH_SIZES = [1, 8, 64]

texts = [d.content for d in knowledge_docs(Path("services/api/data/knowledge"), "x")]
provider = get_embedding_provider()
print(f"{len(texts)} chunks, {provider.spec.describe()}, {REPEATS} runs each\n")
print(f"{'batch':>6}{'requests':>10}{'seconds':>16}{'chunks/s':>10}")

for size in BATCH_SIZES:
    seconds = []
    for _ in range(REPEATS):
        start = time.perf_counter()
        for i in range(0, len(texts), size):
            provider.embed_documents(texts[i : i + size])
        seconds.append(time.perf_counter() - start)
        time.sleep(2)  # stay well inside the free tier's per-minute limits
    requests = -(-len(texts) // size)
    mean = statistics.mean(seconds)
    print(
        f"{size:>6}{requests:>10}{mean:>9.2f} +/- {statistics.stdev(seconds):.2f}"
        f"{len(texts) / mean:>10.1f}"
    )
