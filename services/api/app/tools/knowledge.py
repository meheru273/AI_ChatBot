"""Semantic retrieval tool — the RAG half of the hybrid.

Answers open-ended, explanatory and comparative questions by embedding the
query and searching dish descriptions, restaurant details, supplier specs and
the knowledge base: pgvector hybrid search by default, FAISS in v2 deploys.

Explicitly *not* the path for allergen or price questions: those go through
`find_dishes`, which reads exact structured fields. A near
miss in vector space is an acceptable outcome for "what is gochujang" and an
unacceptable one for "does this contain peanuts".
"""

from __future__ import annotations

import asyncio
import logging

from langchain_core.tools import BaseTool
from pydantic import BaseModel, Field

from app.config import get_settings
from app.rag.retrievers import get_retriever

logger = logging.getLogger(__name__)


class SearchKnowledgeInput(BaseModel):
    query: str = Field(
        description=(
            "A natural-language question, phrased as the customer asked it. "
            "Examples: 'what is the difference between japchae and gimbap', "
            "'something warm and comforting', 'how does your kimchi differ from "
            "the usual kind'."
        )
    )


class SearchKnowledgeTool(BaseTool):
    name: str = "search_knowledge"
    description: str = (
        "Semantic search over dish descriptions, restaurant details and our "
        "knowledge base (Korean food glossary, ordering and delivery policy, "
        "allergen policy, FAQ). "
        "Use for open-ended, explanatory or comparative questions, and for vague "
        "requests like 'something spicy and warming'. "
        "Do NOT use for allergen questions or exact prices (use find_dishes)."
    )
    args_schema: type[BaseModel] = SearchKnowledgeInput

    def _run(self, query: str) -> str:
        return self._search(query)

    async def _arun(self, query: str) -> str:
        # Retrieval blocks: an embedding request, Postgres queries, maybe a
        # rerank request. In a thread, it doesn't stall other conversations.
        return await asyncio.to_thread(self._search, query)

    def _search(self, query: str) -> str:
        retriever = get_retriever()
        if retriever is None:
            return (
                "The knowledge index is not built, so semantic search is "
                "unavailable. Use find_dishes or get_restaurant_info instead."
            )

        hits = retriever.search(query, k=get_settings().retrieval_top_k)
        if not hits:
            return f"Nothing in the knowledge base matches '{query}'."

        # Ranked by relevance; scores aren't shown because their scale depends
        # on the retriever (cosine, RRF, reranker) and would mislead the model.
        blocks = [
            f"[{i}] source: {hit.source}\n{hit.text}"
            for i, hit in enumerate(hits, start=1)
        ]
        return (
            f"Retrieved {len(hits)} passage(s) for '{query}':\n\n"
            + "\n\n".join(blocks)
            + "\n\nGround your answer in these passages and mention the source."
        )
