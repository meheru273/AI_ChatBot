"""Tests for the agent's tools.

The menu tool is the safety-critical one: an allergen filter that silently
does the wrong thing is worse than one that fails loudly.
"""

from __future__ import annotations

import pytest

from app.db.models import Category, Dietary, MenuItem, Restaurant
from app.tools.menu import PAGE_SIZE, VALID_ALLERGENS, FindDishesTool, RestaurantInfoTool


def make_item(name: str, price: float, allergens: list[str] | None = None, **kwargs):
    return MenuItem(
        _id=f"id-{name}",
        name=name,
        description=kwargs.pop("description", f"{name} description"),
        price=price,
        category_name=kwargs.pop("category_name", "Sides"),
        allergens=allergens or [],
        dietary=kwargs.pop("dietary", Dietary()),
        **kwargs,
    )


class FakeRepo:
    """Records the arguments it was called with, so routing can be asserted."""

    def __init__(self, items=None, categories=None, restaurant=None):
        self.items = items if items is not None else []
        self.categories = categories or []
        self.restaurant = restaurant
        self.find_kwargs = None

    async def find_items(self, **kwargs):
        self.find_kwargs = kwargs
        return self.items

    async def list_categories(self):
        return self.categories

    async def get_restaurant(self):
        return self.restaurant


@pytest.fixture
def patch_repo(monkeypatch):
    def _install(repo: FakeRepo) -> FakeRepo:
        monkeypatch.setattr("app.tools.menu._repo", lambda: repo)
        return repo

    return _install


async def find(**args) -> str:
    return await FindDishesTool().arun(args)


# --------------------------------------------------------------------------
# find_dishes
# --------------------------------------------------------------------------


async def test_reports_price_dietary_labels_and_allergens(patch_repo):
    vegan = Dietary(isVegan=True, isVegetarian=True)
    patch_repo(
        FakeRepo(items=[make_item("Bibimbap", 9.5, ["eggs", "sesame"], dietary=vegan)])
    )

    result = await find(query="bibimbap")

    assert "Bibimbap — £9.50" in result
    assert "contains eggs, sesame" in result
    assert "vegan" in result.lower()


async def test_combines_name_category_and_filters_in_one_query(patch_repo):
    repo = patch_repo(FakeRepo(items=[make_item("Kimchi", 2.5)]))

    await find(query="kim", category="Sides", vegan=True, max_price=6.0)

    assert repo.find_kwargs == {
        "query": "kim",
        "category": "Sides",
        "vegan": True,
        "max_price": 6.0,
    }


async def test_no_arguments_lists_the_categories(patch_repo):
    cats = [Category(_id="1", name="Rice Bowls"), Category(_id="2", name="Sides")]
    repo = patch_repo(FakeRepo(categories=cats))

    result = await find()

    assert "Rice Bowls" in result and "Sides" in result
    assert repo.find_kwargs is None


async def test_no_match_says_how_to_widen_the_search(patch_repo):
    patch_repo(FakeRepo(items=[]))
    result = await find(query="sushi")
    assert "No dishes match" in result
    assert "relaxing one filter" in result


async def test_flags_unavailable_dishes(patch_repo):
    patch_repo(FakeRepo(items=[make_item("Mandu", 6.0, isAvailable=False)]))
    assert "unavailable today" in await find(query="mandu")


async def test_full_detail_adds_descriptions(patch_repo):
    item = make_item("Japchae", 8.0, description="Glass noodles with vegetables")
    patch_repo(FakeRepo(items=[item]))

    assert "Glass noodles" not in await find(query="japchae")
    assert "Glass noodles" in await find(query="japchae", detail="full")


async def test_long_results_are_paged_with_a_next_offset(patch_repo):
    items = [make_item(f"Dish {i}", 5.0 + i) for i in range(PAGE_SIZE + 3)]
    patch_repo(FakeRepo(items=items))

    first = await find(max_price=50.0)
    second = await find(max_price=50.0, offset=PAGE_SIZE)

    assert "Dish 0" in first and f"Dish {PAGE_SIZE}" not in first
    assert f"offset={PAGE_SIZE}" in first
    assert f"Dish {PAGE_SIZE}" in second and "more" not in second


async def test_passes_normalised_allergens_to_the_repository(patch_repo):
    repo = patch_repo(FakeRepo(items=[make_item("Kimchi", 2.5)]))

    await find(exclude_allergens=["  SESAME ", "Gluten"])

    assert repo.find_kwargs["exclude_allergens"] == ["sesame", "gluten"]


