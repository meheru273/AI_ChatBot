"""Offloading: a big tool result goes to a file; the context gets a preview.

After each round of tool calls, any result over `limit` tokens is written to
the workspace (`/tool_results/<call id>.txt`) and replaced in the messages by
its first lines and a pointer. The model can `read_file` the rest if it needs
it; most of the time the preview is enough, and the full text never costs
context again. Needs the Filesystem middleware for read_file.
"""

from __future__ import annotations

from langchain_core.messages import AIMessage, ToolMessage

from app.harness.middleware import Middleware
from app.harness.tokens import count

PREVIEW_CHARS = 600


class Offloading(Middleware):
    def __init__(self, limit: int = 1500) -> None:
        self.limit = limit

    async def after_tools(self, state: dict) -> dict | None:
        replaced, files = [], {}
        for message in reversed(state["messages"]):
            if isinstance(message, AIMessage):
                break  # only this round's results
            if not isinstance(message, ToolMessage):
                continue
            size = count(str(message.content))
            if size <= self.limit:
                continue
            path = f"/tool_results/{message.tool_call_id}.txt"
            files[path] = str(message.content)
            preview = str(message.content)[:PREVIEW_CHARS]
            replaced.append(
                ToolMessage(
                    f"{preview}\n…[{size} tokens in all; the full result is saved to "
                    f"{path}. read_file it if you need more.]",
                    tool_call_id=message.tool_call_id,
                    name=message.name,
                    id=message.id,  # same id: replaces the original in the state
                )
            )
        return {"messages": replaced, "files": files} if replaced else None
