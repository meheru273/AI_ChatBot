"""Memory rules that need no database: slots, the recall prompt, the chat wiring."""

from __future__ import annotations

from datetime import UTC, datetime

from app.api.routes import chat as chat_route
from app.memory.facts import Fact, StoredFact
from app.memory.recall import render
from tests.auth_utils import signed_in
from tests.sse_utils import collect_sse

NOW = datetime(2026, 12, 13, tzinfo=UTC)


def fact(attribute: str, value: str) -> Fact:
    return Fact(attribute=attribute, value=value, statement="x", ended=False)


def test_contradicting_facts_share_a_slot_and_compatible_ones_do_not():
    assert fact("diet", "vegan").slot == fact("diet", "Vegetarian").slot
    assert fact("likes", "kimchi").slot == fact("dislikes", " Kimchi").slot
    assert fact("allergy", "sesame").slot != fact("allergy", "milk").slot


def stored(attribute: str, value: str, valid_to: datetime | None = None) -> StoredFact:
    return StoredFact(
        attribute=attribute,
        value=value,
        statement=f"{attribute} {value}.",
        valid_from=datetime(2026, 12, 1, tzinfo=UTC),
        valid_to=valid_to,
    )


def test_a_remembered_allergy_is_rendered_as_unconfirmed():
    text = render([stored("allergy", "sesame")], [], NOW)
    assert "NOT confirmed today: sesame" in text
    assert "ask the guest to confirm" in text


def test_an_ended_allergy_is_history_not_a_current_warning():
    text = render([stored("allergy", "sesame", valid_to=NOW)], [], NOW)
    assert "NOT confirmed today" not in text
    assert "NO LONGER TRUE since 13 Dec 2026" in text


def test_a_stranger_gets_no_memory_section():
    assert render([], [], NOW) == ""


MEMBER = {
    "messages": [{"role": "user", "content": "hello"}],
    "thread_id": "t1",
}


async def test_a_member_chat_recalls_before_and_publishes_after(client, monkeypatch):
    published = []
    monkeypatch.setattr(chat_route, "recall", lambda user, query: f"notes on {user}")
    monkeypatch.setattr(chat_route, "publish_exchange", lambda *a: published.append(a))
    http, holder = client

    async with (
        http,
        http.stream(
            "POST", "/chat/stream", json=MEMBER, headers=signed_in("mina")
        ) as response,
    ):
        await collect_sse(response)

    assert holder["graph"].received_state["memory"] == "notes on mina"
    assert "mina" not in str(holder["graph"].received_config)  # it would reach LangSmith
    assert published == [("mina", "mina:t1", "hello", "Hello there!")]


async def test_a_memory_outage_does_not_fail_the_chat(client, monkeypatch):
    def down(*args):
        raise ConnectionError("no postgres")

    monkeypatch.setattr(chat_route, "recall", down)
    monkeypatch.setattr(chat_route, "publish_exchange", lambda *a: None)
    http, _ = client
    async with http:
        response = await http.post("/chat", json=MEMBER, headers=signed_in("mina"))
    assert response.json() == {"response": "Hello there!"}


async def test_an_anonymous_chat_touches_no_memory(client, monkeypatch):
    def fail(*args):
        raise AssertionError("memory used for an anonymous guest")

    monkeypatch.setattr(chat_route, "recall", fail)
    monkeypatch.setattr(chat_route, "publish_exchange", fail)
    http, _ = client
    async with http:
        response = await http.post("/chat", json=MEMBER)
    assert response.status_code == 200
