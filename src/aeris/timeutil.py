"""Timezone helpers. Timestamps are stored in UTC; use these for display/local rules only."""

from datetime import date, datetime
from zoneinfo import ZoneInfo


def to_local(moment: datetime, tz_name: str) -> datetime:
    """Convert an aware timestamp to the named timezone (same instant, local wall clock)."""
    if moment.tzinfo is None or moment.utcoffset() is None:
        raise ValueError("refusing to convert a naive datetime; timestamps must be timezone-aware")
    return moment.astimezone(ZoneInfo(tz_name))


def local_date(moment: datetime, tz_name: str) -> date:
    """The calendar date at the property when ``moment`` happened."""
    return to_local(moment, tz_name).date()
