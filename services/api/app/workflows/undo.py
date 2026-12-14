"""Reverse an executed action: the recall is over, or it was a mistake."""

from __future__ import annotations

import asyncio

from app.db.postgres import run_query
from app.workflows.actions import finish, get_action
from app.workflows.events import publish_action
from app.workflows.recall.execute import put_back_on_sale


async def undo(action_id: str, by: str) -> str:
    action = await asyncio.to_thread(get_action, action_id)
    if action is None or action.status != "executed":
        return "Only an executed action can be undone."
    held = await asyncio.to_thread(_held_by_others, action_id)
    back = [d for d in action.payload["dishes"] if d not in held]
    await put_back_on_sale(back)
    await asyncio.to_thread(publish_action, action, "undone", by)
    await asyncio.to_thread(finish, action.id, "undone")
    kept = f" Still off for another recall: {', '.join(sorted(held))}." if held else ""
    return f"Back on sale: {', '.join(back) or 'nothing'}.{kept}"


def _held_by_others(action_id: str) -> set[str]:
    """Dishes in this action that another executed action also needs off."""
    rows = run_query(
        """
        SELECT DISTINCT o.dish
        FROM agent_actions mine,
             LATERAL jsonb_array_elements_text(mine.payload -> 'dishes') AS d (dish),
             LATERAL (
                 SELECT d.dish FROM dish_ingredients di
                 JOIN agent_actions a ON a.payload -> 'ingredients' ? di.ingredient_id
                 WHERE di.dish = d.dish AND a.id <> mine.id AND a.status = 'executed'
             ) AS o
        WHERE mine.id = %(id)s
        """,
        {"id": action_id},
    )
    return {r[0] for r in rows}
