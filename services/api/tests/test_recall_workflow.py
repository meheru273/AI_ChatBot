"""The recall workflow's guarantees, with models, databases and Kafka faked."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime

import pytest
from langgraph.checkpoint.memory import InMemorySaver
from pydantic import ValidationError

from app.workflows.actions import Action
from app.workflows.recall import execute, graph, matching, runner
from app.workflows.recall.matching import Match, answer_schema, shortlist
from app.workflows.recall.verify import Review

EGG_ALERT = {
    "alert_id": "FSA-FAFA-03-2026",
    "modified": "2026-10-11T09:42:12+00:00",
    "title": "Shell eggs from Yasensvit Ltd, stamped with the code 3UA1012066",
    "products": ["Raw shell-on eggs - Product Code 3UA1012066"],
    "risk_statement": "Possible presence of Salmonella.",
    "url": "https://example.test/alert",
}
PRODUCTS = {
    "eggs": "Shell eggs, imported, producer Yasensvit Ltd, egg stamp 3UA1012066",
    "sesame-oil": "Golden Mill Toasted Sesame Oil 1 l",
}


def test_the_shortlist_drops_products_that_share_nothing_telling():
    assert list(shortlist(EGG_ALERT, PRODUCTS)) == ["eggs"]
    tofu = {**EGG_ALERT, "title": "Tofu King recalls Paper Tofu", "products": ["Tofu"]}
    assert shortlist(tofu, PRODUCTS) == {}


def test_the_model_cannot_answer_with_anything_but_a_candidate_id():
    schema = answer_schema(["eggs", "chilli-powder"])
    schema(matches=[{"ingredient_id": "chilli-powder", "reason": "Same brand."}])
    with pytest.raises(ValidationError):
        schema(matches=[{"ingredient_id": "Heera Chilli Powder", "reason": "x"}])


class World:
    """A menu, an approval queue and a log of published events."""

    def __init__(self) -> None:
        self.on_sale = {"Bibimbap", "Gimbap"}
        self.action: Action | None = None
        self.events: list[str] = []
        self.model_calls = 0
        self.broken_dish: str | None = None

    def decide(self, status: str) -> None:
        self.action = self.action.model_copy(
            update={"status": status, "decided_by": "sana"}
        )


@pytest.fixture
def world(monkeypatch) -> World:
    w = World()

    async def match(alert):
        w.model_calls += 1
        return [Match(ingredient_id="eggs", reason="Same producer code.")]

    async def review(*args):
        return Review(sound=True, concerns=["Check the stamp on each egg."])

    async def on_sale(dishes):
        return sorted(set(dishes) & w.on_sale)

    async def missing(ids, dishes):
        return ["Haemul Pajeon"]

    async def set_available(dish, available):
        if dish == w.broken_dish and not available:
            raise ConnectionError("mongo went away")
        (w.on_sale.add if available else w.on_sale.discard)(dish)

    def propose(key, thread_id, kind, summary, payload):
        w.action = Action(
            id=uuid.uuid4(),
            thread_id=thread_id,
            kind=kind,
            summary=summary,
            payload=payload,
            status="pending",
            created_at=datetime.now(UTC),
            decided_by=None,
            decided_at=None,
            note=None,
            finished_at=None,
        )
        return w.action.id

    def finish(action_id, status):
        w.action = w.action.model_copy(
            update={"status": status, "finished_at": datetime.now(UTC)}
        )

    def unfinished(kind):
        a = w.action
        waiting = a and a.status in ("approved", "rejected") and not a.finished_at
        return [a] if waiting else []

    monkeypatch.setattr(graph.matching, "match", match)
    monkeypatch.setattr(graph.matching, "stocked_products", lambda: PRODUCTS)
    monkeypatch.setattr(graph.verify, "review", review)
    monkeypatch.setattr(graph.impact, "dishes_using", lambda ids: ["Bibimbap", "Gimbap"])
    monkeypatch.setattr(graph.impact, "stock_held", lambda ids: ["Hayes: 4 trays"])
    monkeypatch.setattr(graph.impact, "on_sale", on_sale)
    monkeypatch.setattr(graph.impact, "missing_from_recipes", missing)
    monkeypatch.setattr(execute, "set_available", set_available)
    monkeypatch.setattr(graph, "propose", propose)
    monkeypatch.setattr(graph, "finish", finish)
    monkeypatch.setattr(graph, "get_action", lambda _id: w.action)
    monkeypatch.setattr(
        graph, "publish_action", lambda a, status, actor: w.events.append((status, actor))
    )
    monkeypatch.setattr(runner, "decided_unfinished", unfinished)
    return w


@pytest.fixture
def recall():
    return graph.build_recall_graph(InMemorySaver())


async def test_nothing_changes_until_a_person_approves(world, recall):
    assert "waiting for approval" in await runner.handle_alert(recall, EGG_ALERT)
    await runner.resume_decided(recall)
    assert world.on_sale == {"Bibimbap", "Gimbap"} and world.events == []

    world.decide("approved")
    await runner.resume_decided(recall)
    assert world.on_sale == set()
    assert world.events == [("executed", "sana")]
    assert world.action.status == "executed"


async def test_a_rejection_is_recorded_and_changes_nothing(world, recall):
    await runner.handle_alert(recall, EGG_ALERT)
    world.decide("rejected")
    await runner.resume_decided(recall)
    assert world.on_sale == {"Bibimbap", "Gimbap"}
    assert world.events == [("rejected", "sana")]


async def test_a_failure_half_way_puts_every_dish_back(world, recall):
    await runner.handle_alert(recall, EGG_ALERT)
    world.broken_dish = "Gimbap"  # the second of the two
    world.decide("approved")
    await runner.resume_decided(recall)
    assert world.on_sale == {"Bibimbap", "Gimbap"}
    assert world.action.status == "failed"


async def test_a_redelivered_alert_does_not_start_a_second_run(world, recall):
    await runner.handle_alert(recall, EGG_ALERT)
    assert await runner.handle_alert(recall, EGG_ALERT) == "already waiting for approval"
    assert world.model_calls == 1


async def test_resuming_without_a_recorded_decision_does_nothing(world, recall):
    """Even code that resumes the thread directly can't bypass the approval."""
    from langgraph.types import Command

    await runner.handle_alert(recall, EGG_ALERT)
    config = {"configurable": {"thread_id": world.action.thread_id}}
    with pytest.raises(RuntimeError, match="not decided"):
        await recall.ainvoke(Command(resume="approved"), config)
    assert world.on_sale == {"Bibimbap", "Gimbap"}


async def test_the_manager_sees_what_will_happen_and_what_to_check(world, recall):
    await runner.handle_alert(recall, EGG_ALERT)
    text = world.action.summary
    assert "taken off sale at all branches: Bibimbap, Gimbap." in text
    assert "Haemul Pajeon declares this allergen" in text
    assert "Check the stamp on each egg." in text


async def test_an_irrelevant_alert_ends_without_an_action(world, recall, monkeypatch):
    async def nothing(alert):
        return []

    monkeypatch.setattr(matching, "match", nothing)
    assert await runner.handle_alert(recall, EGG_ALERT) == "not relevant"
    assert world.action is None
