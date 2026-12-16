"""Phase 9: time interpretation in the property timezone from an injected reference time."""

from datetime import UTC, datetime, timedelta

import pytest

from aeris.agent.timeparse import (
    parse_instant,
    property_today,
    resolve_period,
    resolve_range,
)
from tests.unit.agent_builders import NOW, NOW_AFTER_LOCAL_MIDNIGHT, TZ


def utc(r):
    return r.start.astimezone(UTC), r.end.astimezone(UTC)


def test_property_date_is_not_the_utc_date():
    assert NOW_AFTER_LOCAL_MIDNIGHT.date().isoformat() == "2025-01-16"  # UTC says 16th
    assert (
        property_today(NOW_AFTER_LOCAL_MIDNIGHT, TZ).isoformat() == "2025-01-17"
    )  # property: 17th


def test_today_and_yesterday_use_property_midnight_and_convert_to_utc():
    today = resolve_period("today", NOW_AFTER_LOCAL_MIDNIGHT, TZ)
    start, end = utc(today)
    assert start == datetime(2025, 1, 16, 18, 30, tzinfo=UTC)  # 00:00 IST
    assert end == datetime(2025, 1, 17, 18, 29, 59, 999999, tzinfo=UTC)  # 23:59:59.999999 IST
    yest = resolve_period("yesterday", NOW_AFTER_LOCAL_MIDNIGHT, TZ)
    assert utc(yest) == (
        datetime(2025, 1, 15, 18, 30, tzinfo=UTC),
        datetime(2025, 1, 16, 18, 29, 59, 999999, tzinfo=UTC),
    )
    assert yest.end < today.start and today.start - yest.end == timedelta(microseconds=1)
    assert "property time" in today.label


def test_this_morning_last_7_days_and_last_week():
    morning = resolve_period("this_morning", NOW, TZ)  # Sat 2025-01-18 14:30 IST
    assert utc(morning)[0] == datetime(2025, 1, 17, 18, 30, tzinfo=UTC)
    assert morning.end.astimezone().utcoffset() is not None
    assert morning.end - morning.start == timedelta(hours=12) - timedelta(microseconds=1)
    week = resolve_period("last_7_days", NOW, TZ)
    assert (
        week.start.date().isoformat() == "2025-01-12"
        and week.end.date().isoformat() == "2025-01-18"
    )
    last = resolve_period("last_week", NOW, TZ)  # Saturday 18th -> Monday 6th .. Sunday 12th
    assert last.start.date().isoformat() == "2025-01-06"
    assert last.end.date().isoformat() == "2025-01-12" and last.start.weekday() == 0


def test_iso_date_means_that_property_local_day():
    r = resolve_period("2025-01-16", NOW, TZ)
    assert utc(r)[0] == datetime(2025, 1, 15, 18, 30, tzinfo=UTC)
    assert r.end - r.start == timedelta(days=1) - timedelta(microseconds=1)


def test_explicit_range_naive_is_property_time_aware_is_kept():
    r = resolve_range(None, "2025-01-16T23:30", "2025-01-17T00:30", NOW, TZ)  # crosses midnight
    assert utc(r) == (
        datetime(2025, 1, 16, 18, 0, tzinfo=UTC),
        datetime(2025, 1, 16, 19, 0, tzinfo=UTC),
    )
    aware = resolve_range(None, "2025-01-16T18:00:00+00:00", "2025-01-16T19:00:00Z", NOW, TZ)
    assert utc(aware) == utc(r)


def test_date_only_end_is_the_end_of_that_local_day():
    r = resolve_range(None, "2025-01-16", "2025-01-17", NOW, TZ)
    assert r.start.astimezone(UTC) == datetime(2025, 1, 15, 18, 30, tzinfo=UTC)
    assert r.end.astimezone(UTC) == datetime(2025, 1, 17, 18, 29, 59, 999999, tzinfo=UTC)


def test_open_ended_ranges_and_no_filter():
    assert resolve_range(None, None, None, NOW, TZ) is None
    only_start = resolve_range(None, "2025-01-16T12:00", None, NOW, TZ)
    assert only_start.end.year == 9999 and "the end" in only_start.label


@pytest.mark.parametrize(
    ("period", "start", "end"),
    [
        ("tomorrow", None, None),
        ("last month", None, None),
        ("", None, None),
        ("today", "2025-01-16", None),
        (None, "not a date", None),
        (None, "2025-13-45", None),
        (None, "2025-01-17T10:00", "2025-01-17T09:00"),
        (None, "", None),
    ],
)
def test_unreliable_time_requests_are_rejected_not_guessed(period, start, end):
    with pytest.raises(ValueError):
        resolve_range(period, start, end, NOW, TZ)


def test_naive_reference_time_is_refused():
    with pytest.raises(ValueError, match="timezone-aware"):
        resolve_period("today", datetime(2025, 1, 18, 9, 0), TZ)


def test_parse_instant_handles_offsets_and_space_free_dates():
    assert parse_instant("2025-01-16T18:00:00+05:30", TZ).utcoffset() == timedelta(
        hours=5, minutes=30
    )
    assert parse_instant("2025-01-16", TZ).hour == 0
