"""Schema evolution, checked offline with fastavro's resolution rules.

The registry enforces the same rules (BACKWARD: a new reader must read old
data); these tests show why the rules are what they are.
"""

import io
import json

import pytest
from fastavro import parse_schema, schemaless_reader, schemaless_writer
from fastavro.read import SchemaResolutionError

from stream.contracts import REVIEWS

OLD = json.loads(REVIEWS.schema)
REVIEW = {
    "review_id": "3f2b7a8e-0000-4000-8000-000000000000",
    "tenant_id": "banchan",
    "branch_id": "3f2b7a8e-0000-4000-8000-000000000001",
    "order_id": None,
    "posted_at": 1_764_000_000_000,
    "rating": 5,
    "text": "Great",
}


def _evolved(field: dict) -> dict:
    schema = json.loads(json.dumps(OLD))
    schema["fields"].append(field)
    return schema


def _read_old_data_with(reader_schema: dict) -> dict:
    buf = io.BytesIO()
    schemaless_writer(buf, parse_schema(OLD), REVIEW)
    buf.seek(0)
    return schemaless_reader(buf, parse_schema(OLD), parse_schema(reader_schema))


def test_adding_a_field_with_a_default_is_backward_compatible():
    reader = _evolved({"name": "language", "type": "string", "default": "en"})
    assert _read_old_data_with(reader)["language"] == "en"


def test_adding_a_field_without_a_default_breaks_old_data():
    reader = _evolved({"name": "language", "type": "string"})
    with pytest.raises(SchemaResolutionError):
        _read_old_data_with(reader)
