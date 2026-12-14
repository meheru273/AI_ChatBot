"""Entry point for LangGraph Studio (`langgraph dev`, configured in langgraph.json).

Studio loads the graph without running FastAPI, so the startup work the API
does in its lifespan (connecting to Mongo, loading the vector index) has to
happen here instead. Otherwise every tool call would fail with "MongoDB is not
initialised".
"""

from __future__ import annotations

from langgraph.graph.state import CompiledStateGraph

from app.agent.graph import build_agent_graph
from app.copilot.agent import build_copilot
from app.db.mongo import init_mongo
from app.rag.retrievers import get_retriever


async def make_graph() -> CompiledStateGraph:
    await init_mongo()
    get_retriever()
    return build_agent_graph()


async def make_manager_graph() -> CompiledStateGraph:
    """The manager copilot (phase 4: a plain tool loop with tool discovery)."""
    await init_mongo()
    get_retriever()
    return build_agent_graph("manager")


async def make_copilot_graph() -> CompiledStateGraph:
    """The manager copilot on the phase 5 harness. Studio supplies its own
    checkpointer, so none is passed here."""
    await init_mongo()
    get_retriever()
    return build_copilot()
