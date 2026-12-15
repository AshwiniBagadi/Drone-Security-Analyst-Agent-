"""Timezone helpers and the property configuration."""

from datetime import UTC, datetime, timedelta

import pytest
from pydantic import ValidationError

from aeris.config import LoiteringRule, PropertyConfig, load_config
from aeris.timeutil import local_date, to_local
from tests.conftest import ROOT

CONFIG = load_config(ROOT / "config" / "property.json")


def utc(*args):
    return datetime(*args, tzinfo=UTC)


def test_property_timezone_is_kolkata():
    assert CONFIG.timezone == "Asia/Kolkata"


def test_to_local_converts_without_changing_the_instant():
    moment = utc(2025, 1, 16, 18, 15)
    local = to_local(moment, "Asia/Kolkata")
    assert local == moment  # same instant
    assert local.utcoffset() == timedelta(hours=5, minutes=30)
    assert (local.day, local.hour, local.minute) == (16, 23, 45)


def test_local_date_changes_at_local_midnight_not_utc_midnight():
    assert local_date(utc(2025, 1, 16, 18, 29, 59), "Asia/Kolkata").isoformat() == "2025-01-16"
    assert local_date(utc(2025, 1, 16, 18, 30, 0), "Asia/Kolkata").isoformat() == "2025-01-17"
    # Same two instants fall on one UTC date: the two calendars genuinely differ.
    assert utc(2025, 1, 16, 18, 29, 59).date() == utc(2025, 1, 16, 18, 30, 0).date()


def test_local_date_can_differ_in_the_other_direction():
    assert local_date(utc(2025, 1, 16, 0, 10), "Asia/Kolkata").isoformat() == "2025-01-16"
    assert local_date(utc(2025, 1, 15, 23, 59), "America/New_York").isoformat() == "2025-01-15"
    assert local_date(utc(2025, 1, 16, 3, 0), "America/New_York").isoformat() == "2025-01-15"


def test_naive_datetime_is_refused_not_reinterpreted():
    with pytest.raises(ValueError):
        to_local(datetime(2025, 1, 16, 18, 15), "Asia/Kolkata")  # noqa: DTZ001
    with pytest.raises(ValueError):
        local_date(datetime(2025, 1, 16, 18, 15), "Asia/Kolkata")  # noqa: DTZ001


def test_unknown_timezone_is_rejected():
    data = CONFIG.model_dump(mode="json") | {"timezone": "Mars/Olympus"}
    with pytest.raises(ValidationError):
        PropertyConfig.model_validate(data)


def test_config_values_and_derived_gap_limit():
    m = CONFIG.monitoring
    assert (m.expected_frame_interval_s, m.gap_grace_period_s, m.gap_limit_s) == (1200, 300, 1500)
    assert (m.loitering.threshold_s, m.loitering.max_sighting_spacing_s) == (300, 180)
    assert [z.value for z in m.restricted_zone.zones] == ["warehouse"]
    assert "unknown" not in [t.value for t in m.restricted_zone.object_types]
    assert m.restricted_zone.min_confidence == 0.6


def test_config_rejects_bad_values():
    base = CONFIG.model_dump(mode="json")
    for path, bad in [
        (("monitoring", "expected_frame_interval_s"), 0),
        (("monitoring", "gap_grace_period_s"), -1),
        (("monitoring", "loitering", "threshold_s"), 0),
        (("monitoring", "restricted_zone", "min_confidence"), 1.5),
    ]:
        data = json_copy(base)
        node = data
        for key in path[:-1]:
            node = node[key]
        node[path[-1]] = bad
        with pytest.raises(ValidationError):
            PropertyConfig.model_validate(data)


def test_loitering_spacing_must_be_below_threshold():
    with pytest.raises(ValidationError):
        LoiteringRule(
            zones=["main_gate"],
            object_types=["person"],
            threshold_s=300,
            max_sighting_spacing_s=300,
        )


def json_copy(obj):
    import json

    return json.loads(json.dumps(obj))
