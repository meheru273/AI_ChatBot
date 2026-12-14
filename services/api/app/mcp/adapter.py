"""Expose a LangChain tool on an MCP server, without writing it twice.

MCPServer derives a tool's input schema from its handler's signature. So the
adapter builds a handler whose signature is the tool's own argument schema:
the same names, types, defaults and descriptions the in-process agent sees.
One definition, two interfaces: the agent binds the BaseTool directly (no
network hop on the hot path), and every MCP client gets the identical
contract over the protocol.
"""

from __future__ import annotations

import inspect
from typing import Annotated

from langchain_core.tools import BaseTool
from mcp.server.mcpserver import MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from mcp.types import ToolAnnotations

from app.security.guard import Refused, guarded

# Over stdio there is no token: whoever can start the process already has the
# database credentials. Over HTTP the token's role replaces this one.
LOCAL_ROLE = "manager"


def add_tool(server: MCPServer, tool: BaseTool, *, writes: bool = False) -> None:
    params = [
        inspect.Parameter(
            name,
            inspect.Parameter.KEYWORD_ONLY,
            annotation=Annotated[field.annotation, field],
        )
        for name, field in tool.args_schema.model_fields.items()
    ]

    async def handler(**kwargs) -> str:
        try:
            return await guarded(
                LOCAL_ROLE, tool.name, kwargs, lambda: tool.ainvoke(kwargs)
            )
        except Refused as exc:
            raise ToolError(str(exc)) from exc

    handler.__signature__ = inspect.Signature(params, return_annotation=str)
    server.add_tool(
        handler,
        name=tool.name,
        description=tool.description,
        # Hints for clients deciding what needs a human's confirmation.
        annotations=ToolAnnotations(
            read_only_hint=not writes, idempotent_hint=True, destructive_hint=False
        ),
    )
