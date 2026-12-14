"""Tool discovery: the manager starts with three tools and loads the rest."""

from __future__ import annotations

from langchain_core.messages import AIMessage

from app.tools import discoverable_tools
from app.tools.discovery import rank


def names(tools) -> list[str]:
    return [t.name for t in tools]


def test_rank_finds_tools_by_what_they_do():
    catalogue = discoverable_tools("manager")
    assert names(rank("sales by day for a branch", catalogue))[0] == "sales_report"
    assert (
        names(rank("which ingredients are low in stock", catalogue))[0] == "check_stock"
    )
    assert "create_purchase_order" in names(rank("draft a purchase order", catalogue))


def test_rank_returns_nothing_for_an_unrelated_need():
    assert rank("xylophone", discoverable_tools("manager")) == []


class RecordingModel:
    """Asks for sales tools, then calls one, then answers. Records the tools
    it was bound to on each call."""

    def __init__(self) -> None:
        self.bound: list[list[str]] = []
        self.calls = 0

    def bind_tools(self, tools):
        self.bound.append(names(tools))
        return self

    async def ainvoke(self, messages):
        self.calls += 1
        if self.calls == 1:
            call = {"name": "find_tools", "args": {"need": "sales by day"}, "id": "c1"}
            return AIMessage(content="", tool_calls=[call])
        return AIMessage(content="done")


async def test_a_found_tool_is_bound_from_the_next_model_call(monkeypatch):
    from app.agent import graph as graph_module

    model = RecordingModel()
    monkeypatch.setattr(graph_module, "get_llm", lambda: model)
    graph_module.build_agent_graph.cache_clear()
    try:
        result = await graph_module.build_agent_graph("manager").ainvoke({"messages": []})
    finally:
        graph_module.build_agent_graph.cache_clear()

    assert "sales_report" in result["loaded_tools"]
    assert "sales_report" not in model.bound[0]  # not on the first call...
    assert "sales_report" in model.bound[1]  # ...but on the one after find_tools
