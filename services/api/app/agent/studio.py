"""Entry point for LangGraph Studio (`langgraph dev`, configured in langgraph.json).

Studio loads the graph without running FastAPI, so the startup work the API
does in its lifespan (connecting to Mongo, loading the vector index) has to
happen here instead. Otherwise every tool call would fail with "MongoDB is not
initialised".
"""

from __future__ import annotations

from langgraph.graph.state import CompiledStateGraph

from app.agent.graph import build_agent_graph
from app.db.mongo import init_mongo
from app.rag.ingest import get_vector_store


async def make_graph() -> CompiledStateGraph:
    await init_mongo()
    get_vector_store()
    return build_agent_graph()
