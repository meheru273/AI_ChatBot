"""Build the configured retriever (RETRIEVER in .env)."""

from __future__ import annotations

from app.config import get_settings
from app.rag.retrievers.base import Retriever


def build_retriever(name: str) -> Retriever | None:
    """The named retriever, or None if it can't be built (no FAISS index)."""
    settings = get_settings()

    if name == "faiss":
        from app.rag.ingest import get_vector_store
        from app.rag.retrievers.faiss import FaissRetriever

        store = get_vector_store()
        return FaissRetriever(store) if store else None

    from app.db.postgres import get_pool
    from app.rag.embeddings import get_embedding_provider
    from app.rag.retrievers.hybrid import HybridRetriever
    from app.rag.retrievers.pg import PgDenseRetriever, PgKeywordRetriever
    from app.rag.retrievers.rerank import RerankedRetriever

    pool = get_pool()
    dense = PgDenseRetriever(pool, get_embedding_provider())
    keyword = PgKeywordRetriever(pool)
    built: dict[str, Retriever] = {"dense": dense, "keyword": keyword}
    built["hybrid"] = HybridRetriever(dense, keyword)
    if settings.jina_api_key:
        built["hybrid_rerank"] = RerankedRetriever(built["hybrid"], settings.jina_api_key)
    return built.get(name, built["hybrid"])


_retriever: Retriever | None = None


def get_retriever() -> Retriever | None:
    """The process-wide retriever, built on first use."""
    global _retriever
    if _retriever is None:
        _retriever = build_retriever(get_settings().retriever)
    return _retriever
