"""Event inference, loitering and restricted-zone findings, evidence, ordering and determinism."""

import random
from datetime import timedelta

import pytest

from aeris.ingestion import ingest_raw
from aeris.models.common import ObjectType as OT
from aeris.models.event import EventTiming as ET
from aeris.perception import MockPerceiver, perceive_report
from aeris.reasoning import reason
from aeris.reasoning.models import ExitStatus
from tests.reference_rules import loitering_triggers, restricted_zone_applies
from tests.unit.ingestion_builders import T0, config
from tests.unit.reasoning_builders import EMPTY, PERSON, SUV, events_of, f, run

GATE_PERSON = "A person is standing near the gate."


def at(seconds):
    return T0 + timedelta(seconds=seconds)


# -- entry / exit / dwell ------------------------------------------------------------------------
def test_arrival_is_a_first_seen_entry_with_evidence():
    _, _, rr = run([f("E0", 0, "main_gate", EMPTY), f("P1", 120, "main_gate", PERSON)])
    (entry,) = events_of(rr, "zone_entry")
    assert (entry.timing, entry.start_time, entry.end_time) == (ET.FIRST_SEEN, at(120), at(120))
    ev = rr.evidence_for(entry.event_id)
    assert ev.frame_ids == ["P1"] and ev.frame_timestamps == [at(120)]
    assert ev.observation_ids == entry.observation_ids == ["OBS-P1-01"]
    assert "no later than" in ev.timing_note


def test_departure_is_a_window_between_last_sighting_and_the_confirming_empty_frame():
    frames = [f("P1", 0, "main_gate", PERSON), f("P2", 60, "main_gate", PERSON),
              f("E1", 600, "main_gate", EMPTY)]  # fmt: skip
    _, _, rr = run(frames)
    (ex,) = events_of(rr, "zone_exit")
    assert (ex.timing, ex.start_time, ex.end_time) == (ET.WITHIN_WINDOW, at(60), at(600))
    assert rr.evidence_for(ex.event_id).frame_ids == ["P2", "E1"]
    assert rr.visits[0].exit_status is ExitStatus.CONFIRMED


def test_no_exit_without_a_later_empty_frame():
    _, _, rr = run([f("P1", 0, "main_gate", PERSON)])
    assert events_of(rr, "zone_exit") == []
    assert rr.visits[0].exit_status is ExitStatus.NO_CONFIRMING_FRAME


def test_disappearing_across_a_monitoring_gap_infers_no_exit():
    _, _, rr = run([f("P1", 0, "main_gate", PERSON), f("E1", 2000, "main_gate", EMPTY)])
    assert events_of(rr, "zone_exit") == []
    assert rr.visits[0].exit_status is ExitStatus.GAP_BEFORE_CONFIRMATION


def test_another_objects_frame_does_not_confirm_absence():
    # the next frame shows a different thing (a van); absence of the person is not established
    frames = [f("P1", 0, "main_gate", PERSON), f("V1", 600, "main_gate", "A white van is parked.")]
    _, _, rr = run(frames)
    assert events_of(rr, "zone_exit") == []


def test_exit_after_a_non_empty_frame_uses_the_first_later_empty_frame():
    frames = [f("P1", 0, "main_gate", PERSON), f("V1", 300, "main_gate", "A white van is parked."),
              f("E1", 600, "main_gate", EMPTY)]  # fmt: skip
    _, _, rr = run(frames)
    (ex,) = [e for e in events_of(rr, "zone_exit") if e.entity_ids == ["ENT-001"]]
    assert (ex.start_time, ex.end_time) == (at(0), at(600))


def test_resighted_before_any_empty_frame_gives_no_exit():
    frames = [
        f("S1", 0, "main_gate", SUV),
        f("S2", 60, "garage", SUV),
        f("S3", 120, "main_gate", SUV),
    ]
    _, _, rr = run(frames)
    assert [v.zone.value for v in rr.visits] == ["main_gate", "garage", "main_gate"]
    assert rr.visits[0].exit_status is ExitStatus.RESIGHTED
    assert events_of(rr, "zone_exit") == []
    assert len(events_of(rr, "zone_entry")) == 3  # the vehicle was elsewhere in between


