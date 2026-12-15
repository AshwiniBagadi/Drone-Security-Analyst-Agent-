"""Alert engine: eligibility, severity, de-duplication, incidents, isolation, evidence."""

from datetime import timedelta

import pytest

from aeris.alerts import (
    AlertReport,
    AlertStatus,
    acknowledge,
    generate_alerts,
    replace_record,
    resolve,
)
from aeris.alerts import SuppressionReason as SR
from aeris.config import AlertSettings
from aeris.models.alert import Alert, AlertSeverity
from aeris.models.common import ObjectType, Zone
from tests.unit.ingestion_builders import T0, config
from tests.unit.reasoning_builders import EMPTY, f, run

CFG = config()
GATE = "A person is standing near the gate."
MAYBE = "Something that may be a person is visible near the gate."
BLUE = "A blue SUV is parked here."


def at(seconds):
    return T0 + timedelta(seconds=seconds)


def alerts_for(frames, cfg=CFG):
    rr = run(frames)[2]
    return rr, generate_alerts(rr, cfg)


def gate(offsets, zone="main_gate", desc=GATE):
    return [f(f"P{i}", t, zone, desc) for i, t in enumerate(offsets)]


def reasons(report):
    return [s.reason for s in report.suppressed]


# -- loitering ---------------------------------------------------------------------------------
def test_loitering_alert_carries_the_full_traceable_record():
    rr, ar = alerts_for(gate([0, 120, 240, 360]))
    (rec,) = ar.alerts
    a = rec.alert
    assert (a.alert_id, a.rule_id, a.severity, a.zone.value) == (
        "ALR-001", "loitering", AlertSeverity.MEDIUM, "main_gate",
    )  # fmt: skip
    assert a.timestamp == at(360) == rec.first_occurrence and rec.status is AlertStatus.NEW
    assert a.event_ids == [rr.loitering_findings[0].dwell_event_id] and a.entity_ids == ["ENT-001"]
    assert rec.finding_id == "LOI-001" and rec.trigger_frame_id == "P3"
    assert rec.frame_ids == ["P0", "P1", "P2", "P3"] and len(rec.observation_ids) == 4
    assert "360s" in a.message and "ENT-001" in a.message and "hypothesis" in a.message
    assert "360s >= 300s" in rec.reason and "configured severity" in rec.severity_rationale
    assert rec.new_incident_because == "first occurrence of this incident key"
    assert rec.history[0].status is AlertStatus.NEW and a.recommendation
    assert rec.evidence_caveats  # continuity-only association is disclosed


@pytest.mark.parametrize(("offsets", "alerts"), [([0, 100, 200, 299], 0), ([0, 100, 200, 300], 1),
                                                 ([0, 120, 240, 360], 1)])  # fmt: skip
def test_exact_threshold_boundary(offsets, alerts):
    _, ar = alerts_for(gate(offsets))
    assert len(ar.alerts) == alerts and ar.suppressed == []


def test_below_threshold_sightings_make_no_alert_and_no_noise():
    _, ar = alerts_for(gate([0, 120, 240]))
    assert ar.alerts == [] and ar.summary.alerts == 0


def test_repeated_frames_of_one_stay_make_one_alert():
    _, ar = alerts_for(gate(range(0, 1500, 120)))
    assert len(ar.alerts) == 1 and ar.suppressed == []


def test_loitering_only_in_configured_zone_and_type():
    assert alerts_for(gate([0, 100, 200, 300], zone="garage"))[1].alerts == []
    van = gate([0, 100, 200, 300], desc="A white van is parked.")
    assert alerts_for(van)[1].alerts == []


# -- restricted zone -----------------------------------------------------------------------------
@pytest.mark.parametrize("desc", ["A person is walking inside.", "A white van is parked."])
def test_restricted_zone_entry_alert_is_high_severity(desc):
    # the zone was observed empty, then the object is there: a transition into the zone
    rr, ar = alerts_for([f("E0", 0, "warehouse", EMPTY), f("W1", 60, "warehouse", desc)])
    (rec,) = ar.alerts
    assert rec.alert.rule_id == "restricted_zone_entry" and rec.alert.severity is AlertSeverity.HIGH
    assert rec.alert.event_ids == [rr.restricted_zone_findings[0].entry_event_id]
    assert rec.trigger_frame_id == "W1" and rec.frame_ids == ["E0", "W1"]  # basis + trigger
    assert rec.observation_ids == ["OBS-E0-01", "OBS-W1-01"]
    assert "Restricted-zone entry" in rec.alert.message and "entered" in rec.alert.message
    assert rr.restricted_zone_findings[0].entry_established


