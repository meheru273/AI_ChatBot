"""Procedural memory: the manager's standing instructions, in every prompt."""

from __future__ import annotations

from app.harness.middleware import Middleware
from app.memory.procedures import current_procedures
from app.tools.memory import SaveProcedureTool


class Procedures(Middleware):
    tools = (SaveProcedureTool(),)

    def prompt(self, state: dict) -> str | None:
        procedures = current_procedures()
        if not procedures:
            return None
        lines = "\n".join(f"- {topic}: {text}" for topic, text in procedures)
        return f"## Standing instructions from the manager\nFollow these:\n{lines}"
