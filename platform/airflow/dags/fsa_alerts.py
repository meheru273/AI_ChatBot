"""Poll the FSA Food Alerts API hourly and publish new alerts to Kafka.

Why Airflow and not a Kafka consumer: the source is an HTTP API that has to be
*asked*, on a schedule, with retries and a record of every run. That is batch
orchestration. What happens to an alert afterwards is real-time, so it's Kafka's.

Backfill: trigger manually with {"since": "2026-01-01"} to publish history.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from airflow.sdk import Asset, Param, dag, task

FSA_ALERTS = Asset("kafka://alerts.fsa.v1")
# Re-read an hour before the interval: an alert modified at 10:59 but published
# by the API at 11:01 is not lost. Consumers dedupe on (alert_id, modified).
OVERLAP = timedelta(hours=1)


@dag(
    schedule="@hourly",
    start_date=datetime(2026, 12, 1, tzinfo=UTC),
    catchup=False,
    max_active_runs=1,
    params={
        "since": Param(
            None, type=["null", "string"], description="ISO date to backfill from"
        )
    },
    tags=["ingest", "kafka"],
)
def fsa_alerts():
    @task(outlets=[FSA_ALERTS], retries=3, retry_delay=timedelta(minutes=2))
    def poll_and_publish(**context) -> int:
        from stream.ingest.fsa import fetch_alerts, publish_alerts

        backfill = context["params"].get("since")
        if backfill:
            since = datetime.fromisoformat(backfill).replace(tzinfo=UTC)
        else:
            # Manual runs have no data interval; fall back to the last hour.
            start = context.get("data_interval_start") or datetime.now(UTC)
            since = start - OVERLAP
        alerts = fetch_alerts(since)
        print(f"{len(alerts)} alert(s) modified since {since.isoformat()}")
        return publish_alerts(alerts)

    poll_and_publish()


fsa_alerts()
