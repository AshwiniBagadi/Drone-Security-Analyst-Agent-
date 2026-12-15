"""Ingestion -> perception -> reasoning -> alerts on the three scenarios, scored vs annotations."""

import pytest

from aeris.alerts import AlertStatus, generate_alerts
from aeris.alerts.evaluation import evaluate_alerts
from aeris.config import load_config
from aeris.datasets.loader import load_ground_truth, load_raw_scenario
from aeris.ingestion import ingest
from aeris.perception import MockPerceiver, perceive_report
from aeris.reasoning import reason
from tests.conftest import ROOT, SCENARIOS

CONFIG = load_config(ROOT / "config" / "property.json")


def _run(name, data_dir):
    raw = load_raw_scenario(data_dir / "raw" / f"{name}.json")
    truth = load_ground_truth(data_dir / "annotations" / f"{name}.json")
    ing = ingest(raw.frames, raw.telemetry, CONFIG, raw.rejected)
    rr = reason(ing, perceive_report(ing, MockPerceiver()), CONFIG)
    return rr, generate_alerts(rr, CONFIG), truth


def test_scenario_a_normal_monitoring_raises_nothing(data_dir):
    rr, ar, truth = _run("scenario_a_normal", data_dir)
    assert ar.alerts == [] and ar.suppressed == []
    ev = evaluate_alerts(truth, ar)
    assert (ev.true_positives, ev.false_positives, ev.false_negatives) == (0, 0, 0)
    assert ev.precision is None and ev.recall is None and ev.non_alert_violations == []


def test_scenario_b_alerts_match_the_annotation_exactly(data_dir):
    _, ar, truth = _run("scenario_b_security", data_dir)
    ev = evaluate_alerts(truth, ar)
    assert (ev.true_positives, ev.false_positives, ev.false_negatives) == (2, 0, 0)
    assert (ev.precision, ev.recall, ev.f1) == (1.0, 1.0, 1.0)
    assert ev.produced == ["loitering:main_gate:B-F016", "restricted_zone_entry:warehouse:B-F020"]
    assert ev.severity_mismatches == [] and ev.non_alert_violations == []
    assert ev.duplicates_suppressed == 0 and ev.suppressed_by_reason == {}
    assert ev.review_required_alerts == [] and ar.summary.review_required == 0
    assert all(a.identity_confirmed and a.alert.entity_ids for a in ar.alerts)


def test_scenario_b_details_threshold_and_single_alert_per_stay(data_dir):
    rr, ar, _ = _run("scenario_b_security", data_dir)
    loi = next(a for a in ar.alerts if a.alert.rule_id == "loitering")
    assert loi.frame_ids == ["B-F013", "B-F014", "B-F015", "B-F016"]  # 240 s at B-F015: no alert
    assert "B-F017" not in loi.frame_ids and len(ar.alerts) == 2  # later sighting: not a repeat
    assert loi.alert.severity.value == "medium" and loi.status is AlertStatus.NEW
    rz = next(a for a in ar.alerts if a.alert.rule_id == "restricted_zone_entry")
    assert rz.alert.severity.value == "high" and rz.trigger_frame_id == "B-F020"
    # entry (not mere presence): the warehouse was observed empty at B-F009, then B-F020 shows it
    assert rz.frame_ids == ["B-F009", "B-F020"] and "B-F009" in rz.alert.message
    # evidence resolves to the annotated event kinds (dwell for loitering, entry for restricted)
    kinds = {e.event_id: e.type.value for e in rr.events}
    assert kinds[loi.alert.event_ids[0]] == "dwell" and kinds[rz.alert.event_ids[0]] == "zone_entry"


def test_scenario_c_edge_cases_raise_no_definitive_alert(data_dir):
    rr, ar, truth = _run("scenario_c_edge_cases", data_dir)
    assert ar.alerts == []
    ev = evaluate_alerts(truth, ar)
    assert (ev.true_positives, ev.false_positives, ev.false_negatives) == (0, 0, 0)
    assert ev.non_alert_violations == [] and ev.review_required_alerts == []
    # the uncertain person stays a candidate, preserved through the alert stage
    assert [c.candidate_id for c in ar.candidate_events] == ["CAND-001", "CAND-002"]
    assert ar.summary.candidate_events_preserved == 2
    assert all(c.observation_ids[0] == "OBS-C-F007-01" for c in ar.candidate_events[:1])
    # missing telemetry / gaps / duplicates produced no fabricated incident
    assert ar.confirmed_events == rr.events


@pytest.mark.parametrize("name", SCENARIOS)
def test_every_alert_traces_to_confirmed_events_and_real_observations(name, data_dir):
    rr, ar, _ = _run(name, data_dir)
    obs = {o.observation_id for o in rr.observations}
    events = {e.event_id for e in rr.events}
    for rec in ar.alerts:
        assert set(rec.alert.event_ids) <= events and set(rec.observation_ids) <= obs
        assert rec.alert.entity_ids and rec.reason and rec.frame_ids


@pytest.mark.parametrize("name", SCENARIOS)
def test_alert_stage_is_deterministic_and_leaves_reasoning_untouched(name, data_dir):
    rr, ar, _ = _run(name, data_dir)
    before = rr.model_dump()
    assert generate_alerts(rr, CONFIG) == ar
    assert rr.model_dump() == before
