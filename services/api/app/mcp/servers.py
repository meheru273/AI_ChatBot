"""The five domain MCP servers, built from the tool registry.

Each server is one domain (menu, knowledge, ordering-analytics, inventory,
web) and exposes every tool registered under it. The tool definitions are the
registry's, so the agent and MCP clients can never drift apart.

Not exposed: `find_tools` (MCP clients list tools themselves) and
`read_skill` (skills belong to the agent's harness, phase 5). Over HTTP the
caller's token decides the tenant, and which of the tools they see and may call.
"""

from __future__ import annotations

from mcp.server.mcpserver import MCPServer
from mcp.types import Tool as MCPTool

from app.mcp.adapter import LOCAL_ROLE, add_tool
from app.security.policy import WRITES, may_use
from app.security.principal import current_principal
from app.tools import registry

DOMAINS = {
    "menu": "Banchan's menu: dishes, prices, allergens, and the restaurant's details.",
    "knowledge": "Search Banchan's knowledge base, menu passages and supplier specs.",
    "ordering-analytics": "Banchan's sales figures by day, hour, branch and dish.",
    "inventory": "Ingredient stock per branch, and drafting purchase orders.",
    "web": "Search the public web and read web pages.",
}


class RoleScopedServer(MCPServer):
    """Lists only the tools the caller may use. Listing is a courtesy; the call
    itself is checked in `guarded`, whatever the client was shown."""

    async def list_tools(self) -> list[MCPTool]:
        tools = await super().list_tools()
        principal = current_principal()
        role = principal.role if principal else LOCAL_ROLE
        return [t for t in tools if may_use(role, t.name)]


def build_server(domain: str) -> MCPServer:
    server = RoleScopedServer(f"banchan-{domain}", instructions=DOMAINS[domain])
    for entry in registry():
        if entry.domain == domain:
            add_tool(server, entry.tool, writes=entry.tool.name in WRITES)
    return server
