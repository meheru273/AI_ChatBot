"""Fetch UK Food Standards Agency alerts (public, keyless, OGL v3).

The API is documented as beta; checked live on 2026-12-07: `since` filters on
the `modified` timestamp, so an updated alert comes back again with a later
`modified`. Consumers treat (alert_id, modified) as the identity of a version.

Replay past alerts by id, for drills and tests:

    uv run python -m stream.ingest.fsa FSA-FAFA-03-2026
"""

from __future__ import annotations

import sys
from datetime import UTC, datetime

import httpx

from stream.contracts import FSA_ALERTS
from stream.kafka.clients import make_producer
from stream.kafka.serde import AvroCodec

API = "https://data.food.gov.uk/food-alerts/id"
PAGE = 100


def fetch_alerts(since: datetime) -> list[dict]:
    """Every alert modified since `since`, oldest first, in the FsaAlert shape."""
    params = {
        "since": since.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "_limit": PAGE,
        "_sort": "modified",
    }
    items, offset = [], 0
    with httpx.Client(timeout=30) as client:
        while True:
            resp = client.get(API, params={**params, "_offset": offset})
            resp.raise_for_status()
            page = resp.json().get("items", [])
            items.extend(page)
            if len(page) < PAGE:
                return [to_alert(i) for i in items]
            offset += PAGE


def fetch_alert(alert_id: str) -> dict:
    """One alert by its FSA notation, to replay a past one."""
    resp = httpx.get(f"{API}/{alert_id}", timeout=30)
    resp.raise_for_status()
    return to_alert(resp.json()["items"][0])


def to_alert(item: dict) -> dict:
    """Flatten the API's linked-data shape into our contract.

    The single-alert endpoint gives links as {"@id": ...} where the list
    endpoint gives plain strings.
    """
    types = [
        t.rsplit("/", 1)[-1] if isinstance(t, str) else t["@id"].rsplit("/", 1)[-1]
        for t in item.get("type", [])
    ]
    problems = item.get("problem", [])
    return {
        "alert_id": item["notation"],
        "alert_type": next((t for t in types if t != "Alert"), "Alert"),
        "title": item["title"],
        "created": item["created"],
        "modified": datetime.fromisoformat(item["modified"].replace("Z", "+00:00")),
        "business": (item.get("reportingBusiness") or {}).get("commonName"),
        "allergens": sorted(
            {a["label"] for p in problems for a in p.get("allergen", [])}
        ),
        "products": [
            p["productName"]
            for p in item.get("productDetails", [])
            if p.get("productName")
        ],
        "risk_statement": next(
            (p["riskStatement"] for p in problems if p.get("riskStatement")), None
        ),
        "url": url["@id"] if isinstance(url := item.get("alertURL"), dict) else url,
    }


def publish_alerts(alerts: list[dict]) -> int:
    """Produce alerts to alerts.fsa.v1, keyed by alert id (versions stay in order)."""
    producer, codec = make_producer(), AvroCodec(FSA_ALERTS)
    for alert in alerts:
        producer.produce(FSA_ALERTS.topic, codec.encode(alert), alert["alert_id"])
    producer.flush()
    return len(alerts)


if __name__ == "__main__":
    print(publish_alerts([fetch_alert(a) for a in sys.argv[1:]]), "alert(s) published")
