from datetime import UTC, datetime, timedelta, timezone

from stream.aggregator.windows import window_start


def test_floors_to_the_quarter_hour():
    assert window_start(datetime(2026, 12, 5, 12, 7, 31, tzinfo=UTC)) == datetime(
        2026, 12, 5, 12, 0, tzinfo=UTC
    )


def test_boundary_belongs_to_the_window_it_starts():
    ts = datetime(2026, 12, 5, 12, 15, tzinfo=UTC)
    assert window_start(ts) == ts


def test_other_timezones_are_normalised_to_utc():
    bst = timezone(timedelta(hours=1))
    assert window_start(datetime(2026, 6, 1, 13, 20, tzinfo=bst)) == datetime(
        2026, 6, 1, 12, 15, tzinfo=UTC
    )
