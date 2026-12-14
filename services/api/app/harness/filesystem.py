"""A virtual filesystem in the graph state: working memory outside the context.

The agent can save findings, drafts and big tool results as files and read
them back only when needed, instead of carrying everything in its messages.
Files live in the state (`files`: path -> text), so they are checkpointed with
the thread and never touch the real disk: nothing here can read or overwrite
the host's files.
"""

from __future__ import annotations

from typing import Annotated

from langchain_core.messages import ToolMessage
from langchain_core.tools import BaseTool, InjectedToolCallId
from langgraph.prebuilt import InjectedState
from langgraph.types import Command
from pydantic import BaseModel, Field

from app.harness.middleware import Middleware

READ_LINES = 200


def _files(state: dict) -> dict[str, str]:
    return state.get("files") or {}


class LsInput(BaseModel):
    state: Annotated[dict, InjectedState]


class LsTool(BaseTool):
    name: str = "ls"
    description: str = "List the files in your workspace, with their sizes."
    args_schema: type[BaseModel] = LsInput

    def _run(self, state: dict) -> str:
        files = _files(state)
        if not files:
            return "The workspace is empty."
        return "\n".join(
            f"{path} ({len(text)} chars)" for path, text in sorted(files.items())
        )


class ReadFileInput(BaseModel):
    path: str
    offset: int = Field(default=0, ge=0, description="First line to read (0-based).")
    state: Annotated[dict, InjectedState]


class ReadFileTool(BaseTool):
    name: str = "read_file"
    description: str = f"Read a file from your workspace, {READ_LINES} lines at a time."
    args_schema: type[BaseModel] = ReadFileInput

    def _run(self, path: str, state: dict, offset: int = 0) -> str:
        files = _files(state)
        if path not in files:
            return f"No file {path}. Files: {', '.join(sorted(files)) or 'none'}."
        lines = files[path].splitlines()
        chunk = lines[offset : offset + READ_LINES]
        more = len(lines) - offset - len(chunk)
        tail = (
            f"\n[{more} more lines: read_file offset={offset + len(chunk)}]"
            if more > 0
            else ""
        )
        return "\n".join(chunk) + tail


class WriteFileInput(BaseModel):
    path: str = Field(description="e.g. /notes/friday.md")
    content: str
    tool_call_id: Annotated[str, InjectedToolCallId]


class WriteFileTool(BaseTool):
    name: str = "write_file"
    description: str = (
        "Save text to a file in your workspace (overwrites). Use it for notes, "
        "intermediate findings and drafts you will need later in the task."
    )
    args_schema: type[BaseModel] = WriteFileInput

    def _run(self, path: str, content: str, tool_call_id: str) -> Command:
        message = ToolMessage(
            f"Wrote {path} ({len(content)} chars).", tool_call_id=tool_call_id
        )
        return Command(update={"files": {path: content}, "messages": [message]})


class EditFileInput(BaseModel):
    path: str
    old: str = Field(description="Exact text to replace; must occur exactly once.")
    new: str
    state: Annotated[dict, InjectedState]
    tool_call_id: Annotated[str, InjectedToolCallId]


class EditFileTool(BaseTool):
    name: str = "edit_file"
    description: str = "Replace one exact, unique piece of text in a workspace file."
    args_schema: type[BaseModel] = EditFileInput

    def _run(self, path: str, old: str, new: str, state: dict, tool_call_id: str):
        text = _files(state).get(path)
        if text is None:
            return f"No file {path}."
        if text.count(old) != 1:
            times = text.count(old)
            return f"The text to replace occurs {times} times in {path}, not once."
        message = ToolMessage(f"Edited {path}.", tool_call_id=tool_call_id)
        return Command(
            update={"files": {path: text.replace(old, new)}, "messages": [message]}
        )


class Filesystem(Middleware):
    tools = (LsTool(), ReadFileTool(), WriteFileTool(), EditFileTool())

    def prompt(self, state: dict) -> str:
        files = sorted(_files(state))
        listed = ", ".join(files) if files else "empty"
        return (
            "## Workspace\nYou have a private workspace (ls, read_file, write_file, "
            f"edit_file). Save findings you'll need later. Files: {listed}."
        )
