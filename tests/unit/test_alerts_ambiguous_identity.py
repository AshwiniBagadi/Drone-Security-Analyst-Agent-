"""Phase 7.1: event certainty vs identity certainty; ambiguous-identity restricted-zone alerts."""

from datetime import timedelta

import pytest

from aeris.alerts import AlertRecord, AlertReport, acknowledge, generate_alerts
from aeris.alerts import SuppressionReason as SR
from aeris.config import AlertSettings
from aeris.models.alert import AlertSeverity
from aeris.models.common import ObjectType, Zone
from aeris.models.event import Event, EventTiming, EventType
from tests.unit.ingestion_builders import T0, config
from tests.unit.reasoning_builders import EMPTY, f, run

CFG = config()
BLUE = "A blue SUV is parked here."
WALK = "A person is walking inside."
MAYBE_INSIDE = "Something that may be a person is visible inside."


def at(seconds):
    return T0 + timedelta(seconds=seconds)


def ambiguous_frames(third_t=60, third_id="F3"):
    # two blue SUVs are known (gate, garage); a third blue SUV in the warehouse fits both
    return [
        f("F1", 0, "main_gate", BLUE),
        f("F2", 0, "garage", BLUE),
        f(third_id, third_t, "warehouse", BLUE),
    ]


def go(frames, cfg=CFG):
    rr = run(frames)[2]
    return rr, generate_alerts(rr, cfg)


def refused(rr, **update):
    rf = rr.restricted_zone_findings[-1].model_copy(update=update)
    ar = generate_alerts(rr.model_copy(update={"restricted_zone_findings": [rf]}), CFG)
    return ar, [s.reason for s in ar.suppressed]


# -- the policy table --------
def test_identified_restricted_entry_is_still_a_high_severity_alert_without_review():
    _, ar = go([f("W1", 0, "warehouse", WALK)])
    (rec,) = ar.alerts
    assert rec.alert.severity is AlertSeverity.HIGH and rec.alert.entity_ids == ["ENT-001"]
    assert rec.identity_confirmed and not rec.requires_manual_review and rec.review_reason is None
    assert rec.compatible_entity_ids == [] and ar.summary.review_required == 0


def test_ambiguous_identity_gives_a_medium_review_required_alert():
    rr, ar = go(ambiguous_frames())
    (rec,) = ar.alerts
    a = rec.alert
    assert (a.rule_id, a.severity) == ("restricted_zone_presence", AlertSeverity.MEDIUM)
    assert a.zone is Zone.WAREHOUSE
    assert rec.requires_manual_review and not rec.identity_confirmed
    assert rec.review_reason.startswith("identity unconfirmed: entity association is ambiguous")
    assert "unconfirmed" in rec.severity_rationale
    assert "ambiguous_identity_severity" in rec.severity_rationale
    assert "Identity is unconfirmed" in a.message and "manual review is required" in a.message
    assert ar.summary.review_required == 1 and ar.summary.by_severity == {"medium": 1}


def test_the_ambiguous_alert_assigns_no_identity_and_keeps_the_ambiguity():
    rr, ar = go(ambiguous_frames())
    (rec,) = ar.alerts
    assert rec.alert.entity_ids == []  # nothing invented
    assert rec.compatible_entity_ids == ["ENT-001", "ENT-002"]  # hypotheses kept, unmerged
    assert len(rr.entities) == 2
    assert next(o for o in rr.observations if o.frame_id == "F3").entity_id is None
    assert rec.ambiguity_candidate_ids == [rr.candidate_events[0].candidate_id]
    assert "unresolved" in rec.incident_key


def test_the_ambiguous_alert_rests_on_a_confirmed_presence_event_and_keeps_evidence():
    rr, ar = go(ambiguous_frames())
    (rec,) = ar.alerts
    (event_id,) = rec.alert.event_ids
    ev = next(e for e in rr.events if e.event_id == event_id)
    assert ev.type is EventType.ZONE_PRESENCE and ev.entity_ids == []
    assert event_id.startswith("EV-") and not event_id.startswith("CAND")
    assert rec.alert.timestamp == at(60) == ev.start_time == ev.end_time
    assert rec.trigger_frame_id == "F3" and rec.frame_ids == ["F3"]
    assert rec.observation_ids == ["OBS-F3-01"] == ev.observation_ids
    assert rec.trigger_observation_id == "OBS-F3-01"
    assert any("identity unresolved" in c for c in rec.evidence_caveats)
    assert rr.evidence_for(event_id).rule == "presence_ambiguous"
    assert ar.confirmed_events == rr.events and ar.candidate_events == rr.candidate_events


