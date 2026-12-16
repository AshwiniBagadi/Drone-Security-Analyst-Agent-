"""Time interpretation for questions, in the PROPERTY timezone, from an injected reference time.

Nothing here reads a clock: ``now`` is always passed in, so every result is reproducible.
Periods are calendar-based at the property (e.g. 'yesterday' = the previous local day), never the
computer's UTC date. All results are aware datetimes; stored data is UTC, so ranges are converted
by the query layer.
"""

from datetime import date, datetime, time, timedelta
from zoneinfo import ZoneInfo

from aeris.models.common import AerisModel
from aeris.storage.queries import local_day_bounds

PERIODS = ("today", "yesterday", "this_morning", "last_7_days", "last_week")


class TimeRange(AerisModel):
    start: datetime
    end: datetime
    label: str  # how the request was interpreted, shown to the user

    def describe(self, tz_name: str) -> dict[str, str]:
        tz = ZoneInfo(tz_name)
        return {
            "label": self.label,
            "start_local": self.start.astimezone(tz).isoformat(),
            "end_local": self.end.astimezone(tz).isoformat(),
            "start_utc": self.start.astimezone(ZoneInfo("UTC")).isoformat(),
            "end_utc": self.end.astimezone(ZoneInfo("UTC")).isoformat(),
            "timezone": tz_name,
        }


def _day(day: date, tz_name: str, label: str) -> TimeRange:
    start, end = local_day_bounds(day, tz_name)
    return TimeRange(start=start, end=end, label=label)


def property_today(now: datetime, tz_name: str) -> date:
    if now.tzinfo is None or now.utcoffset() is None:
        raise ValueError("the reference time must be timezone-aware")
    return now.astimezone(ZoneInfo(tz_name)).date()


def parse_instant(value: str, tz_name: str, *, end_of_day: bool = False) -> datetime:
    """ISO text -> aware datetime. A value WITHOUT an offset is property-local time (stated in
    the tool description); a date-only value means that local day (start, or end if asked)."""
    text = value.strip()
    if not text:
        raise ValueError("empty time value")
    try:
        if len(text) == 10:
            day = date.fromisoformat(text)
            start, end = local_day_bounds(day, tz_name)
            return end if end_of_day else start
        moment = datetime.fromisoformat(text)
    except ValueError as exc:
        raise ValueError(f"cannot read '{value}' as an ISO date or date-time") from exc
    if moment.tzinfo is None:
        return moment.replace(tzinfo=ZoneInfo(tz_name))
    return moment


def resolve_period(period: str, now: datetime, tz_name: str) -> TimeRange:
    """A named period, or an ISO date (YYYY-MM-DD) meaning that property-local day."""
    today = property_today(now, tz_name)
    key = period.strip().lower()
    if key == "today":
        return _day(today, tz_name, f"today ({today.isoformat()}, property time)")
    if key == "yesterday":
        d = today - timedelta(days=1)
        return _day(d, tz_name, f"yesterday ({d.isoformat()}, property time)")
    if key == "this_morning":
        start, _ = local_day_bounds(today, tz_name)
        noon = datetime.combine(today, time(12, 0), tzinfo=ZoneInfo(tz_name))
        return TimeRange(
            start=start,
            end=noon - timedelta(microseconds=1),
            label=f"this morning (00:00-12:00 on {today.isoformat()}, property time)",
        )
    if key == "last_7_days":
        first = today - timedelta(days=6)
        start, _ = local_day_bounds(first, tz_name)
        _, end = local_day_bounds(today, tz_name)
        return TimeRange(
            start=start,
            end=end,
            label=f"the last 7 days ({first.isoformat()} to {today.isoformat()}, property time)",
        )
    if key == "last_week":  # previous calendar week, Monday to Sunday
        monday = today - timedelta(days=today.weekday() + 7)
        sunday = monday + timedelta(days=6)
        start, _ = local_day_bounds(monday, tz_name)
        _, end = local_day_bounds(sunday, tz_name)
        return TimeRange(
            start=start,
            end=end,
            label=f"last week (Monday {monday.isoformat()} to Sunday {sunday.isoformat()})",
        )
    try:
        d = date.fromisoformat(key)
    except ValueError as exc:
        raise ValueError(
            f"unknown period '{period}'; use one of {', '.join(PERIODS)} or a YYYY-MM-DD date"
        ) from exc
    return _day(d, tz_name, f"{d.isoformat()} (property time)")


def resolve_range(
    period: str | None,
    start: str | None,
    end: str | None,
    now: datetime,
    tz_name: str,
) -> TimeRange | None:
    """Combine the three ways of asking for a time range. None = no time filter."""
    if period is not None and (start is not None or end is not None):
        raise ValueError("give either 'period' or 'start'/'end', not both")
    if period is not None:
        return resolve_period(period, now, tz_name)
    if start is None and end is None:
        return None
    lo = parse_instant(start, tz_name) if start is not None else None
    hi = parse_instant(end, tz_name, end_of_day=True) if end is not None else None
    if lo is not None and hi is not None and hi < lo:
        raise ValueError("'end' is earlier than 'start'")
    far_past = datetime(1970, 1, 1, tzinfo=ZoneInfo("UTC"))
    far_future = datetime(9999, 1, 1, tzinfo=ZoneInfo("UTC"))
    label = f"from {start or 'the beginning'} to {end or 'the end'} (naive values = property time)"
    return TimeRange(start=lo or far_past, end=hi or far_future, label=label)
