"""Who you are comes from a signed token, and from nothing else."""

from __future__ import annotations

from datetime import timedelta

import jwt
import pytest

from app.api.routes import actions, chat
from app.config import get_settings
from app.security.principal import Principal, current_principal
from app.security.ratelimit import RateLimit
from app.security.tokens import InvalidToken, issue, verify
from app.tenancy import current_tenant
from tests.auth_utils import signed_in

MINA = Principal("banchan", "mina", "member")
HELLO = {"messages": [{"role": "user", "content": "hello"}], "thread_id": "t1"}


def test_a_token_round_trips():
    assert verify(issue(MINA)) == MINA


def forged(**changes) -> str:
    claims = jwt.decode(issue(MINA), options={"verify_signature": False})
    return jwt.encode(claims | changes, get_settings().jwt_secret, algorithm="HS256")


@pytest.mark.parametrize(
    "token",
    [
        "nonsense",
        issue(MINA, lifetime=timedelta(seconds=-1)),
        issue(MINA)[:-4] + "AAAA",  # tampered signature
        jwt.encode({"sub": "mina"}, "", algorithm="none"),
        forged(aud="another-api"),
        forged(role="owner"),
        forged(role="customer"),
    ],
)
def test_a_bad_token_is_refused(token):
    with pytest.raises(InvalidToken):
        verify(token)


async def test_a_bad_token_is_401_not_an_anonymous_chat(client):
    http, _ = client
    async with http:
        response = await http.post(
            "/chat", json=HELLO, headers={"Authorization": "Bearer nonsense"}
        )
    assert response.status_code == 401


async def test_naming_a_user_in_the_body_changes_nothing(client, monkeypatch):
    """The phase 6 hole: anyone could chat as anyone."""

    def fail(*args):
        raise AssertionError("memory used for an unverified user")

    monkeypatch.setattr(chat, "recall", fail)
    monkeypatch.setattr(chat, "publish_exchange", fail)
    http, _ = client
    async with http:
        response = await http.post("/chat", json=HELLO | {"user_id": "mina"})
    assert response.status_code == 200


@pytest.mark.parametrize(
    ("method", "path", "headers", "status"),
    [
        ("GET", "/memory/me", {}, 401),
        ("DELETE", "/memory/me", signed_in("sana", "manager"), 403),
        ("GET", "/actions", {}, 401),
        ("GET", "/actions", signed_in("mina"), 403),
        ("GET", "/actions", signed_in("kai", "staff"), 403),
    ],
)
async def test_private_routes_need_the_right_role(client, method, path, headers, status):
    http, _ = client
    async with http:
        response = await http.request(method, path, headers=headers)
    assert response.status_code == status


async def test_a_manager_acts_in_their_own_tenant(client, monkeypatch):
    seen = {}

    def list_actions(status):
        seen.update(tenant=current_tenant(), who=current_principal().user_id)
        return []

    monkeypatch.setattr(actions, "list_actions", list_actions)
    http, _ = client
    async with http:
        await http.get("/actions", headers=signed_in("ren", "manager", "seoulbird"))
    assert seen == {"tenant": "seoulbird", "who": "ren"}
    assert current_tenant() == "banchan"  # nothing left behind


async def test_a_flood_of_messages_is_slowed_per_caller(client, monkeypatch):
    monkeypatch.setattr(chat, "recall", lambda *a: "")
    monkeypatch.setattr(chat, "publish_exchange", lambda *a: None)
    http, _ = client
    async with http:
        codes = [(await http.post("/chat", json=HELLO)).status_code for _ in range(6)]
        mina = await http.post("/chat", json=HELLO, headers=signed_in("mina"))
    assert codes == [200] * 5 + [429]
    assert mina.status_code == 200


def test_an_allowance_refills_over_time():
    now = [0.0]
    limit = RateLimit(per_minute=60, burst=2, clock=lambda: now[0])
    assert [limit.take("a"), limit.take("a")] == [0, 0]
    assert limit.take("a") == pytest.approx(1)
    now[0] = 1.0
    assert limit.take("a") == 0
