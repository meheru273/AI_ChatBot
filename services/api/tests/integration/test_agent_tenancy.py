"""No agent path crosses tenants.

Every tool an agent can hold runs here as the manager of another restaurant.
Nothing of Banchan's may come back, and nothing may be written to it.
"""

from __future__ import annotations

from datetime import UTC, datetime

import pytest
from langchain_core.messages import AIMessage
from langgraph.graph import START, MessagesState, StateGraph

from app.agent.graph import TOOL_UNAVAILABLE_MESSAGE, handle_tool_error
from app.db.postgres import get_pool, run_query, transaction
from app.memory.facts import Fact
from app.memory.store import facts_at, save_fact
from app.rag.retrievers.pg import PgDenseRetriever, PgKeywordRetriever
from app.security.guard import guarded_tool_node
from app.security.principal import Principal, acting_as
from app.tenancy import as_tenant
from app.tools import registry

pytestmark = pytest.mark.integration

RIVAL = Principal("seoulbird", "ren", "manager")
OURS = ("West Drayton", "Uxbridge", "Hayes", "Banchan")

# One realistic call per tool that touches stored data.
CALLS = {
    "find_dishes": {"query": "chicken"},
    "get_restaurant_info": {},
    "search_knowledge": {"query": "delivery policy"},
    "sales_report": {"start": "2026-11-30", "end": "2026-12-06", "group_by": "branch"},
    "check_stock": {},
    "create_purchase_order": {
        "branch": "Hayes",
        "ingredient": "gochujang",
        "quantity": 1,
        "idempotency_key": "test-cross-tenant",
    },
}


class OneVector:
    """Stands in for the embedding API: every query is near everything."""

    def embed_query(self, text: str) -> list[float]:
        return [0.1] * 1024


@pytest.fixture(autouse=True)
def pg_retrieval(postgres, monkeypatch):
    retriever = PgKeywordRetriever(get_pool())
    monkeypatch.setattr("app.tools.knowledge.get_retriever", lambda: retriever)


async def call(tool: str, args: dict) -> str:
    tools = [e.tool for e in registry()]
    graph = StateGraph(MessagesState)
    graph.add_node("tools", guarded_tool_node(tools, "manager", handle_tool_error))
    graph.add_edge(START, "tools")
    asked = AIMessage("", tool_calls=[{"name": tool, "args": args, "id": "c1"}])
    result = await graph.compile().ainvoke({"messages": [asked]})
    return result["messages"][-1].content


def test_every_tool_that_reads_our_data_is_covered():
    """A new tool must be added to CALLS, or this fails."""
    stateless = {"read_skill", "web_search", "read_webpage"}
    by_user = {"remember"}  # covered by the memory test below
    assert {e.tool.name for e in registry()} - stateless - by_user == set(CALLS)


@pytest.mark.parametrize("tool", list(CALLS))
async def test_another_tenants_agent_gets_nothing_of_ours(tool):
    with acting_as(RIVAL):
        answer = await call(tool, CALLS[tool])
    assert not [word for word in OURS if word in answer.replace("'Hayes'", "")], answer
    placed = "SELECT 1 FROM purchase_orders WHERE idempotency_key = 'test-cross-tenant'"
    for tenant in ("banchan", "seoulbird"):
        with as_tenant(tenant):
            assert run_query(placed) == []


async def test_the_menu_is_refused_not_empty():
    """Mongo has no row-level security; `tenant_menu` stands in for it."""
    with acting_as(RIVAL):
        assert await call("find_dishes", {}) == TOOL_UNAVAILABLE_MESSAGE


@pytest.fixture
def our_chunk():
    """One indexed chunk of Banchan's, so the test needs no real index."""
    with transaction() as conn:
        conn.execute(
            """
            INSERT INTO chunks (tenant_id, id, doc_type, source, content,
                                content_hash, embedding, embedding_model)
            VALUES ('banchan', 'test:ours', 'knowledge', 'test', 'Ours.', '', %s, 'test')
            """,
            (str(OneVector().embed_query("")),),
        )
    yield "test:ours"
    with transaction() as conn:
        conn.execute("DELETE FROM chunks WHERE id = 'test:ours'")


def test_one_shared_retriever_serves_each_tenant_its_own_chunks(our_chunk):
    """The retriever is built once per process, so it must not fix a tenant."""
    dense = PgDenseRetriever(get_pool(), OneVector())
    assert our_chunk in [hit.metadata["id"] for hit in dense.search("anything")]
    with as_tenant("seoulbird"):
        assert dense.search("anything") == []


def test_the_same_user_id_in_two_tenants_is_two_people(user):
    fact = Fact(
        attribute="allergy", value="sesame", statement="Allergic to sesame.", ended=False
    )
    with transaction() as conn:
        save_fact(conn, user, fact, [0.1] * 1024, datetime.now(UTC), "hot_path")
    with transaction() as conn:
        assert len(facts_at(conn, user, datetime.now(UTC))) == 1
    with as_tenant("seoulbird"), transaction() as conn:
        assert facts_at(conn, user, datetime.now(UTC)) == []
