"""Start recall runs from alerts, and resume them when a person has decided."""

from __future__ import annotations

import asyncio
import logging

from langgraph.types import Command

from app.tenancy import current_tenant
from app.workflows.actions import decided_unfinished
from app.workflows.recall.graph import KIND, alert_key

log = logging.getLogger(__name__)


def _config(thread_id: str) -> dict:
    return {"configurable": {"thread_id": thread_id}}


async def handle_alert(graph, alert: dict) -> str:
    """Run one alert as far as it goes: to the end, or to the approval.

    Safe to call again for the same alert. A finished or waiting run is left
    alone; one that crashed half-way continues from its last step.
    """
    thread_id = f"{current_tenant()}:{alert_key(alert)}"
    config = _config(thread_id)
    snapshot = await graph.aget_state(config)
    if snapshot.interrupts:
        return "already waiting for approval"
    if snapshot.values and not snapshot.next:
        return f"already handled: {snapshot.values.get('outcome')}"

    start = None if snapshot.next else {"alert": alert, "thread_id": thread_id}
    state = await graph.ainvoke(start, config)
    if state["matches"]:
        return f"waiting for approval: action {state['action_id']}"
    return "not relevant"


async def resume_decided(graph) -> None:
    """Carry out (or close) every action someone has decided on."""
    for action in await asyncio.to_thread(decided_unfinished, KIND):
        config = _config(action.thread_id)
        snapshot = await graph.aget_state(config)
        # A run that crashed inside `act` is past its interrupt: just continue.
        resume = Command(resume=action.status) if snapshot.interrupts else None
        state = await graph.ainvoke(resume, config)
        log.info("action %s by %s: %s", action.id, action.decided_by, state["outcome"])
