"""Boundary tests for the rule definitions (executable spec; see tests/reference_rules.py)."""

from datetime import UTC, datetime, timedelta

import pytest

from aeris.config import load_config
from aeris.models import ObjectType, Zone
from tests import reference_rules as ref
from tests.conftest import ROOT

RULES = load_config(ROOT / "config" / "property.json").monitoring
LOITER = RULES.loitering  # threshold 300 s, sighting spacing tolerance 180 s
T0 = datetime(2025, 1, 16, 18, 35, tzinfo=UTC)


def at(*seconds):
    return [T0 + timedelta(seconds=s) for s in seconds]


def triggers(*seconds):
    return ref.loitering_triggers(at(*seconds), LOITER.threshold_s, LOITER.max_sighting_spacing_s)


# ---- loitering: duration vs threshold ----------------------------------------------------
def test_duration_below_threshold_does_not_trigger():
    assert triggers(0, 100, 200, 299) == []


def test_duration_exactly_at_threshold_triggers():
    assert triggers(0, 100, 200, 300) == [3]


def test_duration_above_threshold_triggers_once_at_the_first_crossing():
    assert triggers(0, 100, 200, 301) == [3]
    assert triggers(0, 100, 200, 300, 400, 500) == [3]  # later sightings add nothing


# ---- loitering: sparse observations cannot prove continuous presence ---------------------
def test_sparse_sightings_do_not_establish_presence():
    assert triggers(0, 400) == []  # 400 s apart, though the span is over 300 s
    assert triggers(0, 200, 400, 600) == []  # 200 s apart > 180 s tolerance
    assert ref.span_timing(at(0, 400), LOITER.max_sighting_spacing_s) == "estimated_span"


def test_spacing_tolerance_boundary():
    assert triggers(0, 180, 360) == [2]  # exactly at tolerance: continuous
    assert triggers(0, 181, 362) == []  # one second over: not proven
    assert ref.span_timing(at(0, 180, 360), 180) == "sampled_span"
    assert ref.span_timing(at(0, 181, 362), 180) == "estimated_span"


def test_a_sparse_hole_starts_a_new_run():
    # 0..240 (short), then a 600 s hole, then another short run: neither run reaches 300 s.
    assert triggers(0, 120, 240, 840, 960, 1080) == []
    # Two separate long runs each fire once.
    assert triggers(0, 120, 240, 360, 960, 1080, 1200, 1320) == [3, 7]


# ---- loitering: repeated observations must not duplicate alerts --------------------------
def test_repeated_sightings_raise_one_alert_per_run():
    assert len(triggers(*range(0, 601, 60))) == 1
    assert triggers(*range(0, 601, 60)) == [5]


def test_duplicate_deliveries_of_the_same_sighting_change_nothing():
    assert triggers(0, 0, 100, 100, 200, 300, 300, 300) == triggers(0, 100, 200, 300) == [3]


def test_scenario_b_numbers():
    # Local 00:05, 00:07, 00:09, 00:11, 00:12:30 at the gate: fires at the fourth sighting (360 s).
    assert triggers(0, 120, 240, 360, 450) == [3]
    assert triggers(0, 120, 240) == []  # 240 s at B-F015: not yet


# ---- monitoring-gap tolerance ------------------------------------------------------------
@pytest.mark.parametrize(
    ("spacing", "is_gap"),
    [(1200, False), (1201, False), (1400, False), (1500, False), (1501, True), (3000, True)],
)
def test_gap_boundaries_with_grace(spacing, is_gap):
    gaps = ref.zone_gaps(at(0, spacing), RULES.expected_frame_interval_s, RULES.gap_grace_period_s)
    assert bool(gaps) is is_gap


@pytest.mark.parametrize(("spacing", "is_gap"), [(1200, False), (1201, True)])
def test_gap_boundary_without_grace(spacing, is_gap):
    assert bool(ref.zone_gaps(at(0, spacing), 1200, 0)) is is_gap


def test_gap_between_frames_is_reported_with_its_bounds():
    assert ref.zone_gaps(at(0, 600, 2200), 1200, 300) == [(at(600)[0], at(2200)[0])]


def test_missing_sequences_are_reported_separately_from_zone_gaps():
    assert ref.missing_sequences([1, 2, 4, 7]) == [3, 5, 6]
    assert ref.missing_sequences([5, 5, 6]) == []  # duplicate delivery is not a missing frame


# ---- restricted-zone rule ----------------------------------------------------------------
@pytest.mark.parametrize(
    ("zone", "kind", "confidence", "expected"),
    [
        (Zone.WAREHOUSE, ObjectType.PERSON, None, True),  # unscored is not uncertain
        (Zone.WAREHOUSE, ObjectType.PERSON, 0.6, True),  # exactly at the minimum
        (Zone.WAREHOUSE, ObjectType.PERSON, 0.59, False),  # low confidence: not definitive
        (Zone.WAREHOUSE, ObjectType.SUV, 0.9, True),
        (Zone.WAREHOUSE, ObjectType.VEHICLE, None, True),  # partially visible vehicle counts
        (Zone.WAREHOUSE, ObjectType.UNKNOWN, 0.9, False),  # type unknown: not applicable
        (Zone.MAIN_GATE, ObjectType.PERSON, 0.9, False),  # not a restricted zone
        (Zone.GARAGE, ObjectType.TRUCK, 0.9, False),
    ],
)
def test_restricted_zone_rule(zone, kind, confidence, expected):
    assert ref.restricted_zone_applies(RULES.restricted_zone, zone, kind, confidence) is expected
