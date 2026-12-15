"""Ingestion -> perception -> reasoning on the three scenarios, scored against ground truth."""

from datetime import UTC, datetime

import pytest

from aeris.config import load_config
from aeris.datasets.loader import load_ground_truth, load_raw_scenario
from aeris.ingestion import ingest
from aeris.perception import MockPerceiver, perceive_report
from aeris.reasoning import ZoneStateKind as K
from aeris.reasoning import reason
from aeris.reasoning.evaluation import evaluate_reasoning
from tests.conftest import ROOT, SCENARIOS

CONFIG = load_config(ROOT / "config" / "property.json")


def _run(name, data_dir):
    raw = load_raw_scenario(data_dir / "raw" / f"{name}.json")
    truth = load_ground_truth(data_dir / "annotations" / f"{name}.json")
    ing = ingest(raw.frames, raw.telemetry, CONFIG, raw.rejected)
    per = perceive_report(ing, MockPerceiver())
    return ing, per, reason(ing, per, CONFIG), truth


@pytest.mark.parametrize("name", ["scenario_a_normal", "scenario_b_security"])
def test_scenarios_a_and_b_events_match_ground_truth_exactly(name, data_dir):
    _, _, rr, truth = _run(name, data_dir)
    ev = evaluate_reasoning(truth, rr)
    assert (ev.all_events.false_positives, ev.all_events.false_negatives) == (0, 0)
    assert (ev.all_events.precision, ev.all_events.recall, ev.all_events.f1) == (1.0, 1.0, 1.0)
    assert ev.set_aside_uncertain_events == []
    assert ev.entities.false_positives == ev.entities.false_negatives == 0
    assert ev.unlabelled_observations == []


@pytest.mark.parametrize(
    ("name", "pairs"), [("scenario_a_normal", 15), ("scenario_b_security", 12)]
)
def test_entity_pairs_are_perfect_where_the_annotation_has_multi_sighting_entities(
    name, pairs, data_dir
):
    _, _, rr, truth = _run(name, data_dir)
    e = evaluate_reasoning(truth, rr).entities
    assert (e.true_positives, e.precision, e.recall, e.f1) == (pairs, 1.0, 1.0, 1.0)


def test_scenario_b_the_third_person_is_not_asserted_to_be_the_second(data_dir):
    """Annotation: person_3 *might* be person_2 (possible_same_as) - never asserted."""
    _, _, rr, _ = _run("scenario_b_security", data_dir)
    assert len(rr.entities) == 3
    by_obs = {o.observation_id: o.entity_id for o in rr.observations}
    assert by_obs["OBS-B-F017-01"] != by_obs["OBS-B-F020-01"]
    d = next(x for x in rr.decisions if x.observation_id == "OBS-B-F020-01")
    assert {r.reason for r in d.rejected} >= {"no shared attribute evidence and different zone"}


def test_scenario_b_findings_match_alerts_inputs_and_non_alerts(data_dir):
    _, _, rr, truth = _run("scenario_b_security", data_dir)
    ev = evaluate_reasoning(truth, rr)
    for part in (ev.loitering, ev.restricted_zone):
        assert part.missed == [] and part.unexpected == [] and part.non_alert_violations == []
    assert ev.loitering.produced == ["main_gate:B-F016"]
    (lf,) = rr.loitering_findings
    assert lf.duration_s == 360.0  # 240 s at B-F015 did not trigger
    assert ev.restricted_zone.produced == ["warehouse:B-F020"]


def test_scenario_a_has_no_findings_false_positive_baseline(data_dir):
    _, _, rr, _ = _run("scenario_a_normal", data_dir)
    assert rr.loitering_findings == [] and rr.restricted_zone_findings == []
    assert len(rr.entities) == 1 and rr.entities[0].attributes.color == "blue"
    assert [v.zone.value for v in rr.visits] == ["main_gate", "parking_lot", "main_gate"]


def test_scenario_a_estimated_span_has_a_caveat(data_dir):
    _, _, rr, _ = _run("scenario_a_normal", data_dir)
    dwell = [e for e in rr.events if e.timing.value == "estimated_span"]
    assert len(dwell) == 1
    assert any("estimate" in c for c in rr.evidence_for(dwell[0].event_id).caveats)


def test_scenario_c_every_certain_event_matches_ground_truth(data_dir):
    _, _, rr, truth = _run("scenario_c_edge_cases", data_dir)
    ev = evaluate_reasoning(truth, rr)
    assert (ev.certain_events.false_positives, ev.certain_events.false_negatives) == (0, 0)
    assert ev.certain_events.f1 == 1.0 and ev.certain_events.true_positives == 8


def test_scenario_c_known_disagreement_uncertain_person_events(data_dir):
    """Annotation expects two LOW-CONFIDENCE events (C-EV09 entry, C-EV10 exit) for the uncertain
    'maybe a person' (C-F007). Project rule for this stage: no event from an uncertain
    observation, so they are not produced. This is an annotation/policy difference, not a defect;
    the annotation is unchanged and the difference is pinned here."""
    _, _, rr, truth = _run("scenario_c_edge_cases", data_dir)
    ev = evaluate_reasoning(truth, rr)
    assert ev.set_aside_uncertain_events == ["C-EV09", "C-EV10"]
    assert ev.all_events.missed == ["C-EV09", "C-EV10"] and ev.all_events.unexpected == []
    assert (ev.all_events.true_positives, ev.all_events.recall) == (8, 0.8)
    assert all(e.uncertain for e in truth.expected_events if e.event_ref in ("C-EV09", "C-EV10"))
    assert "OBS-C-F007-01" not in {i for e in rr.events for i in e.observation_ids}


