"""The MCP gateway over real HTTP: no token, no tools; and only your own."""

from __future__ import annotations

import asyncio
import json

import httpx
import pytest

from app.mcp import __main__ as gateway
from tests.auth_utils import signed_in

JSON = {"Accept": "application/json, text/event-stream"}


async def rpc(headers: dict, method: str, params: dict, domain: str) -> httpx.Response:
    """One stateless JSON-RPC request to a running gateway."""
    app = gateway.http_app()
    started, stop = asyncio.Event(), asyncio.Event()

    async def receive():
        if not started.is_set():
            return {"type": "lifespan.startup"}
        await stop.wait()
        return {"type": "lifespan.shutdown"}

    async def send(message):
        started.set()

    server = asyncio.create_task(app({"type": "lifespan"}, receive, send))
    await started.wait()
    try:
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(
            transport=transport, base_url="http://127.0.0.1:8100"
        ) as http:
            body = {"jsonrpc": "2.0", "id": 1, "method": method, "params": params}
            return await http.post(f"/{domain}/mcp", json=body, headers=JSON | headers)
    finally:
        stop.set()
        await server


@pytest.fixture(autouse=True)
def no_mongo(monkeypatch):
    async def connected():
        return None

    monkeypatch.setattr(gateway, "init_mongo", connected)


def result(response: httpx.Response) -> dict:
    assert response.status_code == 200, response.text
    data = [x[6:] for x in response.text.splitlines() if x.startswith("data: {")]
    return json.loads(data[-1] if data else response.text)["result"]


async def test_no_token_no_gateway():
    assert (await rpc({}, "tools/list", {}, "inventory")).status_code == 401


@pytest.mark.parametrize(
    ("role", "names"),
    [
        ("manager", {"check_stock", "create_purchase_order"}),
        ("staff", {"check_stock"}),
        ("member", set()),
    ],
)
async def test_each_role_is_shown_its_own_tools(role, names):
    response = await rpc(signed_in("kai", role), "tools/list", {}, "inventory")
    assert {t["name"] for t in result(response)["tools"]} == names


async def test_calling_a_hidden_tool_is_refused():
    args = {"branch": "Hayes", "ingredient": "eggs", "quantity": 5}
    params = {"name": "create_purchase_order", "arguments": args}
    response = await rpc(signed_in("kai", "staff"), "tools/call", params, "inventory")
    answer = result(response)
    assert answer["isError"]
    assert "role 'staff' may not use" in answer["content"][0]["text"]
