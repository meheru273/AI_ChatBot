"""Bi-temporal facts, consolidation and erasure against real Postgres."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta

import pytest

from app.db.postgres import transaction
from app.memory import consolidate as consolidation
from app.memory import store
from app.memory.extraction import Extraction
from app.memory.facts import Fact
from app.tenancy import as_tenant

pytestmark = pytest.mark.integration

DAY1 = datetime(2026, 11, 1, 12, tzinfo=UTC)
DAY5 = DAY1 + timedelta(days=4)
DAY9 = DAY1 + timedelta(days=8)
VECTOR = [1.0] + [0.0] * 1023


def fact(attribute: str, value: str, ended: bool = False) -> Fact:
    return Fact(
        attribute=attribute, value=value, statement=f"{attribute}: {value}", ended=ended
    )


def save(user: str, item: Fact, at: datetime) -> str:
    with transaction() as conn:
        return store.save_fact(conn, user, item, VECTOR, at, "hot_path")


def true_at(user: str, at: datetime, believed_at: datetime | None = None) -> list[str]:
    with transaction() as conn:
        facts = store.facts_at(conn, user, at, believed_at)
    return [f.value for f in facts]


def test_a_changed_mind_closes_the_old_fact_and_keeps_it(user):
    assert save(user, fact("diet", "vegan"), DAY1) == "new"
    with transaction() as conn:
        before_change = conn.execute("SELECT now()").fetchone()[0]
    assert save(user, fact("diet", "vegetarian"), DAY5) == "updated"

    assert true_at(user, DAY9) == ["vegetarian"]
    assert true_at(user, DAY1) == ["vegan"]  # what was true then
    # What we *believed* before hearing of the change: still vegan on day 9.
    assert true_at(user, DAY9, believed_at=before_change) == ["vegan"]


def test_an_old_statement_arriving_late_does_not_overwrite_the_new_one(user):
    save(user, fact("diet", "vegetarian"), DAY5)
    assert save(user, fact("diet", "vegan"), DAY1) == "historical"
    assert true_at(user, DAY9) == ["vegetarian"]
    assert true_at(user, DAY1) == ["vegan"]


def test_restating_a_fact_changes_nothing(user):
    save(user, fact("allergy", "sesame"), DAY1)
    assert save(user, fact("allergy", "Sesame"), DAY5) == "unchanged"


def test_ending_an_allergy_needs_the_same_allergy(user):
    save(user, fact("allergy", "sesame"), DAY1)
    assert save(user, fact("allergy", "milk", ended=True), DAY5) == "unchanged"
    assert save(user, fact("allergy", "sesame", ended=True), DAY5) == "ended"
    assert true_at(user, DAY9) == []


def test_allergies_are_recalled_whatever_the_question(user):
    save(user, fact("allergy", "sesame"), DAY1)
    opposite = [-1.0] + [0.0] * 1023
    for n in range(8):
        save(user, fact("likes", f"dish {n}"), DAY9)
    with transaction() as conn:
        facts = store.recall_facts(conn, user, opposite, DAY9, k=2)
    assert facts[0].value == "sesame" and len(facts) == 3


def test_another_tenant_sees_none_of_it(user):
    save(user, fact("allergy", "sesame"), DAY1)
    with as_tenant("seoulbird"):
        assert true_at(user, DAY9) == []


# ---- The consolidator, with the model and the embedder faked ----


@pytest.fixture
def extraction(monkeypatch, fake_provider):
    """Counts model calls, and always extracts the same allergy."""
    calls = []

    async def fake(turns, date, known, earlier):
        calls.append(turns)
        return Extraction(
            facts=[fact("allergy", "sesame")], summary="Asked about sesame.", importance=8
        )

    fake_provider.set_dimension(1024)
    monkeypatch.setattr(consolidation, "extract", fake)
    monkeypatch.setattr(consolidation, "get_embedding_provider", lambda: fake_provider)
    return calls


def exchange(user: str, at: datetime) -> list[dict]:
    base = {"user_id": user, "thread_id": f"thread-{user}", "created_at": at}
    return [
        {**base, "turn_id": uuid.uuid4(), "role": role, "content": "hi"}
        for role in ("user", "assistant")
    ]


async def test_redelivered_turns_are_stored_and_consolidated_once(user, extraction):
    turns = exchange(user, DAY1)
    thread = turns[0]["thread_id"]
    assert consolidation.store_turns(turns) == 2
    assert consolidation.store_turns(turns) == 0

    assert thread in consolidation.due_threads(DAY5)
    assert await consolidation.consolidate(thread) == {"new": 1}
    assert thread not in consolidation.due_threads(DAY5)
    assert await consolidation.consolidate(thread) == {}
    assert len(extraction) == 1


def test_a_conversation_still_going_is_not_due(user, extraction):
    turns = exchange(user, DAY1)
    consolidation.store_turns(turns)
    assert turns[0]["thread_id"] not in consolidation.due_threads(
        DAY1 + timedelta(seconds=30)
    )


async def test_erasure_removes_everything_and_blocks_late_turns(user, extraction):
    turns = exchange(user, DAY1)
    consolidation.store_turns(turns)
    await consolidation.consolidate(turns[0]["thread_id"])

    with transaction() as conn:
        assert store.erase_user(conn, user) == 4  # 1 fact, 1 episode, 2 turns

    assert true_at(user, DAY9) == []
    assert consolidation.store_turns(turns) == 0  # replayed from Kafka: refused


async def test_erasure_during_the_model_call_wins(user, extraction, monkeypatch):
    turns = exchange(user, DAY1)
    consolidation.store_turns(turns)
    inner = consolidation.extract

    async def erased_meanwhile(*args):
        with transaction() as conn:
            store.erase_user(conn, user)
        return await inner(*args)

    monkeypatch.setattr(consolidation, "extract", erased_meanwhile)
    assert await consolidation.consolidate(turns[0]["thread_id"]) == {}
    assert true_at(user, DAY9) == []
