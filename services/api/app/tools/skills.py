"""Skills: playbooks the agent loads only when a task needs one.

Each skill is a folder under `services/api/skills/` with a SKILL.md: YAML-style
front matter (`name`, `description`) and a markdown body. The system prompt
lists only names and descriptions, about 25 tokens per skill; the body, a few
hundred tokens, enters the context only when the agent calls `read_skill`.
That is progressive disclosure: the agent knows what it *can* look up without
paying for all of it on every turn.
"""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path

from langchain_core.tools import BaseTool
from pydantic import BaseModel, Field

SKILLS_DIR = Path(__file__).parents[2] / "skills"


def _parse(path: Path) -> tuple[dict[str, str], str]:
    _, front, body = path.read_text(encoding="utf-8").split("---", 2)
    meta = dict(line.split(":", 1) for line in front.strip().splitlines())
    return {k.strip(): v.strip() for k, v in meta.items()}, body.strip()


@lru_cache
def list_skills() -> dict[str, str]:
    """Skill name -> description."""
    skills = (_parse(p)[0] for p in sorted(SKILLS_DIR.glob("*/SKILL.md")))
    return {meta["name"]: meta["description"] for meta in skills}


def skills_index() -> str:
    return "\n".join(f"- {name}: {desc}" for name, desc in list_skills().items())


class ReadSkillInput(BaseModel):
    name: str = Field(description="A skill name from the list in your instructions.")


class ReadSkillTool(BaseTool):
    name: str = "read_skill"
    description: str = (
        "Load the step-by-step playbook for a task, by skill name. Read the matching "
        "skill before starting a task it covers."
    )
    args_schema: type[BaseModel] = ReadSkillInput

    def _run(self, name: str) -> str:
        path = SKILLS_DIR / name / "SKILL.md"
        if name not in list_skills() or not path.exists():
            return f"No skill '{name}'. Available: {', '.join(list_skills())}."
        return _parse(path)[1]