async def test_refuses_an_unrecognised_allergen_and_lists_the_valid_ones(patch_repo):
    repo = patch_repo(FakeRepo(items=[make_item("Kimchi", 2.5)]))

    result = await find(exclude_allergens=["shellfish"])

    # Never silently dropped: that would return dishes containing it.
    assert repo.find_kwargs is None
    assert "Unrecognised allergen" in result
    assert "crustaceans" in result and "phone the restaurant" in result


async def test_warns_about_cross_contamination_on_allergen_queries(patch_repo):
    patch_repo(FakeRepo(items=[make_item("Kimchi", 2.5)]))
    assert "traces cannot be guaranteed" in await find(exclude_allergens=["nuts"])


async def test_valid_allergens_match_the_uk_regulated_fourteen():
    assert len(VALID_ALLERGENS) == 14
    assert {"celery", "crustaceans", "molluscs", "lupin", "sulphites"} <= set(
        VALID_ALLERGENS
    )


# --------------------------------------------------------------------------
# get_restaurant_info
# --------------------------------------------------------------------------


async def test_restaurant_info_reports_hours_and_delivery_terms(patch_repo):
    patch_repo(
        FakeRepo(
            restaurant=Restaurant(
                _id="r1",
                name="Banchan West Drayton",
                address={"line1": "121 Faling Lane", "postcode": "UB7 8AG"},
                phone="+44 20 7123 4567",
                openingHours={"monday": {"open": "11:00", "close": "22:00"}},
                minimumOrder=10,
                deliveryFee=2.99,
                deliveryRadius=5,
            )
        )
    )

    result = await RestaurantInfoTool().arun({})

    assert "UB7 8AG" in result
    assert "11:00 - 22:00" in result
    assert "£10.00" in result
    assert "£2.99" in result
    assert "5 km" in result


async def test_restaurant_info_handles_a_missing_record(patch_repo):
    patch_repo(FakeRepo(restaurant=None))
    assert "No restaurant record" in await RestaurantInfoTool().arun({})


# --------------------------------------------------------------------------
# knowledge tool
# --------------------------------------------------------------------------


async def test_knowledge_tool_returns_passages_with_sources(monkeypatch, vector_store):
    from app.rag.retrievers.faiss import FaissRetriever
    from app.tools.knowledge import SearchKnowledgeTool

    retriever = FaissRetriever(vector_store)
    monkeypatch.setattr("app.tools.knowledge.get_retriever", lambda: retriever)

    result = await SearchKnowledgeTool().arun({"query": "what is gochujang"})

    assert "Gochujang" in result
    assert "source:" in result


async def test_knowledge_tool_degrades_when_no_index_is_built(monkeypatch):
    from app.tools.knowledge import SearchKnowledgeTool

    monkeypatch.setattr("app.tools.knowledge.get_retriever", lambda: None)

    result = await SearchKnowledgeTool().arun({"query": "anything"})

    assert "not built" in result
    # Points the model at the tools that still work.
    assert "find_dishes" in result


# --------------------------------------------------------------------------
# registry
# --------------------------------------------------------------------------


def test_concierge_sees_exactly_five_tools():
    from app.tools import get_tool_names

    assert get_tool_names() == [
        "find_dishes",
        "get_restaurant_info",
        "search_knowledge",
        "web_search",
        "read_webpage",
    ]


def test_customers_never_hold_sales_or_ordering_tools():
    from app.tools import tools_for

    names = {t.name for t in tools_for("customer")}
    assert not names & {"sales_report", "check_stock", "create_purchase_order"}


def test_manager_starts_small_and_can_discover_the_rest():
    from app.tools import core_tools, discoverable_tools

    core = [t.name for t in core_tools("manager")]
    assert core == ["search_knowledge", "read_skill", "find_tools"]
    assert {"sales_report", "check_stock", "create_purchase_order"} <= {
        t.name for t in discoverable_tools("manager")
    }


def test_tool_names_are_unique_within_every_role():
    from app.tools import tools_for

    for role in ("customer", "member", "staff", "manager"):
        names = [t.name for t in tools_for(role)]
        assert len(names) == len(set(names)), role


def test_system_prompt_documents_only_real_tools():
    """The old prompt described a tool signature that did not exist."""
    from app.agent.prompts import get_system_prompt
    from app.tools import get_tool_names

    prompt = get_system_prompt()
    for name in get_tool_names():
        assert name in prompt, f"{name} is registered but absent from the prompt"
