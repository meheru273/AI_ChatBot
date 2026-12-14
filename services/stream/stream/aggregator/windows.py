"""Tumbling-window assignment. Pure functions, so they test without Kafka."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

WINDOW = timedelta(minutes=15)


def window_start(ts: datetime, size: timedelta = WINDOW) -> datetime:
    """Floor an event time to the start of its window, in UTC.

    Windows are aligned to the epoch, so 12:07 falls in [12:00, 12:15) no matter
    when the consumer started or how late the event arrived.
    """
    ts = ts.astimezone(UTC)
    epoch = datetime(1970, 1, 1, tzinfo=UTC)
    return ts - ((ts - epoch) % size)