def test_ambiguous_severity_is_configured_not_hardcoded():
    levels = {
        "loitering": AlertSeverity.MEDIUM,
        "restricted_zone_entry": AlertSeverity.HIGH,
        "restricted_zone_presence": AlertSeverity.HIGH,
    }
    cfg = CFG.model_copy(
        update={
            "alerts": AlertSettings(severity=levels, ambiguous_identity_severity=AlertSeverity.LOW)
        }
    )
    _, ar = go(ambiguous_frames(), cfg)
    assert ar.alerts[0].alert.severity is AlertSeverity.LOW
    _, ar2 = go([f("W1", 0, "warehouse", WALK)], cfg)
    assert ar2.alerts[0].alert.severity is AlertSeverity.HIGH  # ordinary mapping untouched


# -- candidates and weak evidence still cannot alert --------
def test_candidates_and_uncertain_detections_still_make_no_definitive_alert():
    rr, ar = go([f("W1", 0, "warehouse", MAYBE_INSIDE), f("W2", 100, "warehouse", MAYBE_INSIDE)])
    assert rr.candidate_events and ar.alerts == []
    assert [s.reason for s in ar.suppressed] == [SR.LOW_CONFIDENCE] * 2
    assert not [e for e in rr.events if e.type is EventType.ZONE_PRESENCE]
    rr2, ar2 = go([f("W1", 0, "warehouse", "Something is moving inside.")])
    assert ar2.alerts == [] and [s.reason for s in ar2.suppressed] == [
        SR.OBJECT_TYPE_NOT_APPLICABLE
    ]


def test_a_candidate_is_never_the_evidence_of_an_alert():
    rr, ar = go(ambiguous_frames())
    cand_ids = {c.candidate_id for c in rr.candidate_events}
    assert not cand_ids & set(ar.alerts[0].alert.event_ids)


def test_eligibility_is_not_weakened_for_ambiguous_findings():
    rr, _ = go(ambiguous_frames())
    assert refused(rr, confidence=0.3)[1] == [SR.LOW_CONFIDENCE]
    assert refused(rr, object_type=ObjectType.UNKNOWN)[1] == [SR.OBJECT_TYPE_NOT_APPLICABLE]
    assert refused(rr, zone=Zone.GARAGE)[1] == [SR.ZONE_NOT_CONFIGURED]
    assert refused(rr, qualifies=False)[1] == [SR.NOT_QUALIFYING]
    # a missing, wrong-typed or candidate-id presence reference, or a smuggled entity id: no alert
    for bad in (
        {"presence_event_id": None},
        {"presence_event_id": "EV-999"},
        {"presence_event_id": "CAND-001"},
        {"entity_id": "ENT-001"},
        {"compatible_entity_ids": []},
    ):
        ar, reasons = refused(rr, **bad)
        assert ar.alerts == [] and reasons == [SR.MISSING_EVIDENCE], bad


def test_presence_event_of_the_wrong_type_is_not_accepted():
    rr, _ = go(ambiguous_frames())
    pres = next(e for e in rr.events if e.type is EventType.ZONE_PRESENCE)
    # same id, zone and observation, but it is an entry event: it must not satisfy the rule
    fake = pres.model_copy(
        update={
            "type": EventType.ZONE_ENTRY,
            "entity_ids": ["ENT-001"],
            "timing": EventTiming.FIRST_SEEN,
        }
    )
    events = [fake if e.event_id == pres.event_id else e for e in rr.events]
    ar = generate_alerts(rr.model_copy(update={"events": events}), CFG)
    assert ar.alerts == [] and [s.reason for s in ar.suppressed] == [SR.MISSING_EVIDENCE]


# -- dedup / cooldown / lifecycle unchanged for ordinary alerts,  --------
def test_repeated_ambiguous_sightings_within_cooldown_are_one_incident():
    rr = run(ambiguous_frames())[2]
    rf = rr.restricted_zone_findings[-1]
    twin = rf.model_copy(update={"finding_id": "RZ-9", "time": rf.time + timedelta(seconds=900)})
    ar = generate_alerts(rr.model_copy(update={"restricted_zone_findings": [rf, twin]}), CFG)
    assert len(ar.alerts) == 1 and ar.alerts[0].occurrence_count == 2
    assert [s.reason for s in ar.suppressed] == [SR.DUPLICATE_INCIDENT]


@pytest.mark.parametrize(("delta", "alerts"), [(1800, 1), (1801, 2)])
def test_cooldown_boundary_for_ambiguous_incidents_is_the_same_as_for_others(delta, alerts):
    rr = run(ambiguous_frames())[2]
    rf = rr.restricted_zone_findings[-1]
    twin = rf.model_copy(update={"finding_id": "RZ-9", "time": rf.time + timedelta(seconds=delta)})
    ar = generate_alerts(rr.model_copy(update={"restricted_zone_findings": [rf, twin]}), CFG)
    assert len(ar.alerts) == alerts