@pytest.mark.parametrize("desc", ["A person is walking inside.", "A white van is parked."])
def test_a_first_sighting_without_prior_evidence_is_presence_not_entry(desc):
    rr, ar = alerts_for([f("W1", 0, "warehouse", desc)])
    (rec,) = ar.alerts
    assert rec.alert.rule_id == "restricted_zone_presence"
    assert rec.alert.severity is AlertSeverity.HIGH and rec.identity_confirmed  # identified
    msg = rec.alert.message
    assert "Restricted-zone presence" in msg and "not established" in msg
    assert "entered" not in msg.replace("Entry into the zone is not established", "")
    assert rec.frame_ids == ["W1"] and not rr.restricted_zone_findings[0].entry_established
    assert rec.alert.event_ids == [rr.restricted_zone_findings[0].entry_event_id]  # first-seen


def test_a_gap_before_the_sighting_means_presence_not_entry():
    frames = [f("E0", 0, "warehouse", EMPTY), f("W1", 3000, "warehouse", "A person is walking.")]
    _, ar = alerts_for(frames)  # 3000 s of silence: the zone state in between is unknown
    assert [a.alert.rule_id for a in ar.alerts] == ["restricted_zone_presence"]


def test_arriving_from_another_zone_establishes_entry_for_an_associated_entity():
    frames = [f("G1", 0, "garage", BLUE), f("W1", 60, "warehouse", BLUE)]
    rr, ar = alerts_for(frames)
    (rec,) = ar.alerts
    assert rec.alert.rule_id == "restricted_zone_entry" and rec.frame_ids == ["G1", "W1"]
    assert "garage" in rr.restricted_zone_findings[0].entry_basis


def test_only_the_entry_alerts_not_every_sighting_inside():
    frames = [f(f"W{i}", i * 60, "warehouse", "A person is walking inside.") for i in range(5)]
    assert len(alerts_for(frames)[1].alerts) == 1


def test_unknown_and_uncertain_objects_never_alert_and_are_recorded():
    uncertain = "Something that may be a person is visible inside."
    frames = [
        f("W1", 0, "warehouse", "Something is moving inside."),
        f("W2", 600, "warehouse", uncertain),
    ]
    _, ar = alerts_for(frames)
    assert ar.alerts == []
    assert reasons(ar) == [SR.OBJECT_TYPE_NOT_APPLICABLE, SR.LOW_CONFIDENCE]


def test_ambiguous_entity_no_longer_suppresses_a_confirmed_restricted_zone_presence():
    # superseded policy (Phase 7.1): see tests/unit/test_alerts_ambiguous_identity.py
    frames = [
        f("F1", 0, "main_gate", BLUE),
        f("F2", 0, "garage", BLUE),
        f("F3", 60, "warehouse", BLUE),
    ]
    rr, ar = alerts_for(frames)
    (rec,) = ar.alerts
    assert rec.requires_manual_review and rec.alert.severity is AlertSeverity.MEDIUM
    assert (
        ar.suppressed == [] and rr.candidate_events[0].candidate_type.value == "possible_presence"
    )


# -- severity ----------------------------------------------------------------------------------
def test_severity_comes_from_configuration_not_from_code():
    levels = {
        "loitering": AlertSeverity.LOW,
        "restricted_zone_entry": AlertSeverity.MEDIUM,
        "restricted_zone_presence": AlertSeverity.LOW,
    }
    cfg = CFG.model_copy(update={"alerts": AlertSettings(severity=levels)})
    walker = [f("E0", 0, "warehouse", EMPTY), f("W1", 60, "warehouse", "A person is walking.")]
    rr = run(gate([0, 120, 240, 360]) + walker)[2]
    ar = generate_alerts(rr, cfg)
    assert {a.alert.rule_id: a.alert.severity for a in ar.alerts} == {
        "loitering": AlertSeverity.LOW,
        "restricted_zone_entry": AlertSeverity.MEDIUM,
    }
    pres = generate_alerts(run([f("W1", 0, "warehouse", "A person is walking.")])[2], cfg)
    assert pres.alerts[0].alert.severity is AlertSeverity.LOW


