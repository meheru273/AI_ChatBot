"""Planning as a tool: the agent writes its own todo list and keeps it current.

`write_todos` does nothing but store the list; its value is that the plan is
rendered into the system prompt on every call, so after ten tool calls the
model still sees what it set out to do and what is left. It is a scratchpad
the model can't lose, and a progress view for whoever is watching.
"""

from __future__ import annotations

from typing import Annotated, Literal

from langchain_core.messages import ToolMessage
from langchain_core.tools import BaseTool, InjectedToolCallId
from langgraph.types import Command
from pydantic import BaseModel, Field

from app.harness.middleware import Middleware


class Todo(BaseModel):
    content: str
    status: Literal["pending", "in_progress", "done"] = "pending"


class WriteTodosInput(BaseModel):
    todos: list[Todo] = Field(description="The whole plan, replacing the previous one.")
    tool_call_id: Annotated[str, InjectedToolCallId]


class WriteTodosTool(BaseTool):
    name: str = "write_todos"
    description: str = (
        "Write or update your plan for a multi-step task: the full list of steps, "
        "each pending, in_progress or done. Plan before starting a task with more "
        "than two steps, and update it as steps finish."
    )
    args_schema: type[BaseModel] = WriteTodosInput

    def _run(self, todos: list[Todo], tool_call_id: str) -> Command:
        plan = [t.model_dump() if isinstance(t, Todo) else dict(t) for t in todos]
        message = ToolMessage(
            f"Plan saved ({len(plan)} steps).", tool_call_id=tool_call_id
        )
        return Command(update={"todos": plan, "messages": [message]})


MARKS = {"pending": "[ ]", "in_progress": "[~]", "done": "[x]"}


class Planning(Middleware):
    tools = (WriteTodosTool(),)

    def prompt(self, state: dict) -> str:
        todos = state.get("todos") or []
        if not todos:
            return "## Plan\nNone yet. For three or more steps, call write_todos first."
        lines = [f"{MARKS[t['status']]} {t['content']}" for t in todos]
        return "## Plan\n" + "\n".join(lines)
