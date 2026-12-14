"""How many orders a branch gets in a given minute.

Orders per hour = base rate x hour-of-day shape x day-of-week shape x branch
size, and arrivals within a minute are Poisson. The shape is what makes the
data useful: a lunch spike, a dinner spike, busy Fridays and Saturdays. A flat
random stream would hide every pattern the copilot is later asked to explain.
"""

from __future__ import annotations

import math
import random
from datetime import datetime
from zoneinfo import ZoneInfo

LONDON = ZoneInfo("Europe/London")

BASE_ORDERS_PER_HOUR = 12.0

# Local hour -> relative demand. Closed (0) outside 11:00-22:00.
HOUR_SHAPE = {
    11: 0.6,
    12: 1.6,
    13: 1.4,
    14: 0.7,
    15: 0.4,
    16: 0.4,
    17: 0.8,
    18: 1.5,
    19: 1.7,
    20: 1.2,
    21: 0.6,
}

# Monday=0 ... Sunday=6.
WEEKDAY_SHAPE = [0.8, 0.8, 0.9, 1.0, 1.3, 1.4, 1.0]


def orders_per_hour(at: datetime, branch_factor: float = 1.0) -> float:
    local = at.astimezone(LONDON)
    shape = HOUR_SHAPE.get(local.hour, 0.0) * WEEKDAY_SHAPE[local.weekday()]
    return BASE_ORDERS_PER_HOUR * shape * branch_factor


def poisson(rng: random.Random, lam: float) -> int:
    """Knuth's method; fine for the small rates of one minute."""
    if lam <= 0:
        return 0
    limit, k, p = math.exp(-lam), 0, 1.0
    while True:
        p *= rng.random()
        if p <= limit:
            return k
        k += 1


def orders_this_minute(rng: random.Random, at: datetime, branch_factor: float) -> int:
    return poisson(rng, orders_per_hour(at, branch_factor) / 60)
