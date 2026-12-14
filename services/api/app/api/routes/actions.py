"""The approval queue over HTTP, for managers. Deciding only records the
decision; the recall responder carries it out (app/workflows/actions.py)."""

from __future__ import annotations

import asyncio
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from app.security.dependencies import require
from app.security.principal import Principal
from app.workflows.actions import Action, decide, get_action, list_actions

router = APIRouter(prefix="/actions", tags=["actions"])
Manager = Annotated[Principal, Depends(require("manager"))]


class Decision(BaseModel):
    approved: bool
    note: str | None = Field(default=None, max_length=500)


@router.get("", response_model=list[Action])
async def actions(manager: Manager, status: str | None = None) -> list[Action]:
    return await asyncio.to_thread(list_actions, status)


@router.post("/{action_id}/decision", response_model=Action)
async def decide_action(action_id: UUID, body: Decision, manager: Manager) -> Action:
    """The name on the decision is the token's, not one the client typed."""
    recorded = await asyncio.to_thread(
        decide, action_id, body.approved, manager.user_id, body.note
    )
    action = await asyncio.to_thread(get_action, action_id)
    if action is None:
        raise HTTPException(404, "No such action")
    if not recorded:
        raise HTTPException(409, f"Already {action.status} by {action.decided_by}")
    return action
