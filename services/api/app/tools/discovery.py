"""Tool search: the agent starts with a few tools and finds the rest on demand.

Every tool's schema costs prompt tokens on every model call, and a long menu of
similar tools makes routing worse. So a role binds only its core tools, plus
`find_tools`. When the agent needs something else, it describes the need;
`find_tools` returns the best matches and adds them to the state's
`loaded_tools`, and the agent node binds them from the next call on.

Matching is keyword overlap on name and description. The catalogue is small
and the descriptions are written to be found; embedding search would be the
upgrade at hundreds of tools.
"""

from __future__ import annotations

import re
from collections.abc import Callable
from typing import Annotated

from langchain_core.messages import ToolMessage
from langchain_core.tools import BaseTool, InjectedToolCallId
from langgraph.types import Command
from pydantic import BaseModel, Field

MAX_MATCHES = 3
# Filler and question words: "which" in a need must not match "which dishes"
# in a description. Found by the discovery test, which ranked sales_report
# above check_stock for "which ingredients are low in stock".
# fmt: off
_STOPWORDS = {
    "a", "an", "the", "to", "of", "for", "and", "or", "in", "on", "at", "by", "my",
    "our", "we", "us", "you", "it", "is", "are", "was", "be", "do", "does", "can",
    "how", "what", "which", "who", "when", "where", "why", "any", "some", "all",
    "with", "from", "this", "that",
}
# fmt: on


def _words(text: str) -> set[str]:
    """Lowercased content words, crudely singularised ("ingredients" matches
    "ingredient")."""
    words = re.findall(r"[a-z]+", text.lower())
    return {w.removesuffix("s") for w in words if w not in _STOPWORDS}


def rank(query: str, tools: list[BaseTool]) -> list[BaseTool]:
    """Tools sharing at least one word with the query, best overlap first."""
    wanted = _words(query)
    scored = [(len(wanted & _words(f"{t.name} {t.description}")), t) for t in tools]
    return [t for score, t in sorted(scored, key=lambda s: -s[0]) if score][:MAX_MATCHES]


class FindToolsInput(BaseModel):
    need: str = Field(
        description="What you need to do, in plain words, e.g. 'stock levels at a "
        "branch' or 'sales by day'."
    )
    tool_call_id: Annotated[str, InjectedToolCallId]


class FindToolsTool(BaseTool):
    """Built per role: `catalogue` returns the tools that role may discover."""

    name: str = "find_tools"
    description: str = (
        "Find and load more tools. You start with only a few; describe what you "
        "need and the matching tools become available on your next step."
    )
    args_schema: type[BaseModel] = FindToolsInput
    catalogue: Callable[[], list[BaseTool]]

    def _run(self, need: str, tool_call_id: str) -> Command:
        matches = rank(need, self.catalogue())
        if matches:
            listed = "\n".join(f"- {t.name}: {t.description}" for t in matches)
            content = f"Loaded these tools; call them directly now:\n{listed}"
        else:
            names = ", ".join(t.name for t in self.catalogue())
            content = f"No tool matches '{need}'. Tools you can load: {names}."
        return Command(
            update={
                "loaded_tools": [t.name for t in matches],
                "messages": [ToolMessage(content, tool_call_id=tool_call_id)],
            }
        )
