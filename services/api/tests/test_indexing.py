"""Parsing CDC and document messages into chunk operations (no broker, no DB)."""

import json
from datetime import UTC, datetime

from app.indexing.apply import collapse
from app.indexing.ops import ChunkOp, from_cdc, from_doc

ITEM_ID = "6b0c8a0b35048ea2c5030e0c"


class StubCategories:
    def get(self, category_id):
        return {"cat-sides": "Sides"}.get(category_id)


def cdc(**overrides) -> bytes:
    """A Debezium event after ExtractNewDocumentState, as seen on menu.cdc.v1."""
    doc = {
        "_id": ITEM_ID,
        "name": "Kimchi",
        "description": "House-fermented napa cabbage",
        "price": 2.5,
        "category": "cat-sides",
        "dietary": {"isVegan": True, "isGlutenFree": True},
        "allergens": [],
        "isAvailable": True,
        "__deleted": False,
        "__op": "u",
        "__collection": "menuitems",
        "__source_ts_ms": 1796652950171,
    }
    doc.update(overrides)
    return json.dumps(doc).encode()


def test_menu_update_becomes_an_upsert_with_the_rendered_passage():
    op = from_cdc(cdc(), "banchan", StubCategories())
    assert op.op == "upsert"
    assert op.chunk_id == f"menu:{ITEM_ID}"
    assert "Price: £2.50" in op.content
    assert "Category: Sides" in op.content
    assert op.changed_at == datetime.fromtimestamp(1796652950.171, UTC)


def test_menu_delete_becomes_a_delete():
    op = from_cdc(cdc(__deleted=True, __op="d"), "banchan", StubCategories())
    assert op.op == "delete" and op.chunk_id == f"menu:{ITEM_ID}"


def test_restaurant_document_is_indexed_as_a_restaurant():
    value = json.dumps(
        {
            "_id": "r1",
            "name": "Banchan West Drayton",
            "address": {"line1": "121 Faling Lane", "postcode": "UB7 8AG"},
            "__deleted": False,
            "__collection": "restaurants",
            "__source_ts_ms": 1796652950171,
        }
    ).encode()
    op = from_cdc(value, "banchan", StubCategories())
    assert op.chunk_id == "restaurant:r1" and op.doc_type == "restaurant"
    assert "UB7 8AG" in op.content


def test_doc_record_maps_field_for_field():
    op = from_doc(
        {
            "tenant_id": "banchan",
            "doc_id": "kb:faq.md#0",
            "op": "upsert",
            "doc_type": "knowledge",
            "source": "FAQ",
            "content": "We open at 11.",
            "metadata": {"file": "faq.md"},
            "emitted_at": datetime(2026, 12, 7, tzinfo=UTC),
        }
    )
    assert op == ChunkOp(
        "banchan",
        "kb:faq.md#0",
        "upsert",
        "knowledge",
        "FAQ",
        "We open at 11.",
        {"file": "faq.md"},
        datetime(2026, 12, 7, tzinfo=UTC),
    )


def test_collapse_keeps_the_last_op_per_chunk():
    a1 = ChunkOp("banchan", "menu:a", "upsert", content="v1")
    b = ChunkOp("banchan", "menu:b", "upsert", content="b")
    a2 = ChunkOp("banchan", "menu:a", "delete")
    assert collapse([a1, b, a2]) == [a2, b]


def test_same_chunk_id_in_two_tenants_is_not_collapsed():
    ops = [ChunkOp("banchan", "kb:x", "upsert"), ChunkOp("seoulbird", "kb:x", "upsert")]
    assert len(collapse(ops)) == 2
