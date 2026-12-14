"""What a covered ingredient touches. Database lookups: nothing here is a guess."""

from __future__ import annotations

from app.db.models import Allergen
from app.db.mongo import tenant_menu
from app.db.postgres import run_query

# An ingredient that *is* a declared allergen gives a second, independent list
# of dishes to check the recipes against.
ALLERGEN_OF = {"eggs": Allergen.EGGS.value, "sesame-seeds": Allergen.SESAME.value}


def dishes_using(ingredient_ids: list[str]) -> list[str]:
    rows = run_query(
        "SELECT DISTINCT dish FROM dish_ingredients WHERE ingredient_id = ANY(%(i)s) "
        "ORDER BY dish",
        {"i": ingredient_ids},
    )
    return [r[0] for r in rows]


def stock_held(ingredient_ids: list[str]) -> list[str]:
    rows = run_query(
        "SELECT b.name, i.name, s.on_hand, i.unit, i.supplier, i.product_code "
        "FROM stock_levels s JOIN branches b ON b.id = s.branch_id "
        "JOIN ingredients i ON i.tenant_id = s.tenant_id AND i.id = s.ingredient_id "
        "WHERE i.id = ANY(%(i)s) AND s.on_hand > 0 ORDER BY b.name, i.name",
        {"i": ingredient_ids},
    )
    return [f"{b}: {qty:g} × {unit} {n} ({s}, {c})" for b, n, qty, unit, s, c in rows]


async def on_sale(dishes: list[str]) -> list[str]:
    cursor = tenant_menu().menuitems.find(
        {"name": {"$in": dishes}, "isAvailable": True}, {"name": 1}
    )
    return sorted([d["name"] async for d in cursor])


async def missing_from_recipes(ingredient_ids: list[str], dishes: list[str]) -> list[str]:
    """Dishes that declare the ingredient's allergen but whose recipe omits it."""
    allergens = [ALLERGEN_OF[i] for i in ingredient_ids if i in ALLERGEN_OF]
    cursor = tenant_menu().menuitems.find(
        {"allergens": {"$in": allergens}, "name": {"$nin": dishes}}, {"name": 1}
    )
    return sorted([d["name"] async for d in cursor])
