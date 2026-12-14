"""Build individual order and review events."""

from __future__ import annotations

import random
import uuid
from datetime import datetime, timedelta

from stream.simulator.menus import Branch, Dish

CHANNELS = ["walk_in", "collection", "delivery"]
CHANNEL_WEIGHTS = [0.5, 0.3, 0.2]

REVIEW_PROBABILITY = 0.05
REVIEW_TEXTS = {
    5: ["Fantastic, will be back.", "Best Korean food nearby.", "Quick and delicious."],
    4: ["Really good, slightly slow at lunch.", "Tasty, portions could be bigger."],
    3: ["Fine, nothing special.", "Food good, packaging leaked."],
    2: ["Cold on arrival.", "Waited 40 minutes."],
    1: ["Order was wrong and nobody answered the phone."],
}


def make_order(
    rng: random.Random, branch: Branch, menu: list[Dish], at: datetime
) -> dict:
    """One order of 1-4 distinct dishes; popular dishes are three times as likely."""
    weights = [3 if d.popular else 1 for d in menu]
    count = rng.choices([1, 2, 3, 4], weights=[3, 4, 2, 1])[0]
    chosen: dict[str, Dish] = {}
    while len(chosen) < min(count, len(menu)):
        dish = rng.choices(menu, weights=weights)[0]
        chosen[dish.id] = dish

    items = [
        {
            "menu_item_id": d.id,
            "name": d.name,
            "quantity": rng.choices([1, 2], weights=[4, 1])[0],
            "unit_price_pence": d.price_pence,
        }
        for d in chosen.values()
    ]
    return {
        "order_id": str(uuid.UUID(int=rng.getrandbits(128), version=4)),
        "tenant_id": branch.tenant_id,
        "branch_id": branch.id,
        "placed_at": at,
        "channel": rng.choices(CHANNELS, weights=CHANNEL_WEIGHTS)[0],
        "items": items,
        "total_pence": sum(i["quantity"] * i["unit_price_pence"] for i in items),
    }


def maybe_review(rng: random.Random, order: dict) -> dict | None:
    if rng.random() >= REVIEW_PROBABILITY:
        return None
    rating = rng.choices([5, 4, 3, 2, 1], weights=[45, 30, 12, 8, 5])[0]
    return {
        "review_id": str(uuid.UUID(int=rng.getrandbits(128), version=4)),
        "tenant_id": order["tenant_id"],
        "branch_id": order["branch_id"],
        "order_id": order["order_id"],
        "posted_at": order["placed_at"] + timedelta(hours=rng.randint(1, 24)),
        "rating": rating,
        "text": rng.choice(REVIEW_TEXTS[rating]),
    }
