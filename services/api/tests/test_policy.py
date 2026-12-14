"""Every tool call passes the policy and leaves an audit entry."""

from __future__ import annotations

import json

import pytest
from langchain_core.messages import AIMessage
from langgraph.graph import START, MessagesState, StateGraph
from stream.contracts import AUDIT

from app.agent.graph import TOOL_UNAVAILABLE_MESSAGE, handle_tool_error
from app.security import audit
from app.security.guard import guarded_tool_node
from app.security.policy import refusal
from app.security.principal import Principal, acting_as
from app.tools import registry

ORDER = {"branch": "Hayes", "ingredient": "eggs"}


@pytest.fixture
def log(monkeypatch) -> list[dict]:
    entries: list[dict] = []
    monkeypatch.setattr(audit, "record", entries.append)
    monkeypatch.setattr(audit, "record_before_write", entries.append)
    return entries


async def call(tool: str, args: dict, agent: str = "manager") -> str:
    """Run one tool call through the guarded node, as an agent would."""
    tools = [e.tool for e in registry()]
    graph = StateGraph(MessagesState)
    graph.add_node("tools", guarded_tool_node(tools, agent, handle_tool_error))
    graph.add_edge(START, "tools")
    asked = AIMessage("", tool_calls=[{"name": tool, "args": args, "id": "c1"}])
    result = await graph.compile().ainvoke({"messages": [asked]})
    return result["messages"][-1].content


@pytest.mark.parametrize(
    ("role", "tool", "allowed"),
    [
        ("customer", "find_dishes", True),
        ("customer", "sales_report", False),
        ("customer", "remember", False),
        ("member", "create_purchase_order", False),
        ("staff", "check_stock", True),
        ("staff", "create_purchase_order", False),
        ("manager", "create_purchase_order", True),
        ("staff", "save_procedure", False),
        ("manager", "write_todos", True),
    ],
)
def test_roles(role, tool, allowed):
    assert (refusal(role, tool, {}) is None) == allowed


@pytest.mark.parametrize("quantity", [51, 1e9, "500", float("nan")])
def test_an_agent_cannot_place_a_huge_order(quantity):
    assert "placed by a person" in refusal(
        "manager", "create_purchase_order", ORDER | {"quantity": quantity}
    )


def test_a_nonsense_quantity_is_left_for_the_schema_to_reject():
    args = ORDER | {"quantity": "lots"}
    assert refusal("manager", "create_purchase_order", args) is None


@pytest.mark.parametrize(
    ("url", "allowed"),
    [
        ("https://en.wikipedia.org/wiki/Kimchi", True),
        ("http://localhost:8083/connectors", False),
        ("http://169.254.169.254/latest/meta-data", False),
        ("http://10.0.0.8/", False),
        ("http://[::1]/", False),
        ("http://postgres.internal/", False),
        ("https://user:pass@example.com/", False),
        ("https://evil.example/?q=" + "a" * 400, False),
        ("http://[broken", False),
    ],
)
def test_which_pages_may_be_read(url, allowed):
    assert (refusal("customer", "read_webpage", {"url": url}) is None) == allowed


async def test_the_callers_role_beats_the_agents(log):
    """A manager's agent handed to a guest by mistake still can't report sales."""
    with acting_as(Principal("banchan", "mina", "member")):
        answer = await call("sales_report", {}, agent="manager")
    assert answer == "Not allowed: role 'member' may not use sales_report."
    assert [(e["actor"], e["outcome"]) for e in log] == [("mina", "denied")]


async def test_a_write_is_logged_before_and_after(log, monkeypatch):
    from app.tools.memory import RememberTool

    async def saved(self, **kwargs):
        return "Saved."

    monkeypatch.setattr(RememberTool, "_arun", saved)
    args = {
        "attribute": "allergy",
        "value": "sesame",
        "statement": "Allergic to sesame.",
        "ended": False,
    }
    await call("remember", args, agent="member")
    assert [e["outcome"] for e in log] == ["attempt", "ok"]
    assert "sesame" not in str(log)  # health data stays out of the audit log


async def test_a_write_that_cannot_be_audited_does_not_happen(monkeypatch):
    from app.tools.inventory import CreatePurchaseOrderTool

    def down(event):
        raise ConnectionError("no broker")

    async def ordered(self, **kwargs):
        raise AssertionError("the order was placed")

    monkeypatch.setattr(audit, "record_before_write", down)
    monkeypatch.setattr(CreatePurchaseOrderTool, "_arun", ordered)
    answer = await call("create_purchase_order", ORDER | {"quantity": 5})
    assert answer == TOOL_UNAVAILABLE_MESSAGE


def test_an_entry_fits_its_contract():
    event = audit.entry("customer", "find_dishes", {"query": "x" * 900}, "ok")
    assert len(event["arguments"]) == audit.MAX_ARGUMENTS
    fields = {f["name"] for f in json.loads(AUDIT.schema)["fields"]}
    assert set(event) == fields
