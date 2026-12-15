"""Candidate events: uncertain interpretations kept apart from confirmed events."""

from datetime import timedelta

import pytest

from aeris.models.event import EventTiming as ET
from aeris.reasoning import CandidateType as CT
from aeris.reasoning import UncertaintyReason as UR
from tests.unit.ingestion_builders import T0
from tests.unit.reasoning_builders import EMPTY, PERSON, SUV, f, run

MAYBE = "Something that may be a person is visible near the gate."
BLUE = "A blue SUV is parked here."


def at(seconds):
    return T0 + timedelta(seconds=seconds)


def cands(rr, type_=None):
    return [c for c in rr.candidate_events if type_ is None or c.candidate_type is type_]


def confirmed_signature(rr):
    return [
        (e.type, e.zone, e.start_time, e.end_time, e.timing, e.observation_ids) for e in rr.events
    ]


# -- creation, reasons, evidence, timing -------------------------------------------------------
def test_uncertain_observation_creates_a_possible_entry_with_reasons_and_evidence():
    _, _, rr = run([f("U1", 100, "main_gate", MAYBE)])
    (c,) = rr.candidate_events
    assert c.candidate_id == "CAND-001" and c.candidate_type is CT.POSSIBLE_ZONE_ENTRY
    assert c.zone.value == "main_gate" and c.object_type.value == "person"
    assert (c.timing, c.start_time, c.end_time) == (ET.FIRST_SEEN, at(100), at(100))
    assert c.observation_ids == ["OBS-U1-01"] and c.frame_ids == ["U1"]
    assert c.frame_timestamps == [at(100)]
    assert c.uncertainty_reasons == [UR.LOW_CONFIDENCE]
    assert "below the uncertainty threshold 0.6" in c.uncertainty_detail
    assert "no confirmed event" in c.not_confirmed_because
    assert c.min_observation_confidence == 0.3 and c.entity_hypothesis_ids == []
    assert c.local_start.endswith("+05:30")
    assert any("not an identity claim" in x for x in c.caveats)


def test_candidates_stay_out_of_the_confirmed_collections():
    _, _, rr = run([f("U1", 100, "main_gate", MAYBE), f("E1", 280, "main_gate", EMPTY)])
    assert rr.events == [] and rr.entities == [] and rr.evidence == []
    assert len(rr.candidate_events) == 2
    assert not any(c.candidate_id.startswith("EV-") for c in rr.candidate_events)
    assert rr.summary.candidate_events == 2 and rr.summary.events == {}
    assert rr.loitering_findings == [] and rr.restricted_zone_findings == []


def test_possible_exit_needs_a_following_explicit_empty_frame_and_has_a_window():
    _, _, rr = run([f("U1", 100, "main_gate", MAYBE), f("E1", 280, "main_gate", EMPTY)])
    (ex,) = cands(rr, CT.POSSIBLE_ZONE_EXIT)
    assert (ex.timing, ex.start_time, ex.end_time) == (ET.WITHIN_WINDOW, at(100), at(280))
    assert ex.frame_ids == ["U1", "E1"] and ex.observation_ids == ["OBS-U1-01", "OBS-E1-01"]
    assert ex.candidate_type.event_type.value == "zone_exit"


def test_no_possible_exit_when_the_next_frame_is_not_empty_or_absent():
    assert cands(run([f("U1", 100, "main_gate", MAYBE)])[2], CT.POSSIBLE_ZONE_EXIT) == []
    rr = run([f("U1", 100, "main_gate", MAYBE), f("P1", 280, "main_gate", PERSON)])[2]
    assert cands(rr, CT.POSSIBLE_ZONE_EXIT) == []
    rr = run([f("U1", 100, "main_gate", MAYBE), f("X", 280, "main_gate", "Fog.")])[2]
    assert cands(rr, CT.POSSIBLE_ZONE_EXIT) == []


def test_monitoring_gap_after_the_sighting_blocks_the_exit_and_leaves_a_caveat():
    _, _, rr = run([f("U1", 0, "main_gate", MAYBE), f("E1", 2000, "main_gate", EMPTY)])
    assert cands(rr, CT.POSSIBLE_ZONE_EXIT) == []
    (entry,) = cands(rr)
    assert any("monitoring gap" in x and "no possible exit" in x for x in entry.caveats)


def test_drone_wide_gap_is_a_caveat_on_overlapping_candidates():
    frames = [f("U1", 0, "main_gate", MAYBE, seq=1), f("X", 100, "garage", EMPTY, seq=2),
              f("E1", 280, "main_gate", EMPTY, seq=4)]  # fmt: skip
    ing, _, rr = run(frames)
    (ex,) = cands(rr, CT.POSSIBLE_ZONE_EXIT)
    assert ex.overlapping_gap_ids == [ing.gaps[0].gap.gap_id]
    assert any("drone-wide gap" in x for x in ex.caveats)