def test_dwell_sampled_when_sightings_are_close_estimated_when_sparse_single_has_none():
    close = [f("S1", 0, "garage", SUV), f("S2", 180, "garage", SUV)]
    (d,) = events_of(run(close)[2], "dwell")
    assert d.timing is ET.SAMPLED_SPAN and (d.start_time, d.end_time) == (at(0), at(180))
    sparse = [f("S1", 0, "garage", SUV), f("S2", 181, "garage", SUV)]
    rr = run(sparse)[2]
    (d,) = events_of(rr, "dwell")
    assert d.timing is ET.ESTIMATED_SPAN
    assert any("estimate" in c for c in rr.evidence_for(d.event_id).caveats)
    assert events_of(run([f("S1", 0, "garage", SUV)])[2], "dwell") == []


def test_empty_zone_period_needs_two_consecutive_empty_frames():
    _, _, rr = run([f("E1", 0, "garage", EMPTY)])
    assert events_of(rr, "zone_empty_period") == []
    _, _, rr = run([f(f"E{i}", i * 600, "garage", EMPTY) for i in range(4)])
    (p,) = events_of(rr, "zone_empty_period")
    assert (p.timing, p.entity_ids, p.start_time, p.end_time) == (
        ET.SAMPLED_SPAN,
        [],
        at(0),
        at(1800),
    )
    assert len(rr.evidence_for(p.event_id).frame_ids) == 4


def test_uncertain_observation_produces_no_event_and_no_entity():
    desc = "Something that may be a person is visible near the gate."
    _, _, rr = run([f("U1", 0, "main_gate", desc), f("E1", 300, "main_gate", EMPTY)])
    assert rr.events == [] and rr.entities == []
    assert rr.summary.not_associable_observations == 1


def test_unknown_object_type_produces_no_event():
    _, _, rr = run([f("X1", 0, "main_gate", "Something is moving near the gate.")])
    assert rr.events == [] and rr.entities == []


def test_repeated_frames_produce_no_duplicate_events():
    frames = [f("P1", 0, "main_gate", PERSON), f("P1", 0, "main_gate", PERSON),
              f("E1", 600, "main_gate", EMPTY)]  # fmt: skip
    _, _, rr = run(frames)
    assert len(events_of(rr, "zone_entry")) == 1 and len(events_of(rr, "zone_exit")) == 1


# -- loitering ---------------------------------------------------------------------------------
def person_frames(offsets, zone="main_gate"):
    return [f(f"P{i}", t, zone, GATE_PERSON) for i, t in enumerate(offsets)]


@pytest.mark.parametrize(
    ("offsets", "trigger"),
    [
        ([0, 100, 200, 299], None),  # below threshold
        ([0, 100, 200, 300], 300),  # exactly at threshold (inclusive)
        ([0, 120, 240, 360], 360),  # above: first sighting at/over the threshold
        ([0, 120, 240, 360, 480], 360),  # repeated sightings: still one finding
        ([0, 90], None),
    ],
)
def test_loitering_threshold_boundaries_and_single_finding(offsets, trigger):
    _, _, rr = run(person_frames(offsets))
    got = [(f_.trigger_time) for f_ in rr.loitering_findings]
    assert got == ([] if trigger is None else [at(trigger)])
    if trigger:
        finding = rr.loitering_findings[0]
        assert finding.duration_s == trigger and finding.threshold_s == 300
        dwell = next(e for e in rr.events if e.event_id == finding.dwell_event_id)
        assert (
            dwell.type.value == "dwell"
            and finding.observation_ids[-1] == finding.trigger_observation_id
        )


def test_sparse_sightings_cannot_loiter():
    # 200 s apart (> 180 s continuity): never the same continuous run, however long in total
    _, _, rr = run(person_frames([0, 200, 400, 600, 800]))
    assert rr.loitering_findings == []
    assert events_of(rr, "dwell") == []  # not even associated


