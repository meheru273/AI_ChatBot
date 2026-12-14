"""LangGraph agent assembly.

    START ──▶ agent ──(tool calls?)──▶ tools ──┐
                │                              │
                │ no                           └── back to agent
                ▼
               END

`tools_condition` routes to END when the model returns no tool calls, so the
graph needs no explicit agent→END edge — the previous implementation had both,
which made the intent ambiguous.
"""

from __future__ import annotations

import logging
from functools import lru_cache

from langchain_core.messages import SystemMessage
from langgraph.graph import START, StateGraph
from langgraph.graph.state import CompiledStateGraph
from langgraph.prebuilt import tools_condition
from langgraph.prebuilt.tool_node import ToolInvocationError

from app.agent.llm import get_llm
from app.agent.prompts import get_system_prompt
from app.agent.state import AgentState
from app.config import get_settings
from app.metrics import MetricsCallback
from app.security.guard import guarded_tool_node
from app.tools import Role, core_tools, tools_for

logger = logging.getLogger(__name__)

# Groq rejects a tool call when the model emits Llama's native
# `<function=name{...}</function>` syntax instead of the JSON the parser
# expects. The arguments are usually correct — only the wrapper is wrong — and
# it happens intermittently, so resampling almost always fixes it.
# Other phrasings of the same fault: a garbled tool name, and output Groq can't
# parse at all.
TOOL_FORMAT_ERROR_MARKERS = (
    "tool_use_failed",
    "failed to call a function",
    "tool call validation failed",
    "parsing failed",
)
TOOL_CALL_RETRIES = 2


TOOL_UNAVAILABLE_MESSAGE = (
    "This tool is temporarily unavailable. Tell the customer you can't check "
    "that right now; do not guess the answer."
)


def handle_tool_error(exc: Exception) -> str:
    """Turn a failing tool into a result the model can explain (DR-8).

    LangGraph 1.x's default handler only converts invalid-argument errors and
    re-raises everything else, so a database outage would crash the whole turn.
    Invalid arguments keep their message, because the model can fix its call.
    Anything else gets a generic message: exception text can carry hostnames
    and internals that must not reach the model or the user (DR-12).
    """
    if isinstance(exc, ToolInvocationError):
        return exc.message
    logger.warning("Tool failed: %s: %s", type(exc).__name__, exc)
    return TOOL_UNAVAILABLE_MESSAGE


def is_tool_format_error(exc: Exception) -> bool:
    """True for Groq's malformed-tool-call error, which is worth retrying."""
    message = str(exc).lower()
    return any(marker in message for marker in TOOL_FORMAT_ERROR_MARKERS)


@lru_cache
def build_agent_graph(role: Role = "customer", model=None) -> CompiledStateGraph:
    """Compile the agent graph for a role. Cached: compilation is not free.
    `model` defaults to the fallback chain; the evals pass a recorded one.

    The model is bound to the role's core tools plus any it has loaded through
    `find_tools` (DR-29). The ToolNode holds everything the role may call, so
    a tool loaded mid-task can run; a tool outside the role can't, even if the
    model names it.
    """
    core = list(core_tools(role))
    by_name = {t.name: t for t in tools_for(role)}
    model = model or get_llm()
    prompt = get_system_prompt(role)

    @lru_cache(maxsize=32)
    def bound(loaded: tuple[str, ...]):
        extra = [by_name[name] for name in loaded if name in by_name]
        return model.bind_tools(core + extra)

    async def agent_node(state: AgentState) -> dict:
        # The system prompt is prepended per call rather than stored in state,
        # so it cannot be duplicated by history or truncated away.
        system = "\n\n".join(filter(None, [prompt, state.get("memory")]))
        messages = [SystemMessage(system), *state["messages"]]
        llm_with_tools = bound(tuple(state.get("loaded_tools") or ()))

        for attempt in range(TOOL_CALL_RETRIES + 1):
            try:
                response = await llm_with_tools.ainvoke(messages)
                return {"messages": [response]}
            except Exception as exc:
                if not is_tool_format_error(exc) or attempt == TOOL_CALL_RETRIES:
                    raise
                # Temperature is non-zero, so the retry resamples rather than
                # reproducing the same malformed output.
                logger.warning(
                    "Malformed tool call from the model (attempt %d/%d); retrying",
                    attempt + 1,
                    TOOL_CALL_RETRIES + 1,
                )

        raise RuntimeError("unreachable")  # pragma: no cover

    builder = StateGraph(AgentState)
    builder.add_node("agent", agent_node)
    builder.add_node(
        "tools", guarded_tool_node(list(by_name.values()), role, handle_tool_error)
    )

    builder.add_edge(START, "agent")
    builder.add_conditional_edges("agent", tools_condition)
    builder.add_edge("tools", "agent")

    logger.info("%s graph: %d core tools of %d", role, len(core), len(by_name))
    return builder.compile()


def get_run_config() -> dict:
    """Per-invocation config.

    `recursion_limit` caps the agent↔tools loop. Each pass costs two steps, so
    the limit is doubled and padded to leave room for the final answer.
    """
    return {
        "recursion_limit": get_settings().max_tool_iterations * 2 + 2,
        "callbacks": [MetricsCallback()],
    }
