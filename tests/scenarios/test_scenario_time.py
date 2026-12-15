"""Timezone handling in the scenario data: stored in UTC, local only for display/local rules."""

import json
import re

import pytest

from aeris.config import load_config
from aeris.datasets import load_raw_scenario
from aeris.timeutil import local_date, to_local
from tests.conftest import ROOT, SCENARIOS

TZ = load_config(ROOT / "config" / "property.json").timezone
ISO = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}")


def _iso_strings(node):
    if isinstance(node, str) and ISO.match(node):
        yield node
    elif isinstance(node, dict):
        for v in node.values():
            yield from _iso_strings(v)
    elif isinstance(node, list):
        for v in node:
            yield from _iso_strings(v)


@pytest.mark.parametrize("name", SCENARIOS)
def test_every_stored_timestamp_is_explicit_utc(name, data_dir):
    for folder in ("raw", "annotations"):
        doc = json.loads((data_dir / folder / f"{name}.json").read_text("utf-8"))
        stamps = list(_iso_strings(doc))
        assert stamps and all(s.endswith("Z") for s in stamps), (folder, name)


@pytest.mark.parametrize("name", SCENARIOS)
def test_loaded_timestamps_have_zero_utc_offset(name, data_dir):
    raw = load_raw_scenario(data_dir / "raw" / f"{name}.json")
    stamps = [f.timestamp for f in raw.frames] + [t.timestamp for t in raw.telemetry]
    assert all(s.tzinfo is not None and s.utcoffset().total_seconds() == 0 for s in stamps)


def _frame(raw, frame_id):
    return next(f for f in raw.frames if f.frame_id == frame_id)


def test_scenario_times_are_not_silently_local(data_dir):
    """UTC 08:30 is 14:00 in Kolkata; the files hold the former, the story is told in the latter."""
    a = load_raw_scenario(data_dir / "raw" / "scenario_a_normal.json")
    first = _frame(a, "A-F001").timestamp
    assert (first.hour, first.minute) == (8, 30)
    assert (to_local(first, TZ).hour, to_local(first, TZ).minute) == (14, 0)
    c = load_raw_scenario(data_dir / "raw" / "scenario_c_edge_cases.json")
    local = to_local(_frame(c, "C-F001").timestamp, TZ)
    assert (local.hour, local.minute, local.day) == (9, 0, 18)


def test_scenario_b_crosses_local_midnight_but_not_the_utc_date(data_dir):
    raw = load_raw_scenario(data_dir / "raw" / "scenario_b_security.json")
    stamps = [f.timestamp for f in raw.frames]
    assert {s.date().isoformat() for s in stamps} == {"2025-01-16"}  # UTC date never changes
    assert {local_date(s, TZ).isoformat() for s in stamps} == {"2025-01-16", "2025-01-17"}
    first = to_local(_frame(raw, "B-F001").timestamp, TZ)
    assert (first.day, first.hour, first.minute) == (16, 23, 45)
    trigger = to_local(_frame(raw, "B-F016").timestamp, TZ)  # the loitering alert frame
    assert (trigger.day, trigger.hour, trigger.minute) == (17, 0, 11)
