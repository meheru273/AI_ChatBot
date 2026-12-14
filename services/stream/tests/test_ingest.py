from datetime import UTC, datetime
from pathlib import Path

from stream.ingest.fsa import to_alert
from stream.ingest.knowledge import knowledge_docs
from stream.ingest.supplier_pdfs import supplier_docs

REPO = Path(__file__).resolve().parents[3]

# Trimmed from the live API response for FSA-AA-56-2026 (2026-12-04).
FSA_ITEM = {
    "notation": "FSA-AA-56-2026",
    "title": "Pladis recalls 2 varieties of McVities Penguin Bites (undeclared milk)",
    "created": "2026-12-04",
    "modified": "2026-12-04T14:45:54.435Z",
    "type": [
        "http://data.food.gov.uk/food-alerts/def/AA",
        "http://data.food.gov.uk/food-alerts/def/Alert",
    ],
    "reportingBusiness": {"commonName": "Pladis"},
    "alertURL": "https://alerts.food.gov.uk/news-alerts/alert/fsa-aa-56-2026",
    "problem": [
        {
            "riskStatement": "Milk\nThese products contain milk.",
            "allergen": [{"label": "Milk"}],
        }
    ],
    "productDetails": [
        {"productName": "Penguin Bites Lightly Salted"},
        {"productName": "Penguin Bites Salt & Vinegar"},
    ],
}


def test_fsa_item_is_flattened_into_the_contract():
    alert = to_alert(FSA_ITEM)
    assert alert["alert_id"] == "FSA-AA-56-2026"
    assert alert["alert_type"] == "AA"
    assert alert["allergens"] == ["Milk"]
    assert alert["products"] == [
        "Penguin Bites Lightly Salted",
        "Penguin Bites Salt & Vinegar",
    ]
    assert alert["modified"] == datetime(2026, 12, 4, 14, 45, 54, 435000, tzinfo=UTC)
    assert alert["business"] == "Pladis"


def test_fsa_item_without_allergens_or_business():
    item = {**FSA_ITEM, "problem": [], "type": [{"@id": "x/def/PRIN"}]}
    item.pop("reportingBusiness")
    alert = to_alert(item)
    assert alert["alert_type"] == "PRIN"
    assert alert["allergens"] == [] and alert["business"] is None


def test_knowledge_chunk_ids_are_stable_across_runs():
    folder = REPO / "services/api/data/knowledge"
    first = [d.doc_id for d in knowledge_docs(folder, "banchan")]
    assert first == [d.doc_id for d in knowledge_docs(folder, "banchan")]
    assert all(i.startswith("kb:") for i in first)


def test_every_supplier_pdf_yields_its_allergen_section():
    docs = supplier_docs(REPO / "data/supplier_docs", "banchan")
    assert len(docs) == 7
    assert all("Allergens" in d.content and "Used in" in d.content for d in docs)
    hotteok = next(d for d in docs if "hotteok" in d.doc_id)
    assert "Peanuts" in hotteok.content
