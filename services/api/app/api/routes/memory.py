"""A guest's rights over their own memory: see it, and erase it."""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime
from typing import Annotated

from fastapi import APIRouter, Depends

from app.db.postgres import transaction
from app.memory import store
from app.memory.facts import StoredFact
from app.security.dependencies import require
from app.security.principal import Principal

router = APIRouter(prefix="/memory", tags=["memory"])
Member = Annotated[Principal, Depends(require("member"))]


@router.get("/me", response_model=list[StoredFact])
async def show_memory(member: Member) -> list[StoredFact]:
    def read() -> list[StoredFact]:
        with transaction() as conn:
            return store.facts_at(conn, member.user_id, true_at=datetime.now(UTC))

    return await asyncio.to_thread(read)


@router.delete("/me")
async def forget_me(member: Member) -> dict[str, int]:
    def erase() -> int:
        with transaction() as conn:
            return store.erase_user(conn, member.user_id)

    return {"deleted_rows": await asyncio.to_thread(erase)}
