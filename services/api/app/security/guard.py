"""One choke point for tool calls: policy, then audit, then the tool.

Both the agents' ToolNodes and the MCP gateway go through `guarded`, so there is
no second way to reach a tool that skips the checks.
"""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable, Sequence
from typing import Any

from langchain_core.messages import ToolMessage
from langchain_core.tools import BaseTool
from langgraph.prebuilt import ToolNode

from app.security import audit
from app.security.policy import WRITES, refusal
from app.security.principal import current_principal


class Refused(Exception):
    """The policy said no. The text is safe to show the model."""


async def guarded(
    role: str, tool: str, args: dict, run: Callable[[], Awaitable[Any]]
) -> Any:
    """Run one tool call under the caller's role.

    `role` is the agent's; a signed-in caller's own role replaces it, so the
    agent can never do more than the person it is working for.
    """
    principal = current_principal()
    role = principal.role if principal else role
    if reason := refusal(role, tool, args):
        audit.record(audit.entry(role, tool, args, "denied", reason))
        raise Refused(reason)
    if tool in WRITES:
        attempt = audit.entry(role, tool, args, "attempt")
        await asyncio.to_thread(audit.record_before_write, attempt)
    try:
        result = await run()
    except Exception as exc:
        audit.record(audit.entry(role, tool, args, "error", type(exc).__name__))
        raise
    failed = getattr(result, "status", None) == "error"
    audit.record(audit.entry(role, tool, args, "error" if failed else "ok"))
    return result


def guarded_tool_node(
    tools: Sequence[BaseTool], role: str, on_error: Callable[[Exception], str]
) -> ToolNode:
    async def wrap(request, execute):
        call = request.tool_call
        try:
            return await guarded(
                role, call["name"], call["args"], lambda: execute(request)
            )
        except Refused as exc:
            text = str(exc)
        except ConnectionError as exc:  # a write that couldn't be audited
            text = on_error(exc)
        return ToolMessage(
            text, tool_call_id=call["id"], name=call["name"], status="error"
        )

    return ToolNode(list(tools), handle_tool_errors=on_error, awrap_tool_call=wrap)