def test_settings_validation():
    with pytest.raises(ValueError):
        AlertSettings(severity={"loitering": AlertSeverity.LOW})
    with pytest.raises(ValueError):
        AlertSettings(cooldown_s=0)


# -- de-duplication, cooldown, incidents ---------------------------------------------------------
def _duplicate_of(rr, delta_s):
    lf = rr.loitering_findings[0]
    later = lf.trigger_time + timedelta(seconds=delta_s)
    twin = lf.model_copy(
        update={"finding_id": "LOI-002", "trigger_time": later, "trigger_frame_id": "P-late"}
    )
    return rr.model_copy(update={"loitering_findings": [lf, twin]})


def test_repeat_of_an_ongoing_incident_is_suppressed_and_merged():
    rr = run(gate([0, 120, 240, 360]))[2]
    ar = generate_alerts(_duplicate_of(rr, 600), CFG)
    (rec,) = ar.alerts
    (s,) = ar.suppressed
    assert s.reason is SR.DUPLICATE_INCIDENT and s.duplicate_of_alert_id == "ALR-001"
    assert s.incident_id == rec.incident_id == "INC-001" and "ongoing incident" in s.detail
    assert rec.occurrence_count == 2 and rec.repeat_finding_ids == ["LOI-002"]
    assert rec.last_occurrence == at(960) and rec.first_occurrence == at(360)
    assert ar.summary.suppressed_by_reason == {"duplicate_incident": 1}


@pytest.mark.parametrize(("delta", "alerts"), [(1800, 1), (1801, 2)])
def test_cooldown_boundary_is_inclusive(delta, alerts):
    ar = generate_alerts(_duplicate_of(run(gate([0, 120, 240, 360]))[2], delta), CFG)
    assert len(ar.alerts) == alerts
    if alerts == 2:
        assert "cooldown elapsed" in ar.alerts[1].new_incident_because
        assert "not confirmed" in ar.alerts[1].new_incident_because


def test_cooldown_comes_from_configuration():
    cfg = CFG.model_copy(update={"alerts": CFG.alerts.model_copy(update={"cooldown_s": 100})})
    rr = _duplicate_of(run(gate([0, 120, 240, 360]))[2], 101)
    assert len(generate_alerts(rr, cfg).alerts) == 2


def test_chained_repeats_extend_the_cooldown_window_from_the_latest_evidence():
    rr = run(gate([0, 120, 240, 360]))[2]
    lf = rr.loitering_findings[0]
    twins = [
        lf.model_copy(
            update={
                "finding_id": f"LOI-{n}",
                "trigger_time": lf.trigger_time + timedelta(seconds=n * 1500),
            }
        )
        for n in (1, 2)  # each 1500 s after the previous evidence: always inside the cooldown
    ]
    ar = generate_alerts(rr.model_copy(update={"loitering_findings": [lf, *twins]}), CFG)
    assert len(ar.alerts) == 1 and ar.alerts[0].occurrence_count == 3


def test_new_incident_after_a_confirmed_exit_even_within_the_cooldown():
    frames = [f("E0", 0, "warehouse", EMPTY), f("W1", 300, "warehouse", BLUE),
              f("E1", 600, "warehouse", EMPTY), f("W2", 1200, "warehouse", BLUE)]  # fmt: skip
    rr, ar = alerts_for(frames)
    assert len(rr.entities) == 1  # same blue SUV hypothesis (attribute match), two visits
    first, second = ar.alerts
    assert (first.incident_id, second.incident_id) == ("INC-001", "INC-002")
    assert first.condition_ended_event_id and first.condition_ended_at == at(600)
    assert second.condition_ended_event_id is None
    assert second.new_incident_because.startswith("previous incident INC-001 ended: confirmed exit")
    assert ar.suppressed == []


def test_unrelated_incidents_stay_separate():
    frames = gate([0, 120, 240, 360]) + [
        f("W1", 0, "warehouse", "A person is walking inside."),
        f("W2", 30, "warehouse", "A white van is parked."),
    ]
    _, ar = alerts_for(frames)
    assert len(ar.alerts) == 3 and len({a.incident_id for a in ar.alerts}) == 3
    assert len({a.incident_key for a in ar.alerts}) == 3
    assert {a.alert.rule_id for a in ar.alerts} == {"loitering", "restricted_zone_presence"}
    assert ar.suppressed == []


