"""Zone-state reconstruction: what is established, what is unknown, what is a gap."""

from datetime import timedelta

import pytest

from aeris.models.common import Zone
from aeris.reasoning import ZoneStateKind as K
from aeris.reasoning.models import IntervalKind, SampleState
from tests.unit.ingestion_builders import T0, ts  # noqa: F401
from tests.unit.reasoning_builders import EMPTY, PERSON, f, run


def at(seconds):
    return T0 + timedelta(seconds=seconds)


def tl(rr, zone):
    return rr.timeline(Zone(zone))


def test_explicit_empty_frame_is_an_empty_sample():
    _, _, rr = run([f("E1", 0, "garage", EMPTY)])
    s = tl(rr, "garage").samples[0]
    assert s.state is SampleState.OBSERVED_EMPTY and s.frame_id == "E1"
    assert tl(rr, "garage").state_at(at(0)).kind is K.OBSERVED_EMPTY


def test_detection_frame_is_objects_observed_and_proves_nothing_about_absence():
    _, _, rr = run([f("E1", 0, "garage", EMPTY), f("P1", 600, "garage", PERSON)])
    t = tl(rr, "garage")
    assert t.samples[1].state is SampleState.OBJECTS_OBSERVED
    assert t.intervals[0].kind is IntervalKind.UNRESOLVED  # empty -> occupied: no claim
    assert t.state_at(at(300)).kind is K.UNKNOWN


def test_zone_never_observed():
    _, _, rr = run([f("E1", 0, "garage", EMPTY)])
    t = tl(rr, "warehouse")
    assert t.never_observed and t.samples == [] and t.intervals == []
    assert t.state_at(at(0)).kind is K.NEVER_OBSERVED
    assert not tl(rr, "garage").never_observed


def test_monitoring_gap_is_never_filled_with_empty():
    _, _, rr = run([f("E1", 0, "garage", EMPTY), f("E2", 2000, "garage", EMPTY)])
    t = tl(rr, "garage")
    assert t.intervals[0].kind is IntervalKind.MONITORING_GAP and t.intervals[0].gap_id
    s = t.state_at(at(1000))
    assert s.kind is K.MONITORING_GAP and s.frame_ids == ["E1", "E2"]
    assert rr.events == []  # no empty period across the gap


def test_empty_intervals_before_and_after_a_gap_stay_separate():
    frames = [f(f"E{i}", t, "garage", EMPTY) for i, t in enumerate([0, 600, 2500, 3100])]
    _, _, rr = run(frames)
    periods = [e for e in rr.events if e.type.value == "zone_empty_period"]
    assert [(e.start_time, e.end_time) for e in periods] == [(at(0), at(600)), (at(2500), at(3100))]
    assert tl(rr, "garage").state_at(at(1500)).kind is K.MONITORING_GAP
    assert tl(rr, "garage").state_at(at(300)).kind is K.EMPTY_BETWEEN_SAMPLES


@pytest.mark.parametrize(
    ("delta", "kind"), [(1200, "empty_span"), (1500, "empty_span"), (1501, "monitoring_gap")]
)
def test_sparse_samples_use_the_configured_limit_strictly(delta, kind):
    _, _, rr = run([f("E1", 0, "garage", EMPTY), f("E2", delta, "garage", EMPTY)])
    assert tl(rr, "garage").intervals[0].kind.value == kind


def test_multiple_objects_in_a_zone_are_one_objects_observed_sample():
    _, _, rr = run([f("M1", 0, "garage", "A person is standing next to a blue van.")])
    s = tl(rr, "garage").samples[0]
    assert s.state is SampleState.OBJECTS_OBSERVED and len(s.observation_ids) == 2


def test_inconclusive_frame_breaks_an_empty_period_and_is_not_empty():
    frames = [
        f("E1", 0, "garage", EMPTY),
        f("X", 300, "garage", "Fog."),
        f("E2", 600, "garage", EMPTY),
    ]
    _, _, rr = run(frames)
    t = tl(rr, "garage")
    assert t.samples[1].state is SampleState.INCONCLUSIVE
    assert t.state_at(at(300)).kind is K.INCONCLUSIVE
    assert [e for e in rr.events if e.type.value == "zone_empty_period"] == []


def test_uncertain_detection_is_neither_empty_nor_confirmed():
    desc = "Something that may be a person is visible near the gate."
    frames = [
        f("E1", 0, "garage", EMPTY),
        f("U", 300, "garage", desc),
        f("E2", 600, "garage", EMPTY),
    ]
    _, _, rr = run(frames)
    assert tl(rr, "garage").samples[1].state is SampleState.UNCERTAIN
    assert tl(rr, "garage").state_at(at(300)).kind is K.UNCERTAIN
    assert [e for e in rr.events if e.type.value == "zone_empty_period"] == []


def test_before_first_and_after_last_frame_state_is_unknown():
    _, _, rr = run([f("E1", 600, "garage", EMPTY), f("E2", 1200, "garage", EMPTY)])
    assert tl(rr, "garage").state_at(at(0)).kind is K.UNKNOWN
    assert tl(rr, "garage").state_at(at(5000)).kind is K.UNKNOWN


def test_a_missing_frame_is_not_a_sample():
    frames = [f("E1", 0, "garage", EMPTY), f("E3", 1200, "garage", EMPTY)]  # E2 never arrived
    _, _, rr = run(frames)
    assert len(tl(rr, "garage").samples) == 2


def test_drone_wide_missing_sequence_blocks_an_empty_span_across_it():
    # sequence 3 is missing; its zone is unknown, so it could have been a garage frame
    frames = [
        f("G1", 0, "garage", EMPTY, seq=1),
        f("P1", 100, "parking_lot", EMPTY, seq=2),
        f("G2", 300, "garage", EMPTY, seq=4),
    ]
    ing, _, rr = run(frames)
    assert [g.gap.missing_sequences for g in ing.gaps] == [[3]]
    iv = tl(rr, "garage").intervals[0]
    assert iv.kind is IntervalKind.UNRESOLVED and iv.drone_gap_ids == ["GAP-SEQ-D1-3"]
    assert [e for e in rr.events if e.type.value == "zone_empty_period"] == []
    assert tl(rr, "garage").state_at(at(150)).kind is K.UNKNOWN
