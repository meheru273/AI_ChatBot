"""Take dishes off sale, as a saga: if one step fails, undo the ones before it.

Mongo is the menu's system of record. Debezium carries each change to the
search index (phase 2), so the concierge stops offering the dish in seconds.
"""

from __future__ import annotations

import logging

from app.db.mongo import tenant_menu

logger = logging.getLogger(__name__)


async def set_available(dish: str, available: bool) -> None:
    result = await tenant_menu().menuitems.update_one(
        {"name": dish},
        {"$set": {"isAvailable": available}, "$currentDate": {"updatedAt": True}},
    )
    if result.matched_count == 0:
        raise LookupError(f"no dish called {dish!r} on the menu")


async def take_off_sale(dishes: list[str]) -> None:
    """All of them, or none. Each step is idempotent, so a re-run is harmless.

    `dishes` was fixed when the action was drafted and holds only dishes that
    were on sale then. So undoing never puts back one that was off for another
    reason.
    """
    done: list[str] = []
    try:
        for dish in dishes:
            await set_available(dish, False)
            done.append(dish)
    except Exception:
        logger.exception("take_off_sale failed; putting back %s", done)
        await put_back_on_sale(done)
        raise


async def put_back_on_sale(dishes: list[str]) -> None:
    for dish in reversed(dishes):
        await set_available(dish, True)