def test_similar_objects_with_different_entities_are_not_merged():
    rr = run([f("W1", 0, "warehouse", BLUE), f("W2", 30, "warehouse", "A red SUV is parked.")])[2]
    assert len(generate_alerts(rr, CFG).alerts) == 2


# -- safeguards: candidates, gaps, evidence ------------------------------------------------------
def test_candidates_alone_never_alert():
    frames = [f(f"U{i}", i * 90, "main_gate", MAYBE) for i in range(6)]  # 450 s of 'maybe a person'
    rr, ar = alerts_for(frames)
    assert len(rr.candidate_events) >= 2 and ar.alerts == [] and ar.suppressed == []
    assert ar.summary.candidate_events_preserved == len(rr.candidate_events)
    w = alerts_for([f("U", 0, "warehouse", "Something that may be a person is visible inside.")])
    assert w[1].alerts == [] and reasons(w[1]) == [SR.LOW_CONFIDENCE]
    assert len(w[0].candidate_events) == 1


def _with_event_ids(rec, ids):
    return rec.model_copy(update={"alert": Alert(**{**rec.alert.model_dump(), "event_ids": ids})})


def test_alert_report_rejects_alerts_that_cite_a_candidate_or_unknown_event():
    rr, ar = alerts_for(gate([0, 120, 240, 360]) + [f("U", 0, "garage", MAYBE)])
    cand_id = rr.candidate_events[0].candidate_id
    for ids in ([cand_id], ["EV-999"]):
        bad = _with_event_ids(ar.alerts[0], ids)
        with pytest.raises(ValueError, match="confirmed events only"):
            AlertReport(**{**ar.model_dump(), "alerts": [bad.model_dump()]})


def test_a_monitoring_gap_alone_never_creates_an_alert():
    frames = [
        f("W1", 0, "warehouse", EMPTY),
        f("W2", 3000, "warehouse", EMPTY),
        f("G1", 0, "garage", EMPTY, seq=5),
        f("G2", 100, "garage", EMPTY, seq=9),
    ]
    rr, ar = alerts_for(frames)
    assert (
        len(
            rr.timeline(next(t.zone for t in rr.timelines if t.zone.value == "warehouse")).intervals
        )
        == 1
    )
    assert ar.alerts == [] and ar.suppressed == []


def test_gap_context_is_preserved_on_an_alert_but_is_not_a_trigger():
    frames = [
        f("P0", 0, "main_gate", GATE, seq=1),
        f("X", 60, "garage", EMPTY, seq=2),
        f("P1", 170, "main_gate", GATE, seq=4),  # sequence 3 never arrived
        f("P2", 300, "main_gate", GATE, seq=5),
    ]
    _, ar = alerts_for(frames)
    (rec,) = ar.alerts
    assert rec.alert.gap_ids and any("drone-wide gap" in c for c in rec.evidence_caveats)


def _refusals(rr, field, finding, **update):
    forged = finding.model_copy(update=update)
    return reasons(generate_alerts(rr.model_copy(update={field: [forged]}), CFG))


def test_engine_rechecks_findings_instead_of_trusting_flags():
    rr = run([f("W1", 0, "warehouse", "A person is walking inside.")])[2]
    rf = rr.restricted_zone_findings[0]
    field = "restricted_zone_findings"
    assert _refusals(rr, field, rf, object_type=ObjectType.UNKNOWN, qualifies=True) == [
        SR.OBJECT_TYPE_NOT_APPLICABLE
    ]
    assert _refusals(rr, field, rf, confidence=0.59, qualifies=True) == [SR.LOW_CONFIDENCE]
    assert _refusals(rr, field, rf, zone=Zone.GARAGE) == [SR.ZONE_NOT_CONFIGURED]
    assert _refusals(rr, field, rf, qualifies=False) == [SR.NOT_QUALIFYING]


def test_missing_evidence_blocks_the_alert():
    walker = [f("W1", 0, "warehouse", "A person is walking inside.")]
    rr = run(gate([0, 120, 240, 360]) + walker)[2]
    no_dwell = rr.model_copy(update={"events": [e for e in rr.events if e.type.value != "dwell"]})
    ar = generate_alerts(no_dwell, CFG)
    assert [a.alert.rule_id for a in ar.alerts] == ["restricted_zone_presence"]
    assert reasons(ar) == [SR.MISSING_EVIDENCE]
    kept = [o for o in rr.observations if o.frame_id != "W1"]
    no_obs = generate_alerts(rr.model_copy(update={"observations": kept}), CFG)
    assert reasons(no_obs) == [SR.MISSING_EVIDENCE]
    assert [a.alert.rule_id for a in no_obs.alerts] == ["loitering"]


