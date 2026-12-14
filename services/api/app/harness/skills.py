"""Skills loader: list the playbooks in the prompt, load a body on demand.

The same progressive disclosure as phase 4's `read_skill` (DR-29), moved into
the harness so any agent built on it gets skills by adding one middleware.
"""

from __future__ import annotations

from app.harness.middleware import Middleware
from app.tools.skills import ReadSkillTool, skills_index


class Skills(Middleware):
    tools = (ReadSkillTool(),)

    def prompt(self, state: dict) -> str:
        return (
            "## Skills\nBefore a task one of these covers, load it with read_skill "
            f"and follow it:\n{skills_index()}"
        )