def test_unresolved_incidents_do_not_merge_across_object_types_or_with_identified_ones():
    rr = run(ambiguous_frames() + [f("W2", 5, "warehouse", WALK)])[2]
    rf = next(x for x in rr.restricted_zone_findings if x.identity_ambiguous)
    car = rf.model_copy(update={"finding_id": "RZ-9", "object_type": ObjectType.CAR})
    findings = [*rr.restricted_zone_findings, car]
    ar = generate_alerts(rr.model_copy(update={"restricted_zone_findings": findings}), CFG)
    assert len(ar.alerts) == 3 and len({a.incident_key for a in ar.alerts}) == 3
    assert sorted(a.requires_manual_review for a in ar.alerts) == [False, True, True]


def test_lifecycle_works_on_review_required_alerts_and_keeps_the_review_flag():
    _, ar = go(ambiguous_frames())
    ack = acknowledge(ar.alerts[0], at(120))
    assert ack.status.value == "acknowledged" and ack.requires_manual_review
    assert ack.alert.entity_ids == [] and ack.review_reason == ar.alerts[0].review_reason


def test_alert_record_refuses_inconsistent_identity_claims():
    _, ar = go(ambiguous_frames())
    rec = ar.alerts[0]
    base = rec.model_dump()
    with pytest.raises(ValueError, match="manual review"):
        AlertRecord(**{**base, "requires_manual_review": False})
    with pytest.raises(ValueError, match="must not carry an entity id"):
        AlertRecord(**{**base, "alert": {**base["alert"], "entity_ids": ["ENT-001"]}})
    ok = go([f("W1", 0, "warehouse", WALK)])[1].alerts[0].model_dump()
    with pytest.raises(ValueError, match="confirmed identity"):
        AlertRecord(**{**ok, "requires_manual_review": True})
    AlertReport(**{**go(ambiguous_frames())[1].model_dump()})  # the genuine report validates


# -- reasoning level: certain presence is an event, identity stay --------
def test_ambiguous_detection_produces_a_confirmed_presence_event_without_an_entity():
    rr = run(ambiguous_frames())[2]
    (pres,) = [e for e in rr.events if e.type is EventType.ZONE_PRESENCE]
    assert pres.entity_ids == [] and pres.timing is EventTiming.SAMPLED_SPAN
    assert (pres.zone, pres.start_time, pres.end_time) == (Zone.WAREHOUSE, at(60), at(60))
    assert not any(e.zone is Zone.WAREHOUSE for e in rr.events if e.type is EventType.ZONE_ENTRY)
    finding = rr.restricted_zone_findings[0]
    assert finding.qualifies and finding.identity_ambiguous and finding.entry_event_id is None
    assert finding.entity_id is None and finding.compatible_entity_ids == ["ENT-001", "ENT-002"]
    assert rr.summary.events["zone_presence"] == 1


def test_ambiguity_outside_a_restricted_zone_makes_an_event_but_no_finding_or_alert():
    frames = [
        f("F1", 0, "main_gate", BLUE),
        f("F2", 0, "garage", BLUE),
        f("F3", 60, "parking_lot", BLUE),
    ]
    rr, ar = go(frames)
    assert [e.zone for e in rr.events if e.type is EventType.ZONE_PRESENCE] == [Zone.PARKING_LOT]
    assert rr.restricted_zone_findings == [] and ar.alerts == []


def test_presence_event_shape_is_validated():
    kw = dict(event_id="EV-1", type=EventType.ZONE_PRESENCE, zone=Zone.GARAGE, start_time=at(0),
              end_time=at(0), timing=EventTiming.SAMPLED_SPAN, observation_ids=["O1"])  # fmt: skip
    assert Event(**kw).entity_ids == []
    with pytest.raises(ValueError, match="no entity"):
        Event(**{**kw, "entity_ids": ["ENT-1"]})
    with pytest.raises(ValueError, match="single sample"):
        Event(**{**kw, "end_time": at(5)})
    with pytest.raises(ValueError, match="timing"):
        Event(**{**kw, "timing": EventTiming.FIRST_SEEN})


def test_ordinary_flow_is_unchanged_when_nothing_is_ambiguous():
    rr, ar = go([f("W1", 0, "warehouse", EMPTY), f("W2", 100, "warehouse", WALK)])
    assert not [e for e in rr.events if e.type is EventType.ZONE_PRESENCE]
    assert [a.alert.severity for a in ar.alerts] == [AlertSeverity.HIGH]
