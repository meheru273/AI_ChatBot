"""Recall matching eval: 20 real FSA alerts, 4 about products we stock.

    cd services/api
    uv run python -m evals.recall.run

The other 16 are near misses: the right ingredient from another brand, or a
product that only contains it. A missed match is the costly error (unsafe food
stays on sale); a false one costs a manager a minute. alerts.jsonl is frozen
from the live API (FSA, Open Government Licence v3).
"""

from __future__ import annotations

import asyncio
import json
from pathlib import Path

from app.workflows.recall.matching import match, shortlist, stocked_products

ALERTS = Path(__file__).with_name("alerts.jsonl")


async def main() -> None:
    rows = [json.loads(line) for line in ALERTS.read_text("utf-8").splitlines()]
    products = stocked_products()
    missed = false = judged = 0
    for row in rows:
        alert, expected = row["alert"], set(row["expected"])
        judged += bool(shortlist(alert, products))
        found = {m.ingredient_id for m in await match(alert)}
        missed += len(expected - found)
        false += len(found - expected)
        mark = "ok  " if found == expected else "FAIL"
        print(
            f"{mark} {alert['alert_id']:26} expected {expected or '-'} got {found or '-'}"
        )
        await asyncio.sleep(3)
    print(f"\nmissed {missed}, false {false}, of {len(rows)} alerts")
    print(f"{judged} reached the model; the word overlap ruled out the rest")


if __name__ == "__main__":
    asyncio.run(main())