def test_consecutive_close_uncertain_sightings_make_one_possible_dwell_not_many_entries():
    frames = [f(f"U{i}", i * 90, "main_gate", MAYBE) for i in range(3)]
    _, _, rr = run(frames)
    assert [c.candidate_type for c in rr.candidate_events] == [
        CT.POSSIBLE_ZONE_ENTRY,
        CT.POSSIBLE_DWELL,
    ]
    dwell = cands(rr, CT.POSSIBLE_DWELL)[0]
    assert dwell.timing is ET.SAMPLED_SPAN and dwell.frame_ids == ["U0", "U1", "U2"]
    assert (dwell.start_time, dwell.end_time) == (at(0), at(180))
    assert rr.events == [] and rr.loitering_findings == []  # uncertain sightings never loiter


def test_distant_uncertain_sightings_are_separate_candidates():
    frames = [f("U1", 0, "main_gate", MAYBE), f("U2", 500, "main_gate", MAYBE)]
    rr = run(frames)[2]
    assert [c.candidate_type for c in rr.candidate_events] == [CT.POSSIBLE_ZONE_ENTRY] * 2


# -- insufficient evidence -----------------------------------------------------------------------
@pytest.mark.parametrize(
    "desc", ["Something is moving near the gate.", "Fog.", PERSON, EMPTY, "A motorcycle is parked."]
)
def test_no_candidate_when_evidence_is_insufficient_or_the_sighting_is_certain(desc):
    # unknown type, inconclusive, certain detection, explicit empty, unsupported type
    assert run([f("A", 0, "main_gate", desc)])[2].candidate_events == []


def test_missing_frames_produce_no_candidates():
    _, _, rr = run([f("F1", 0, "main_gate", EMPTY, seq=1), f("F3", 100, "garage", EMPTY, seq=3)])
    assert rr.candidate_events == []


# -- ambiguity ---------------------------------------------------------------------------------
def test_ambiguous_association_gives_a_possible_presence_not_an_entry():
    frames = [f("F1", 0, "main_gate", BLUE), f("F2", 0, "garage", BLUE),
              f("F3", 60, "parking_lot", BLUE)]  # fmt: skip
    _, _, rr = run(frames)
    (c,) = rr.candidate_events
    assert c.candidate_type is CT.POSSIBLE_PRESENCE and c.candidate_type.event_type is None
    assert c.uncertainty_reasons == [UR.AMBIGUOUS_ASSOCIATION]
    assert c.entity_hypothesis_ids == ["ENT-001", "ENT-002"]  # hypotheses, not a claim
    assert c.frame_ids == ["F3"] and c.zone.value == "parking_lot"
    assert "cannot be decided" in c.not_confirmed_because
    entries = {e.zone.value for e in rr.events if e.type.value == "zone_entry"}
    assert entries == {"main_gate", "garage"}  # the third sighting produced no confirmed event
    assert c.min_observation_confidence is None  # unscored: nothing is invented


# -- isolation, determinism ----------------------------------------------------------------------
def test_confirmed_events_are_unchanged_by_uncertain_neighbours():
    base = [f("P1", 0, "garage", SUV), f("P2", 60, "garage", SUV), f("E1", 600, "garage", EMPTY)]
    with_noise = base + [f("U1", 100, "main_gate", MAYBE), f("E2", 280, "main_gate", EMPTY)]
    a, b = run(base)[2], run(with_noise)[2]
    assert confirmed_signature(a) == [s for s in confirmed_signature(b) if s[1].value == "garage"]
    assert a.candidate_events == [] and len(b.candidate_events) == 2


def test_duplicate_delivery_does_not_duplicate_candidates():
    once = run([f("U1", 100, "main_gate", MAYBE), f("E1", 280, "main_gate", EMPTY)])[2]
    twice = run([f("U1", 100, "main_gate", MAYBE), f("U1", 100, "main_gate", MAYBE),
                 f("E1", 280, "main_gate", EMPTY)])[2]  # fmt: skip
    assert once.candidate_events == twice.candidate_events


def test_out_of_order_delivery_gives_the_same_candidates():
    ordered = run([f("U1", 100, "main_gate", MAYBE), f("E1", 280, "main_gate", EMPTY)])[2]
    shuffled = run([f("E1", 280, "main_gate", EMPTY), f("U1", 100, "main_gate", MAYBE)])[2]
    assert ordered.candidate_events == shuffled.candidate_events


def test_candidate_creation_is_deterministic():
    frames = [f("U1", 100, "main_gate", MAYBE), f("E1", 280, "main_gate", EMPTY)]
    assert run(frames)[2] == run(frames)[2]
