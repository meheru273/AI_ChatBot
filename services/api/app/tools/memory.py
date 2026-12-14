"""Memory tools: the hot path for what a guest or manager asks us to remember.

The consolidator would pick most of this up minutes later. The hot path exists
for what must not wait or be missed: an allergy, or an explicit "remember".

The guest is whoever the request's token says. The model can't name a different
guest, because the tools have no such argument.
"""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime

from langchain_core.tools import BaseTool
from pydantic import BaseModel, Field

from app.db.postgres import transaction
from app.memory import store
from app.memory.facts import Fact
from app.memory.procedures import save_procedure
from app.rag.embeddings import get_embedding_provider

_ASYNC_ONLY = "Memory tools are async-only."


def remember(user_id: str, fact: Fact) -> str:
    vector = get_embedding_provider().embed_documents([fact.statement])[0]
    with transaction() as conn:
        outcome = store.save_fact(
            conn, user_id, fact, vector, datetime.now(UTC), "hot_path"
        )
    return f"{outcome}: {fact.statement}"


class RememberTool(BaseTool):
    name: str = "remember"
    description: str = (
        "Save a lasting fact about this guest for future visits. Use it when they "
        "state an allergy or diet, ask you to remember something, or say a "
        "remembered fact is wrong (ended=true). Another person's allergy or diet "
        "(a child's, a friend's) is attribute 'household', never 'allergy'. Not for "
        "what they order today."
    )
    args_schema: type[BaseModel] = Fact

    def _run(self, **kwargs: object) -> str:
        raise NotImplementedError(_ASYNC_ONLY)

    async def _arun(self, **fact: object) -> str:
        # Imported here: app.security needs the registry, which needs this file.
        from app.security.principal import current_principal

        user_id = current_principal().user_id
        return await asyncio.to_thread(remember, user_id, Fact(**fact))


class SaveProcedureInput(BaseModel):
    topic: str = Field(description="What it is about, in a few words: 'sales reports'.")
    instruction: str = Field(
        description="The standing instruction, complete enough to follow on its own."
    )


class SaveProcedureTool(BaseTool):
    name: str = "save_procedure"
    description: str = (
        "Save a standing instruction from the manager about how to do a kind of task, "
        "so future sessions follow it. Use it when they correct how you work or say "
        "'from now on' or 'always'. One per topic: saving a topic again replaces it."
    )
    args_schema: type[BaseModel] = SaveProcedureInput

    def _run(self, **kwargs: object) -> str:
        raise NotImplementedError(_ASYNC_ONLY)

    async def _arun(self, topic: str, instruction: str) -> str:
        return await asyncio.to_thread(save_procedure, topic, instruction)
