"""Subagents: delegate a self-contained piece of work to a fresh context.

The `task` tool starts a separate agent with its own instructions and tools
and only the task description as input. It works, perhaps over many tool
calls, and returns one message: its final answer. The parent sees that answer
and none of the intermediate tool output.

That isolation is the point. A sales analysis that reads five reports costs
the subagent several thousand tokens, but the parent pays only for the
paragraph that comes back, so its own context stays small enough to plan the
whole task. The subagent's tokens still count against the thread's budget.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Annotated

from langchain_core.messages import HumanMessage, ToolMessage
from langchain_core.tools import BaseTool, InjectedToolCallId
from langgraph.types import Command
from pydantic import BaseModel, Field

from app.harness.middleware import Middleware

SUBAGENT_STEPS = 24  # graph steps; about ten tool calls


@dataclass(frozen=True)
class SubAgent:
    name: str
    description: str  # shown to the parent, so it knows when to delegate
    prompt: str
    tools: tuple[BaseTool, ...]
    middleware: tuple[Middleware, ...] = field(default_factory=tuple)


class TaskInput(BaseModel):
    agent: str = Field(description="Which subagent to use (see your instructions).")
    task: str = Field(
        description="Everything the subagent needs: it sees nothing else of this "
        "conversation. Say what to find and what to return."
    )
    tool_call_id: Annotated[str, InjectedToolCallId]


class TaskTool(BaseTool):
    name: str = "task"
    description: str = (
        "Delegate a self-contained piece of work to a subagent with a fresh context. "
        "It returns only its final answer. Use it for work that takes several tool "
        "calls whose details you don't need to keep."
    )
    args_schema: type[BaseModel] = TaskInput
    graphs: dict  # subagent name -> compiled graph

    def _run(self, **kwargs):
        raise NotImplementedError("task is async-only")

    async def _arun(self, agent: str, task: str, tool_call_id: str) -> Command:
        graph = self.graphs.get(agent)
        if graph is None:
            content, used = (
                f"No subagent '{agent}'. Choose from: {', '.join(self.graphs)}.",
                0,
            )
        else:
            result = await graph.ainvoke(
                {"messages": [HumanMessage(task)]}, {"recursion_limit": SUBAGENT_STEPS}
            )
            content, used = (
                str(result["messages"][-1].content),
                result.get("tokens_used", 0),
            )
        message = ToolMessage(content, tool_call_id=tool_call_id)
        return Command(update={"messages": [message], "tokens_used": used})


class Subagents(Middleware):
    def __init__(self, model, agents: list[SubAgent]) -> None:
        from app.harness.graph import build_harness  # graph imports middleware

        self.agents = agents
        graphs = {
            a.name: build_harness(
                model=model,
                prompt=a.prompt,
                tools=a.tools,
                middleware=a.middleware,
                name=a.name,
            )
            for a in agents
        }
        self.tools = (TaskTool(graphs=graphs),)

    def prompt(self, state: dict) -> str:
        listed = "\n".join(f"- {a.name}: {a.description}" for a in self.agents)
        return (
            "## Subagents\nDelegate self-contained work with `task`. Each starts "
            f"fresh and returns only its answer:\n{listed}"
        )
