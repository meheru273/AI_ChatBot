"""The harness: an agent loop with middleware hooks, compiled as a LangGraph.

    START ─▶ prepare ─▶ agent ──(tool calls?)──▶ tools ─▶ after_tools ─┐
                ▲          │ no                                         │
                │          ▼                                            │
                │         END                                           │
                └───────────────────────────────────────────────────────┘

- `prepare` runs every middleware's `before_model` (compaction lives here).
- `agent` builds the system prompt from the base prompt plus each
  middleware's section, binds the core tools plus any loaded through
  `find_tools`, and calls the model.
- `tools` runs the calls; `after_tools` runs each middleware's `after_tools`
  (offloading lives here).

**Token budget.** Every model call adds its usage to `tokens_used`. Once the
budget is spent, the next call gets no tools and an instruction to answer with
what it has, so a runaway task ends with a partial answer instead of an
exhausted rate limit. The check runs before a call, so one call can overshoot
the budget; the overshoot is bounded by a single call.
"""

from __future__ import annotations

import logging
from collections.abc import Sequence

from langchain_core.messages import SystemMessage
from langchain_core.tools import BaseTool
from langgraph.graph import START, StateGraph
from langgraph.graph.state import CompiledStateGraph
from langgraph.prebuilt import tools_condition
from langgraph.types import Checkpointer

from app.agent.graph import TOOL_CALL_RETRIES, handle_tool_error, is_tool_format_error
from app.harness.middleware import Middleware
from app.harness.state import HarnessState
from app.security.guard import guarded_tool_node

logger = logging.getLogger(__name__)

OUT_OF_BUDGET = (
    "Your token budget for this task is spent. Do not call any more tools. "
    "Answer now with what you have found, and say what you could not finish."
)


async def _merge_updates(
    middleware: Sequence[Middleware], hook: str, state: dict
) -> dict:
    merged: dict = {}
    for m in middleware:
        update = await getattr(m, hook)({**state, **merged})
        for key, value in (update or {}).items():
            if key == "messages":
                merged[key] = [*merged.get(key, []), *value]
            elif key == "tokens_used":
                merged[key] = merged.get(key, 0) + value
            elif key == "files":
                merged[key] = {**merged.get(key, {}), **value}
            else:
                merged[key] = value
    return merged


def build_harness(
    *,
    model,
    prompt: str,
    tools: Sequence[BaseTool] = (),
    discoverable: Sequence[BaseTool] = (),
    middleware: Sequence[Middleware] = (),
    token_budget: int | None = None,
    checkpointer: Checkpointer = None,
    name: str = "harness",
    role: str = "manager",
) -> CompiledStateGraph:
    """Compile an agent. `model` is anything with `bind_tools` (a ModelChain)."""
    core = [*tools, *(t for m in middleware for t in m.tools)]
    core_names = {t.name for t in core}
    runnable = {t.name: t for t in [*core, *discoverable]}

    async def prepare(state: HarnessState) -> dict:
        return await _merge_updates(middleware, "before_model", state)

    async def agent(state: HarnessState) -> dict:
        sections = [prompt, *(m.prompt(state) for m in middleware)]
        system = SystemMessage("\n\n".join(s for s in sections if s))
        messages = [system, *state["messages"]]

        if token_budget and state.get("tokens_used", 0) >= token_budget:
            logger.warning(
                "%s: token budget %d spent; forcing an answer", name, token_budget
            )
            llm = model.bind_tools([])
            messages.append(SystemMessage(OUT_OF_BUDGET))
        else:
            loaded = [
                runnable[n]
                for n in state.get("loaded_tools") or ()
                if n in runnable and n not in core_names
            ]
            llm = model.bind_tools([*core, *loaded])

        for attempt in range(TOOL_CALL_RETRIES + 1):
            try:
                response = await llm.ainvoke(messages)
                break
            except Exception as exc:
                if not is_tool_format_error(exc) or attempt == TOOL_CALL_RETRIES:
                    raise
        usage = getattr(response, "usage_metadata", None) or {}
        return {"messages": [response], "tokens_used": usage.get("total_tokens", 0)}

    async def after_tools(state: HarnessState) -> dict:
        return await _merge_updates(middleware, "after_tools", state)

    builder = StateGraph(HarnessState)
    builder.add_node("prepare", prepare)
    builder.add_node("agent", agent)
    builder.add_node(
        "tools", guarded_tool_node(list(runnable.values()), role, handle_tool_error)
    )
    builder.add_node("after_tools", after_tools)
    builder.add_edge(START, "prepare")
    builder.add_edge("prepare", "agent")
    builder.add_conditional_edges("agent", tools_condition)
    builder.add_edge("tools", "after_tools")
    builder.add_edge("after_tools", "prepare")
    return builder.compile(checkpointer=checkpointer, name=name)
