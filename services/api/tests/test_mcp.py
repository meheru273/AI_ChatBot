"""The MCP servers expose exactly the registry's tools, with the same contract,
over the real protocol (an in-process MCP client)."""

from __future__ import annotations

import pytest
from mcp import Client

from app.mcp.servers import DOMAINS, build_server
from app.tools import registry


def schema_of(tool) -> tuple[set[str], set[str]]:
    schema = tool.args_schema.model_json_schema()
    return set(schema["properties"]), set(schema.get("required", []))


@pytest.mark.parametrize("domain", list(DOMAINS))
async def test_each_server_exposes_its_domain_with_the_same_contract(domain):
    expected = {e.tool.name: e.tool for e in registry() if e.domain == domain}

    async with Client(build_server(domain)) as client:
        listed = (await client.list_tools()).tools

    assert {t.name for t in listed} == set(expected)
    for mcp_tool in listed:
        tool = expected[mcp_tool.name]
        assert mcp_tool.description == tool.description
        properties, required = schema_of(tool)
        assert set(mcp_tool.input_schema["properties"]) == properties
        assert set(mcp_tool.input_schema.get("required", [])) == required


def test_every_registered_domain_has_a_server():
    assert {e.domain for e in registry()} - {"skills", "memory"} == set(DOMAINS)


async def test_only_the_order_tool_is_marked_as_writing():
    async with Client(build_server("inventory")) as client:
        hints = {
            t.name: t.annotations.read_only_hint
            for t in (await client.list_tools()).tools
        }
    assert hints == {"check_stock": True, "create_purchase_order": False}


async def test_a_call_over_mcp_runs_the_tool(monkeypatch):
    class Repo:
        async def get_restaurant(self):
            return None

    monkeypatch.setattr("app.tools.menu._repo", lambda: Repo())
    async with Client(build_server("menu")) as client:
        result = await client.call_tool("get_restaurant_info", {})
    assert result.content[0].text == "No restaurant record is configured."


async def test_bad_arguments_come_back_as_a_tool_error_not_a_crash():
    async with Client(build_server("ordering-analytics")) as client:
        result = await client.call_tool("sales_report", {"start": "2026-12-04"})
    assert result.is_error
    assert "end" in result.content[0].text
