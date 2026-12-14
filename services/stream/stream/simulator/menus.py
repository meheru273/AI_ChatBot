"""What each tenant sells and where: branches from Postgres, menus from Mongo.

Banchan's menu is the real one in the local Mongo. Seoul Bird, the second
tenant, exists only to prove isolation, so its small menu lives here.
"""

from __future__ import annotations

from dataclasses import dataclass

import psycopg
from pymongo import MongoClient

from stream.config import get_settings
from stream.db import tenant_tx

TENANTS = ("banchan", "seoulbird")


@dataclass(frozen=True)
class Dish:
    id: str
    name: str
    price_pence: int
    popular: bool


@dataclass(frozen=True)
class Branch:
    tenant_id: str
    id: str
    name: str
    factor: float  # relative size: scales its demand


SEOULBIRD_MENU = [
    Dish("sb-original", "Original Fried Chicken", 899, True),
    Dish("sb-yangnyeom", "Yangnyeom Chicken", 949, True),
    Dish("sb-wings", "Soy Garlic Wings", 699, False),
    Dish("sb-fries", "Seasoned Fries", 349, False),
    Dish("sb-radish", "Pickled Radish", 150, False),
    Dish("sb-cola", "Cola", 199, False),
]

# The flagship is busiest; demand is deterministic per branch name.
BRANCH_FACTORS = {"West Drayton": 1.3, "Uxbridge": 1.0, "Hayes": 0.7, "Camden": 1.1}


def load_branches(conn: psycopg.Connection) -> list[Branch]:
    branches = []
    for tenant_id in TENANTS:
        with tenant_tx(conn, tenant_id):
            rows = conn.execute("SELECT id, name FROM branches ORDER BY name").fetchall()
        branches.extend(
            Branch(tenant_id, str(bid), name, BRANCH_FACTORS.get(name, 1.0))
            for bid, name in rows
        )
    return branches


def load_menus() -> dict[str, list[Dish]]:
    settings = get_settings()
    with MongoClient(settings.mongo_uri, serverSelectionTimeoutMS=5000) as client:
        docs = client[settings.mongo_db].menuitems.find({"isAvailable": {"$ne": False}})
        banchan = [
            Dish(
                str(d["_id"]),
                d["name"],
                round(d["price"] * 100),
                d.get("isPopular", False),
            )
            for d in docs
        ]
    if not banchan:
        raise RuntimeError("Banchan menu is empty: is the core profile up and seeded?")
    return {"banchan": banchan, "seoulbird": SEOULBIRD_MENU}
