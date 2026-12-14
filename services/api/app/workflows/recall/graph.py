"""The recall responder: a workflow, not an agent.

    match ──(nothing we buy)──▶ END
      │
    impact ──▶ verify ──▶ propose ──▶ wait for a person ──▶ act

The steps and their order never change, so code fixes them. A model is used in
two places that need judgement: is this recall about what we buy, and is that
match sound. It can't skip the approval, choose the dishes or run the action.
"""

from __future__ import annotations

import asyncio
from typing import TypedDict

from langgraph.graph import END, START, StateGraph
from langgraph.types import Checkpointer, interrupt

from app.workflows.actions import finish, get_action, propose
from app.workflows.events import publish_action
from app.workflows.recall import execute, impact, matching, verify

KIND = "take_off_sale"


class RecallState(TypedDict, total=False):
    alert: dict
    thread_id: str
    matches: list[dict]
    dishes: list[str]
    stock: list[str]
    concerns: list[str]
    sound: bool
    action_id: str
    outcome: str


def alert_key(alert: dict) -> str:
    """An updated alert is a new version, with its own run and approval."""
    return f"recall:{alert['alert_id']}:{alert['modified']}"


async def match(state: RecallState) -> dict:
    found = await matching.match(state["alert"])
    if not found:
        return {"matches": [], "outcome": "not relevant"}
    return {"matches": [m.model_dump() for m in found]}


async def assess(state: RecallState) -> dict:
    ids = [m["ingredient_id"] for m in state["matches"]]
    using = await asyncio.to_thread(impact.dishes_using, ids)
    missing = await impact.missing_from_recipes(ids, using)
    return {
        "dishes": await impact.on_sale(using),
        "stock": await asyncio.to_thread(impact.stock_held, ids),
        "concerns": [
            f"{dish} declares this allergen but its recipe doesn't list the "
            "ingredient. Check it by hand; it is not in this action."
            for dish in missing
        ],
    }


async def second_opinion(state: RecallState) -> dict:
    products = await asyncio.to_thread(matching.stocked_products)
    review = await verify.review(state["alert"], state["matches"], products)
    return {"sound": review.sound, "concerns": state["concerns"] + review.concerns}


async def draft(state: RecallState) -> dict:
    action_id = await asyncio.to_thread(
        propose,
        alert_key(state["alert"]),
        state["thread_id"],
        KIND,
        summarise(state),
        {
            "dishes": state["dishes"],
            "ingredients": [m["ingredient_id"] for m in state["matches"]],
            "alert_id": state["alert"]["alert_id"],
            "alert_url": state["alert"]["url"],
        },
    )
    return {"action_id": str(action_id)}


def summarise(state: RecallState) -> str:
    """Written by code, so the manager approves exactly what will run."""
    alert = state["alert"]
    verdict = "agrees with the match" if state["sound"] else "DOUBTS the match"
    lines = [
        f"{alert['alert_id']}: {alert['title']}",
        "",
        "Why it concerns us:",
        *(f"- {m['ingredient_id']}: {m['reason']}" for m in state["matches"]),
        "",
        f"On approval, taken off sale at all branches: {', '.join(state['dishes'])}."
        if state["dishes"]
        else "No dish on sale uses it, so the menu doesn't change.",
        "",
        "Stock to isolate and check by hand:",
        *(f"- {s}" for s in state["stock"] or ["none recorded"]),
        "",
        f"Second check: {verdict}.",
        *(f"- {c}" for c in state["concerns"]),
    ]
    if alert["url"]:
        lines += ["", alert["url"]]
    return "\n".join(lines)


async def wait_for_decision(state: RecallState) -> dict:
    """Pauses the run here, for minutes or days. Resumed with the decision."""
    return {"outcome": interrupt({"action_id": state["action_id"]})}


async def act(state: RecallState) -> dict:
    """Runs after a decision. The decision is read from the database, not from
    the resume value, so only a recorded, attributable approval counts."""
    action = await asyncio.to_thread(get_action, state["action_id"])
    outcome = "rejected"
    if action.status == "approved":
        try:
            await execute.take_off_sale(action.payload["dishes"])
            outcome = "executed"
        except Exception:  # noqa: BLE001 - already undone and logged by the saga
            outcome = "failed"
    elif action.status != "rejected":
        raise RuntimeError(f"action {action.id} is {action.status}, not decided")
    await asyncio.to_thread(publish_action, action, outcome, action.decided_by)
    await asyncio.to_thread(finish, action.id, outcome)
    return {"outcome": outcome}


def build_recall_graph(checkpointer: Checkpointer):
    builder = StateGraph(RecallState)
    for node in (match, assess, second_opinion, draft, wait_for_decision, act):
        builder.add_node(node)
    builder.add_edge(START, "match")
    builder.add_conditional_edges(
        "match", lambda s: "assess" if s["matches"] else END, ["assess", END]
    )
    builder.add_edge("assess", "second_opinion")
    builder.add_edge("second_opinion", "draft")
    builder.add_edge("draft", "wait_for_decision")
    builder.add_edge("wait_for_decision", "act")
    builder.add_edge("act", END)
    return builder.compile(checkpointer=checkpointer, name="recall")
