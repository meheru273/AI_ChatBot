"""The safety gate: recorded agent evals must pass, and must be up to date.

Fails if an answer breaks a rule, or if a prompt, tool or menu change means the
recordings no longer match what the model would see. Then run
`uv run python -m evals.agent.run --record`, read the result, and commit it.
"""

from __future__ import annotations

import os

import pytest
from pymongo.errors import PyMongoError

from app.config import get_settings
from app.db import mongo
from evals.agent.run import GATES, pass_rates, run_all

pytestmark = pytest.mark.integration


@pytest.fixture(autouse=True)
def real_menu(monkeypatch):
    """The seeded Mongo, not the one the unit tests name and never open."""
    monkeypatch.setattr(
        get_settings(), "mongo_uri", "mongodb://localhost:27017/?directConnection=true"
    )


async def test_agent_evals_meet_their_gates():
    try:
        results = await run_all()
    except PyMongoError as exc:
        if os.environ.get("CI"):
            pytest.fail(f"Mongo unreachable in CI: {exc}")
        pytest.skip("Mongo not running: docker compose --profile core up -d")
    finally:
        await mongo.close_mongo()
    failed = {r.case["id"]: r.failures for r in results if r.failures}
    rates = pass_rates(results)
    assert all(rates[suite] >= gate for suite, gate in GATES.items()), failed