def test_below_threshold_and_low_confidence_loitering_findings_are_refused():
    rr = run(gate([0, 120, 240, 360]))[2]
    lf = rr.loitering_findings[0]
    field = "loitering_findings"
    assert _refusals(rr, field, lf, duration_s=299.0) == [SR.BELOW_THRESHOLD]
    assert _refusals(rr, field, lf, object_type=ObjectType.CAR) == [SR.OBJECT_TYPE_NOT_APPLICABLE]
    shaky = [
        o.model_copy(update={"confidence": 0.3}) if o.observation_id == lf.observation_ids[0] else o
        for o in rr.observations
    ]
    ar = generate_alerts(rr.model_copy(update={"observations": shaky}), CFG)
    assert reasons(ar) == [SR.LOW_CONFIDENCE] and ar.alerts == []


def test_evidence_references_are_stable_through_alert_generation():
    rr, ar = alerts_for(gate([0, 120, 240, 360]) + [f("W1", 5, "warehouse", BLUE)])
    ids = {e.event_id for e in rr.events}
    obs = {o.observation_id: o for o in rr.observations}
    for rec in ar.alerts:
        assert set(rec.alert.event_ids) <= ids and set(rec.observation_ids) <= set(obs)
        times = [obs[i].timestamp for i in rec.observation_ids]
        assert [obs[i].frame_id for i in rec.observation_ids] == rec.frame_ids
        assert times == sorted(times)
        assert rec.alert.timestamp == obs[rec.trigger_observation_id].timestamp
    assert ar.confirmed_events == rr.events and ar.candidate_events == rr.candidate_events
    assert ar.loitering_findings == rr.loitering_findings
    assert ar.restricted_zone_findings == rr.restricted_zone_findings


def test_alert_generation_is_deterministic_and_order_independent():
    frames = gate([0, 120, 240, 360]) + [f("W1", 0, "warehouse", BLUE)]
    a = generate_alerts(run(frames)[2], CFG)
    assert a == generate_alerts(run(frames)[2], CFG)
    messy = [frames[3], frames[0], frames[0], frames[4], frames[2], frames[1]]
    b = generate_alerts(run(messy)[2], CFG)
    assert [(r.alert.rule_id, r.alert.timestamp, r.trigger_frame_id) for r in a.alerts] == [
        (r.alert.rule_id, r.alert.timestamp, r.trigger_frame_id) for r in b.alerts
    ]


# -- lifecycle ---------------------------------------------------------------------------------
def test_lifecycle_new_acknowledged_resolved():
    _, ar = alerts_for([f("W1", 0, "warehouse", "A person is walking inside.")])
    rec = ar.alerts[0]
    ack = acknowledge(rec, at(60), "operator saw it")
    assert ack.status is AlertStatus.ACKNOWLEDGED and rec.status is AlertStatus.NEW  # immutable
    done = resolve(ack, at(120), "false alarm")
    steps = [AlertStatus.NEW, AlertStatus.ACKNOWLEDGED, AlertStatus.RESOLVED]
    assert [h.status for h in done.history] == steps
    assert done.history[-1].note == "false alarm"
    assert resolve(rec, at(5)).status is AlertStatus.RESOLVED  # new -> resolved is allowed
    updated = replace_record(ar, done)
    assert updated.alerts[0].status is AlertStatus.RESOLVED
    assert ar.alerts[0].status is AlertStatus.NEW


def test_invalid_lifecycle_transitions_are_rejected():
    _, ar = alerts_for([f("W1", 0, "warehouse", "A person is walking inside.")])
    rec = ar.alerts[0]
    done = resolve(rec, at(100))
    for bad in (lambda: acknowledge(done, at(200)), lambda: resolve(done, at(200)),
                lambda: acknowledge(acknowledge(rec, at(100)), at(150)),
                lambda: resolve(acknowledge(rec, at(100)), at(50))):  # fmt: skip
        with pytest.raises(ValueError):
            bad()