def test_loitering_applies_only_to_the_configured_zone_and_type():
    assert run(person_frames([0, 100, 200, 300], zone="garage"))[2].loitering_findings == []
    van = [
        f(f"V{i}", t, "main_gate", "A white van is parked.")
        for i, t in enumerate([0, 100, 200, 300])
    ]
    assert run(van)[2].loitering_findings == []


def test_loitering_does_not_cross_an_empty_frame():
    frames = (
        person_frames([0, 100, 200])
        + [f("E", 250, "main_gate", EMPTY)]
        + [f(f"Q{i}", t, "main_gate", GATE_PERSON) for i, t in enumerate([300, 400, 500])]
    )
    assert run(frames)[2].loitering_findings == []  # 200 s + 200 s, never 300 s in one stay


@pytest.mark.parametrize("seed", range(12))
def test_loitering_matches_the_reference_rule_on_random_sightings(seed):
    rng = random.Random(seed)
    offsets, t = [], 0
    for _ in range(rng.randint(2, 9)):
        offsets.append(t)
        t += rng.choice([30, 90, 120, 180, 181, 240])
    rr = run(person_frames(offsets))[2]
    rule = config().monitoring.loitering
    # past the continuity limit a new entity starts; the reference starts a new run there
    times = [at(o) for o in offsets]
    expected = [
        times[i] for i in loitering_triggers(times, rule.threshold_s, rule.max_sighting_spacing_s)
    ]
    assert [x.trigger_time for x in rr.loitering_findings] == expected


# -- restricted zone ---------------------------------------------------------------------------
def test_person_entering_the_restricted_zone_qualifies_with_an_entry_event():
    _, _, rr = run(
        [f("W1", 0, "warehouse", "A person enters the warehouse through the side door.")]
    )
    (finding,) = rr.restricted_zone_findings
    assert finding.qualifies and finding.entry_event_id
    entry = next(e for e in rr.events if e.event_id == finding.entry_event_id)
    assert entry.type.value == "zone_entry" and entry.zone.value == "warehouse"


def test_only_the_entry_not_every_later_sighting_is_evaluated():
    frames = [f(f"W{i}", i * 60, "warehouse", "A person is walking inside.") for i in range(3)]
    assert len(run(frames)[2].restricted_zone_findings) == 1


@pytest.mark.parametrize(
    "desc", ["A white van is parked.", "A red car is parked.", "A grey truck is parked."]
)
def test_vehicles_qualify_in_the_restricted_zone(desc):
    assert run([f("W1", 0, "warehouse", desc)])[2].restricted_zone_findings[0].qualifies


def test_unknown_and_uncertain_objects_do_not_qualify_and_say_why():
    _, _, rr = run([f("W1", 0, "warehouse", "Something is moving inside.")])
    (u,) = rr.restricted_zone_findings
    assert not u.qualifies and "not applicable" in u.reason and u.entry_event_id is None
    desc = "Something that may be a person is visible inside."
    (c,) = run([f("W2", 0, "warehouse", desc)])[2].restricted_zone_findings
    assert not c.qualifies and "below min_confidence" in c.reason and c.confidence == 0.3


def test_non_restricted_zone_has_no_findings():
    assert run([f("G1", 0, "garage", PERSON)])[2].restricted_zone_findings == []


@pytest.mark.parametrize(
    "desc",
    [
        "A person is walking inside.",
        "A red car is parked.",
        "A blue SUV is parked.",
        "A grey truck is parked.",
        "A white van is parked.",
        "A vehicle is parked.",
        "Something that may be a person is visible inside.",  # confidence 0.3 < 0.6
        "Something is moving inside.",  # unknown type
        "A motorcycle is parked.",  # unsupported type -> unknown
    ],
)
def test_restricted_zone_findings_agree_with_the_reference_rule(desc):
    _, _, rr = run([f("W1", 0, "warehouse", desc)])
    rule = config().monitoring.restricted_zone
    (finding,) = rr.restricted_zone_findings
    has_entry = finding.entry_event_id is not None
    reference = restricted_zone_applies(rule, finding.zone, finding.object_type, finding.confidence)
    assert finding.qualifies == (reference and has_entry)
    assert finding.qualifies == (
        finding.object_type is not OT.UNKNOWN and finding.confidence is None
    )