def test_scenario_c_entities_are_not_forced_together(data_dir):
    _, _, rr, _ = _run("scenario_c_edge_cases", data_dir)
    ids = {o.observation_id: o.entity_id for o in rr.observations}
    person, truck, partial, uncertain = (
        ids["OBS-C-F004-01"], ids["OBS-C-F004-02"], ids["OBS-C-F005-01"], ids["OBS-C-F007-01"],
    )  # fmt: skip
    assert len({person, truck, partial}) == 3 and uncertain is None
    assert rr.summary.entities == 3 and rr.summary.not_associable_observations == 1


def test_scenario_c_gaps_never_become_empty_and_exits_carry_the_drone_gap_caveat(data_dir):
    ing, _, rr, _ = _run("scenario_c_edge_cases", data_dir)
    warehouse = rr.timeline(next(t.zone for t in rr.timelines if t.zone.value == "warehouse"))
    mid = datetime(2025, 1, 18, 3, 45, tzinfo=UTC)
    assert warehouse.state_at(mid).kind is K.MONITORING_GAP
    assert [e for e in rr.events if e.zone.value == "warehouse"] == []  # no empty period, no entry
    seq_gap = next(g.gap.gap_id for g in ing.gaps if g.gap.zone is None)
    exits = [e for e in rr.events if e.type.value == "zone_exit"]
    assert len(exits) == 3
    assert all(seq_gap in rr.evidence_for(e.event_id).overlapping_gap_ids for e in exits)


def test_scenario_c_empty_period_stops_at_the_uncertain_detection(data_dir):
    _, _, rr, _ = _run("scenario_c_edge_cases", data_dir)
    gate = [
        e for e in rr.events if e.type.value == "zone_empty_period" and e.zone.value == "main_gate"
    ]
    assert [rr.evidence_for(e.event_id).frame_ids for e in gate] == [["C-F008", "C-F011"]]
    assert (
        rr.timeline(gate[0].zone).state_at(datetime(2025, 1, 18, 3, 37, tzinfo=UTC)).kind
        is K.UNCERTAIN
    )


def test_scenario_b_empty_period_spans_local_midnight_with_one_utc_date(data_dir):
    _, _, rr, _ = _run("scenario_b_security", data_dir)
    lot = next(
        e
        for e in rr.events
        if e.type.value == "zone_empty_period" and e.zone.value == "parking_lot"
    )
    ev = rr.evidence_for(lot.event_id)
    assert lot.start_time.date() == lot.end_time.date() and ev.spans_local_midnight
    assert ev.local_start[:10] != ev.local_end[:10]  # the local calendar date changes
    assert ev.local_start[11:16] == "23:46" and ev.local_end[11:16] == "00:15"


@pytest.mark.parametrize("name", SCENARIOS)
def test_evidence_references_are_complete_and_real(name, data_dir):
    ing, _, rr, _ = _run(name, data_dir)
    frame_times = {i.frame.frame_id: i.frame.timestamp for i in ing.ordered_frames}
    obs_ids = {o.observation_id for o in rr.observations}
    assert [e.event_id for e in rr.events] == [x.event_id for x in rr.evidence]
    for e in rr.events:
        ev = rr.evidence_for(e.event_id)
        assert set(e.observation_ids) <= obs_ids
        assert all(
            frame_times[f] == t for f, t in zip(ev.frame_ids, ev.frame_timestamps, strict=True)
        )
        assert e.start_time == min(ev.frame_timestamps) and e.end_time == max(ev.frame_timestamps)
    for ent in rr.entities:
        assert set(ent.observation_ids) <= obs_ids


@pytest.mark.parametrize("name", SCENARIOS)
def test_reasoning_is_deterministic_and_inputs_are_untouched(name, data_dir):
    ing, per, first, _ = _run(name, data_dir)
    before = per.model_dump()
    assert reason(ing, per, CONFIG) == first
    assert per.model_dump() == before  # perception output was not modified
    assert all(o.entity_id is None for o in per.observations)


def test_scenario_c_candidates_reconcile_c_ev09_and_c_ev10_without_confirming_them(data_dir):
    """The two annotated uncertain events are represented as CANDIDATES, scored separately."""
    _, _, rr, truth = _run("scenario_c_edge_cases", data_dir)
    ev = evaluate_reasoning(truth, rr)
    c = ev.candidate_events
    assert (c.true_positives, c.false_positives, c.false_negatives) == (2, 0, 0)
    assert (c.precision, c.recall, c.f1) == (1.0, 1.0, 1.0) and c.by_type["zone_entry"]["tp"] == 1
    # the confirmed-event scores are exactly what they were before candidates existed
    assert ev.set_aside_uncertain_events == ["C-EV09", "C-EV10"]
    assert (ev.all_events.true_positives, ev.all_events.recall) == (8, 0.8)
    assert ev.all_events.missed == ["C-EV09", "C-EV10"]
    assert (ev.certain_events.true_positives, ev.certain_events.f1) == (8, 1.0)
    entry, exit_ = rr.candidate_events
    assert (entry.candidate_type.value, exit_.candidate_type.value) == (
        "possible_zone_entry",
        "possible_zone_exit",
    )
    assert entry.observation_ids == ["OBS-C-F007-01"] and exit_.frame_ids == ["C-F007", "C-F008"]
    assert not {entry.candidate_id, exit_.candidate_id} & {e.event_id for e in rr.events}
    assert "OBS-C-F007-01" not in {i for e in rr.events for i in e.observation_ids}


@pytest.mark.parametrize("name", ["scenario_a_normal", "scenario_b_security"])
def test_scenarios_a_and_b_have_no_candidates(name, data_dir):
    _, _, rr, truth = _run(name, data_dir)
    assert rr.candidate_events == []
    assert evaluate_reasoning(truth, rr).candidate_events.true_positives == 0
