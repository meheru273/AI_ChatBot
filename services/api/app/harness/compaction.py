"""Compaction: when the conversation grows past a threshold, summarise the
older part and drop it.

Before each model call, if the messages exceed `trigger` tokens, everything
except the most recent `keep` messages is summarised by a model (the cheap end
of the chain is enough) and removed from the state. The summary is shown in
the system prompt from then on, and folded into the next summary.

The cut never separates a tool call from its result: it moves back until the
kept part starts at a message that isn't a tool result, because a model API
rejects a tool result whose call is missing.
"""

from __future__ import annotations

from langchain_core.messages import (
    HumanMessage,
    RemoveMessage,
    SystemMessage,
    ToolMessage,
)

from app.harness.middleware import Middleware
from app.harness.tokens import count_messages

SUMMARISE = (
    "You are compacting an agent's working memory. Summarise the conversation "
    "below so the agent can continue its task without it. Keep every figure, "
    "name, date, tool result that matters, decision and open question. Drop "
    "pleasantries and dead ends. Under 300 words."
)


class Compaction(Middleware):
    def __init__(self, model, trigger: int = 6000, keep: int = 6) -> None:
        self.model, self.trigger, self.keep = model, trigger, keep

    def prompt(self, state: dict) -> str | None:
        summary = state.get("summary")
        return f"## Earlier in this task (compacted)\n{summary}" if summary else None

    async def before_model(self, state: dict) -> dict | None:
        messages = state["messages"]
        if count_messages(messages) <= self.trigger or len(messages) <= self.keep:
            return None
        cut = len(messages) - self.keep
        while cut > 0 and isinstance(messages[cut], ToolMessage):
            cut -= 1
        if cut == 0:
            return None
        old, previous = messages[:cut], state.get("summary") or ""
        transcript = "\n".join(
            f"{m.type}: {m.content} {getattr(m, 'tool_calls', '') or ''}" for m in old
        )
        response = await self.model.bind_tools([]).ainvoke(
            [
                SystemMessage(SUMMARISE),
                HumanMessage(
                    f"Earlier summary:\n{previous}\n\nConversation:\n{transcript}"
                ),
            ]
        )
        usage = getattr(response, "usage_metadata", None) or {}
        return {
            "summary": str(response.content),
            "messages": [RemoveMessage(id=m.id) for m in old],
            "tokens_used": usage.get("total_tokens", 0),
        }
