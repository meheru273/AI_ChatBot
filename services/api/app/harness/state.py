"""What the harness keeps between steps. Everything here is checkpointed, so a
resumed thread gets its plan, files and summary back, not just its messages."""

from __future__ import annotations

import operator
from typing import Annotated

from app.agent.state import AgentState


def _merge(current: dict[str, str] | None, new: dict[str, str] | None) -> dict[str, str]:
    return {**(current or {}), **(new or {})}


class HarnessState(AgentState):
    todos: list[dict]  # the plan, replaced whole by write_todos
    files: Annotated[dict[str, str], _merge]  # the virtual filesystem: path -> text
    summary: str  # compacted history (compaction middleware)
    tokens_used: Annotated[int, operator.add]  # every model call in the thread
