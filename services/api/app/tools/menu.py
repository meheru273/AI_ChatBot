"""Structured menu tools backed by MongoDB: exact answers, never similarity.

v2 had three menu tools (`search_menu`, `filter_menu`, `list_menu_categories`)
that mirrored three repository queries. The model had to pick between them,
and "a vegan dish under £6 with no sesame" needed two. Phase 4 rewrites them
against the tool-design checklist (DR-28) as one tool, `find_dishes`:

- **Consolidated.** One tool per user intent ("which dishes?"), not per query.
  Name, category and every filter combine in a single call.
- **Concise by default.** One line per dish; `detail="full"` adds the
  description, for when the customer wants to choose.
- **Truncated with a way on.** At most PAGE_SIZE dishes, then how many more
  and how to get them (`offset`).
- **Actionable errors.** An unknown allergen lists the valid ones; no match
  says which filter to relax.

Anything price-, stock- or allergen-related belongs here rather than in
semantic search, because these answers must be exact.
"""

from __future__ import annotations

from typing import Literal

from langchain_core.tools import BaseTool
from pydantic import BaseModel, Field

from app.db.models import Allergen, MenuItem
from app.db.mongo import tenant_menu
from app.db.repository import MenuRepository

_ASYNC_ONLY = "Menu tools are async-only; invoke the agent with ainvoke/astream."

VALID_ALLERGENS = sorted(a.value for a in Allergen)
PAGE_SIZE = 8


def _repo() -> MenuRepository:
    return MenuRepository(tenant_menu())


def allergen_name(name: str) -> str:
    """'Peanut' and 'peanuts' are one allergen; anything less certain is left
    as it is, to be refused."""
    name = name.strip().lower()
    return name + "s" if name + "s" in VALID_ALLERGENS else name


def _line(item: MenuItem) -> str:
    """One dish, one line: what a customer needs to choose and to stay safe."""
    tags = item.dietary.labels()
    tags.append(
        f"contains {', '.join(sorted(item.allergens))}"
        if item.allergens
        else "no declared allergens"
    )
    line = f"{item.name} — £{item.price:.2f} ({'; '.join(tags)})"
    return line + (" [unavailable today]" if not item.is_available else "")


class FindDishesInput(BaseModel):
    query: str | None = Field(
        default=None,
        description="A dish name or keyword, e.g. 'bibimbap', 'chicken', 'tofu'.",
    )
    category: str | None = Field(
        default=None, description="Only this menu category, e.g. 'Rice Bowls'."
    )
    exclude_allergens: list[str] | None = Field(
        default=None,
        description="Allergens to avoid. Valid values: "
        + ", ".join(VALID_ALLERGENS)
        + ".",
    )
    vegetarian: bool = False
    vegan: bool = False
    gluten_free: bool = False
    halal: bool = False
    max_price: float | None = Field(default=None, description="In GBP.")
    min_price: float | None = Field(default=None, description="In GBP.")
    popular_only: bool = False
    detail: Literal["summary", "full"] = Field(
        default="summary",
        description="'full' adds each dish's description. Use it when the customer "
        "is choosing between a few dishes.",
    )
    offset: int = Field(default=0, ge=0, description="Skip this many results (paging).")


class FindDishesTool(BaseTool):
    name: str = "find_dishes"
    description: str = (
        "Find dishes on our menu with exact prices, dietary labels, allergens and "
        "availability, from the menu database. Use it for ANY question about which "
        "dishes we have: a named dish, a category, a price limit, a diet, or "
        "allergens to avoid. Arguments combine, so 'vegan, under £6, no sesame' is "
        "one call. ALWAYS use it for allergy questions, never search_knowledge. "
        "With no arguments it lists the menu categories."
    )
    args_schema: type[BaseModel] = FindDishesInput

    def _run(self, **kwargs: object) -> str:
        raise NotImplementedError(_ASYNC_ONLY)

    async def _arun(
        self,
        query: str | None = None,
        category: str | None = None,
        exclude_allergens: list[str] | None = None,
        detail: str = "summary",
        offset: int = 0,
        **flags: object,
    ) -> str:
        repo = _repo()
        filters = {k: v for k, v in flags.items() if v not in (None, False)}

        if not (query or category or exclude_allergens or filters):
            categories = await repo.list_categories()
            names = ", ".join(c.name for c in categories) or "none configured"
            return f"Menu categories: {names}. Ask with a category or a filter."

        if exclude_allergens:
            exclude_allergens = [allergen_name(a) for a in exclude_allergens]
            unknown = [a for a in exclude_allergens if a not in VALID_ALLERGENS]
            if unknown:
                # Refuse rather than ignore: silently dropping an unrecognised
                # allergen would return dishes containing it.
                return (
                    f"Unrecognised allergen(s): {', '.join(unknown)}. Valid values: "
                    f"{', '.join(VALID_ALLERGENS)}. Ask the customer which they mean; "
                    "if it isn't on the list, advise them to phone the restaurant."
                )

        criteria = {
            "query": query,
            "category": category,
            "exclude_allergens": exclude_allergens,
            **filters,
        }
        given = {k: v for k, v in criteria.items() if v}
        items = await repo.find_items(**given)
        described = ", ".join(f"{k}={v}" for k, v in given.items())

        if not items:
            return (
                f"No dishes match {described}. Try relaxing one filter, or call "
                "find_dishes with no arguments to see the categories."
            )

        page = items[offset : offset + PAGE_SIZE]
        lines = [f"{len(items)} dish(es) match {described}:"]
        for item in page:
            lines.append("• " + _line(item))
            if detail == "full" and item.description:
                lines.append(f"    {item.description}")
        remaining = len(items) - offset - len(page)
        if remaining > 0:
            lines.append(
                f"…and {remaining} more: call again with offset={offset + len(page)}."
            )
        if exclude_allergens:
            lines.append(
                "Our kitchen is shared, so traces cannot be guaranteed absent: "
                "advise anyone with a severe allergy to phone the restaurant."
            )
        return "\n".join(lines)


class RestaurantInfoInput(BaseModel):
    """No arguments — returns the single active location."""


class RestaurantInfoTool(BaseTool):
    name: str = "get_restaurant_info"
    description: str = (
        "Get the restaurant's address, phone number, opening hours, delivery radius, "
        "minimum order value and delivery fee. Use for 'where are you', 'when do you "
        "open', 'do you deliver to me' and 'what is the minimum order'. It has no "
        "payment, refund or ordering policies: those are in search_knowledge."
    )
    args_schema: type[BaseModel] = RestaurantInfoInput

    def _run(self) -> str:
        raise NotImplementedError(_ASYNC_ONLY)

    async def _arun(self) -> str:
        restaurant = await _repo().get_restaurant()
        if restaurant is None:
            return "No restaurant record is configured."

        lines = [
            restaurant.name,
            f"Address: {restaurant.address.one_line()}",
            f"Phone: {restaurant.phone}",
            "",
            "Opening hours:",
        ]
        lines.extend(
            f"  {day.capitalize():<10} {hours.open} - {hours.close}"
            for day, hours in restaurant.opening_hours.items()
        )
        lines.extend(
            [
                "",
                # :g so a whole-number radius reads "5 km", not "5.0 km".
                f"Delivery radius: {restaurant.delivery_radius:g} km",
                f"Minimum order:   £{restaurant.minimum_order:.2f}",
                f"Delivery fee:    £{restaurant.delivery_fee:.2f}",
            ]
        )
        return "\n".join(lines)
