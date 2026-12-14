"""The middleware interface: how a capability plugs into the harness.

A middleware can contribute any of four things, and the harness composes them:

- `tools`: extra tools the agent can call (planning, files, subagents...);
- `prompt(state)`: a section of the system prompt, rebuilt every call, so it
  can show live state (the current plan, the skill list, a summary);
- `before_model(state)`: a state update applied before each model call
  (compaction);
- `after_tools(state)`: a state update applied after each round of tool
  calls (offloading big results).

Each capability lives in one file and can be switched on or off by listing
it or not. That is the whole design; the rest is LangGraph.
"""

from __future__ import annotations

from langchain_core.tools import BaseTool


class Middleware:
    tools: tuple[BaseTool, ...] = ()

    def prompt(self, state: dict) -> str | None:
        return None

    async def before_model(self, state: dict) -> dict | None:
        return None

    async def after_tools(self, state: dict) -> dict | None:
        return None