# -- evidence, time, robustness ----------------------------------------------------------------
def test_every_event_has_consistent_evidence():
    frames = person_frames([0, 100, 200, 300]) + [f("E1", 600, "main_gate", EMPTY),
                                                  f("E2", 900, "main_gate", EMPTY)]  # fmt: skip
    _, _, rr = run(frames)
    by_obs = {o.observation_id: o for o in rr.observations}
    assert len(rr.evidence) == len(rr.events) > 0
    for e in rr.events:
        ev = rr.evidence_for(e.event_id)
        assert ev.observation_ids == e.observation_ids and ev.rule
        assert ev.frame_timestamps == sorted(ev.frame_timestamps)
        assert {by_obs[o].timestamp for o in e.observation_ids} == set(ev.frame_timestamps)
        assert min(ev.frame_timestamps) == e.start_time and max(ev.frame_timestamps) == e.end_time
        assert ev.local_start.endswith("+05:30")


def test_events_spanning_local_midnight_keep_one_utc_date_but_flag_the_local_change():
    # 18:30 UTC is 00:00 in Asia/Kolkata
    from datetime import UTC, datetime

    base = datetime(2025, 1, 18, 18, 0, 0, tzinfo=UTC)
    off = int((base - T0).total_seconds())
    frames = [f(f"E{i}", off + i * 600, "garage", EMPTY) for i in range(5)]
    _, _, rr = run(frames)
    (p,) = events_of(rr, "zone_empty_period")
    ev = rr.evidence_for(p.event_id)
    assert p.start_time.date() == p.end_time.date()  # same UTC date
    assert ev.spans_local_midnight and ev.local_start[:10] != ev.local_end[:10]


def test_chronological_event_ids_and_order():
    _, _, rr = run(person_frames([0, 100]) + [f("E1", 600, "main_gate", EMPTY)])
    assert [e.event_id for e in rr.events] == [f"EV-{i:03d}" for i in range(1, len(rr.events) + 1)]
    starts = [e.start_time for e in rr.events]
    assert starts == sorted(starts)


def test_missing_sequence_gap_is_reported_as_a_caveat_on_overlapping_events():
    frames = [f("P1", 0, "main_gate", PERSON, seq=1), f("X", 200, "garage", EMPTY, seq=2),
              f("E1", 600, "main_gate", EMPTY, seq=4)]  # fmt: skip
    ing, _, rr = run(frames)
    (ex,) = events_of(rr, "zone_exit")
    ev = rr.evidence_for(ex.event_id)
    assert ev.overlapping_gap_ids == [ing.gaps[0].gap.gap_id] and "drone-wide gap" in ev.caveats[0]


def test_continuity_only_association_is_flagged_as_a_hypothesis():
    _, _, rr = run(person_frames([0, 100]))
    assert any(
        "hypothesis" in c for c in rr.evidence_for(events_of(rr, "dwell")[0].event_id).caveats
    )


def test_duplicate_and_out_of_order_inputs_give_the_same_reasoning():
    clean = [f("P1", 0, "main_gate", PERSON), f("P2", 100, "main_gate", PERSON),
             f("E1", 600, "main_gate", EMPTY), f("E2", 1200, "main_gate", EMPTY)]  # fmt: skip
    messy = [clean[3], clean[0], clean[0], clean[2], clean[1], clean[3]]
    a, b = run(clean)[2], run(messy)[2]
    assert [(e.type, e.zone, e.start_time, e.end_time, e.timing) for e in a.events] == [
        (e.type, e.zone, e.start_time, e.end_time, e.timing) for e in b.events
    ]
    assert a.loitering_findings == b.loitering_findings


def test_repeated_reasoning_is_identical():
    frames = person_frames([0, 100, 200, 300]) + [f("E", 700, "main_gate", EMPTY)]
    cfg = config()
    ing = ingest_raw(frames, [], cfg)
    per = perceive_report(ing, MockPerceiver())
    assert reason(ing, per, cfg) == reason(ing, per, cfg)
