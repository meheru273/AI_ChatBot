"""The approval queue against real Postgres: one proposal, one decision."""

from __future__ import annotations

import uuid

import pytest

from app.db.postgres import run_query
from app.tenancy import as_tenant
from app.workflows.actions import decide, decided_unfinished, finish, get_action, propose

pytestmark = pytest.mark.integration


@pytest.fixture
def action_id(postgres):
    key = f"test:{uuid.uuid4()}"
    first = propose(key, "banchan:test", "test", "Do it", {"dishes": []})
    assert propose(key, "banchan:test", "test", "Do it", {"dishes": []}) == first
    yield first
    run_query("DELETE FROM agent_actions WHERE id = %(id)s", {"id": first})


def test_the_first_decision_wins(action_id):
    assert decide(action_id, approved=False, by="sana", note="wrong batch")
    assert not decide(action_id, approved=True, by="omar")
    action = get_action(action_id)
    assert (action.status, action.decided_by) == ("rejected", "sana")


def test_a_decided_action_waits_for_the_worker_until_finished(action_id):
    assert decided_unfinished("test") == []
    decide(action_id, approved=True, by="sana")
    assert [a.id for a in decided_unfinished("test")] == [action_id]
    finish(action_id, "executed")
    assert decided_unfinished("test") == []


def test_another_tenant_can_neither_see_nor_decide(action_id):
    with as_tenant("seoulbird"):
        assert get_action(action_id) is None
        assert not decide(action_id, approved=True, by="intruder")
    assert get_action(action_id).status == "pending"
