"""Phase 7.2: confirmed entry (transition) vs confirmed presence (observed inside), and identity."""

import pytest

from aeris.alerts import SuppressionReason as SR
from aeris.alerts import generate_alerts
from aeris.alerts.evaluation import _covers
from aeris.models.alert import AlertSeverity
from aeris.models.event import EventType
from tests.unit.ingestion_builders import config
from tests.unit.reasoning_builders import EMPTY, f, run

CFG = config()
BLUE = "A blue SUV is parked here."
WALK = "A person is walking inside."
MAYBE = "Something that may be a person is visible inside."


def go(frames):
    rr = run(frames)[2]
    return rr, generate_alerts(rr, CFG)


def ambiguous_after_empty():
    # two blue SUVs are known; the warehouse is seen empty, then a third blue SUV is inside
    return [
        f("F1", 0, "main_gate", BLUE),
        f("F2", 0, "garage", BLUE),
        f("E0", 30, "warehouse", EMPTY),
        f("F3", 60, "warehouse", BLUE),
    ]


def ambiguous_without_basis():
    return [
        f("F1", 0, "main_gate", BLUE),
        f("F2", 0, "garage", BLUE),
        f("F3", 60, "warehouse", BLUE),
    ]


def forged(rr, **update):
    rf = rr.restricted_zone_findings[-1].model_copy(update=update)
    ar = generate_alerts(rr.model_copy(update={"restricted_zone_findings": [rf]}), CFG)
    return ar, [s.reason for s in ar.suppressed]


# -- the two rules ------------------------------------------------------------------------------
def test_confirmed_entry_uses_the_entry_rule_and_is_high():
    _, ar = go([f("E0", 0, "warehouse", EMPTY), f("W1", 60, "warehouse", WALK)])
    (rec,) = ar.alerts
    assert rec.alert.rule_id == "restricted_zone_entry" and rec.alert.severity is AlertSeverity.HIGH


def test_presence_without_established_entry_uses_the_presence_rule():
    rr, ar = go([f("W1", 0, "warehouse", WALK)])
    (rec,) = ar.alerts
    finding = rr.restricted_zone_findings[0]
    assert rec.alert.rule_id == "restricted_zone_presence" and not finding.entry_established
    assert finding.entry_basis is None and finding.entry_basis_observation_ids == []
    assert rec.alert.severity is AlertSeverity.HIGH  # identified: existing policy, unchanged


def test_presence_alert_messages_never_claim_an_entry():
    for frames in ([f("W1", 0, "warehouse", WALK)], ambiguous_without_basis()):
        _, ar = go(frames)
        msg = ar.alerts[0].alert.message.lower()
        assert "presence" in msg and "not established" in msg
        assert "entry detected" not in msg and "entered" not in msg
        assert "restricted-zone entry" not in msg


def test_a_presence_event_never_implies_entry_exit_or_dwell():
    rr, ar = go(ambiguous_without_basis())
    pres = [e for e in rr.events if e.type is EventType.ZONE_PRESENCE]
    assert len(pres) == 1 and pres[0].entity_ids == []
    assert not any(
        e.zone.value == "warehouse" for e in rr.events if e.type.value != "zone_presence"
    )
    assert ar.alerts[0].alert.rule_id == "restricted_zone_presence"


# -- identity vs event certainty ----------------------------------------------------------------
def test_ambiguous_identity_during_confirmed_presence_is_medium_and_review_required():
    rr, ar = go(ambiguous_without_basis())
    (rec,) = ar.alerts
    assert rec.alert.rule_id == "restricted_zone_presence"
    assert rec.alert.severity is AlertSeverity.MEDIUM and rec.requires_manual_review
    assert not rec.identity_confirmed and rec.alert.entity_ids == []
    assert "manual review is required" in rec.alert.message
    assert rec.compatible_entity_ids == ["ENT-001", "ENT-002"] and rec.review_reason


def test_ambiguous_identity_during_confirmed_entry_invents_no_identity():
    rr, ar = go(ambiguous_after_empty())
    (rec,) = ar.alerts
    assert rec.alert.rule_id == "restricted_zone_entry"  # transition is established (E0 empty)
    assert rec.alert.severity is AlertSeverity.MEDIUM and rec.requires_manual_review
    assert rec.alert.entity_ids == [] and not rec.identity_confirmed
    assert rec.compatible_entity_ids == ["ENT-001", "ENT-002"] and len(rr.entities) == 2
    assert rec.frame_ids == ["E0", "F3"] and rec.trigger_frame_id == "F3"
    assert "entry" in rec.alert.message.lower() and "unconfirmed" in rec.alert.message
    (event_id,) = rec.alert.event_ids
    assert next(e for e in rr.events if e.event_id == event_id).type is EventType.ZONE_PRESENCE


# -- safeguards unchanged -----------------------------------------------------------------------
@pytest.mark.parametrize("prefix", [[], [f("E0", 0, "warehouse", EMPTY)]])
def test_candidates_cannot_trigger_either_rule(prefix):
    rr, ar = go([*prefix, f("W1", 60, "warehouse", MAYBE)])
    assert rr.candidate_events and ar.alerts == []
    assert [s.reason for s in ar.suppressed] == [SR.LOW_CONFIDENCE]


def test_low_confidence_and_unknown_objects_stay_ineligible_even_with_entry_evidence():
    rr, _ = go([f("E0", 0, "warehouse", EMPTY), f("W1", 60, "warehouse", WALK)])
    assert forged(rr, confidence=0.3)[1] == [SR.LOW_CONFIDENCE]
    assert forged(rr, entry_established=False, confidence=0.3)[1] == [SR.LOW_CONFIDENCE]
    _, ar = go([f("E0", 0, "warehouse", EMPTY), f("W1", 60, "warehouse", "Something moves.")])
    assert ar.alerts == [] and [s.reason for s in ar.suppressed] == [SR.OBJECT_TYPE_NOT_APPLICABLE]


def test_an_entry_claim_without_its_evidence_is_refused():
    rr, _ = go([f("E0", 0, "warehouse", EMPTY), f("W1", 60, "warehouse", WALK)])
    assert forged(rr, entry_basis_observation_ids=[])[1] == [SR.MISSING_EVIDENCE]
    assert forged(rr, entry_basis_observation_ids=["OBS-NOPE-01"])[1] == [SR.MISSING_EVIDENCE]
    # downgrading to presence is always allowed: it claims less
    assert (
        forged(rr, entry_established=False, entry_basis_observation_ids=[])[0]
        .alerts[0]
        .alert.rule_id
        == "restricted_zone_presence"
    )  # noqa: E501


def test_presence_alerts_are_held_to_the_entry_non_alerts_in_evaluation():
    assert "restricted_zone_entry" in _covers("restricted_zone_presence")
    assert "restricted_zone_entry" not in _covers("loitering")


def test_dedup_treats_presence_and_entry_as_separate_incidents():
    frames = [
        f("W1", 0, "warehouse", BLUE),
        f("E1", 300, "warehouse", EMPTY),
        f("W2", 600, "warehouse", BLUE),
    ]
    _, ar = go(frames)
    assert [a.alert.rule_id for a in ar.alerts] == [
        "restricted_zone_presence",
        "restricted_zone_entry",
    ]
    assert ar.suppressed == [] and len({a.incident_key for a in ar.alerts}) == 2
