"""Scenario file parsing and consistency.

These tests check the *datasets*, not the (unbuilt) pipeline. The time-based rules are re-derived
with the reference definitions in ``tests/reference_rules.py`` to prove the hand-written
annotations agree with the raw data and the configured rule parameters.
"""

import json
from collections import defaultdict
from datetime import timedelta

import pytest

from aeris.config import load_config
from aeris.datasets import (
    check_references,
    duplicate_frame_ids,
    load_ground_truth,
    load_raw_scenario,
)
from aeris.models import EventTiming, EventType, ObservationKind, Zone
from tests import reference_rules as ref
from tests.conftest import ROOT, SCENARIOS

CONFIG = load_config(ROOT / "config" / "property.json")


@pytest.fixture(params=SCENARIOS)
def scenario(request, data_dir):
    name = request.param
    return (
        name,
        load_raw_scenario(data_dir / "raw" / f"{name}.json"),
        load_ground_truth(data_dir / "annotations" / f"{name}.json"),
    )


def _walk(node):
    if isinstance(node, dict):
        for k, v in node.items():
            yield k
            yield from _walk(v)
    elif isinstance(node, list):
        for v in node:
            yield from _walk(v)


def _when(raw):
    return {f.frame_id: f.timestamp for f in raw.frames}


def _where(raw):
    return {f.frame_id: f.zone for f in raw.frames}


# ---- parsing -----------------------------------------------------------------------------
def test_files_exist_and_ids_match(scenario, data_dir):
    name, raw, truth = scenario
    assert raw.scenario_id == name == truth.scenario_id
    assert (data_dir / "raw" / f"{name}.json").is_file()
    assert (data_dir / "annotations" / f"{name}.json").is_file()


def test_raw_files_contain_no_answers(data_dir):
    forbidden = ("expected", "ground_truth", "ground-truth", "annotation", "alert", "event")
    for name in SCENARIOS:
        keys = set(_walk(json.loads((data_dir / "raw" / f"{name}.json").read_text("utf-8"))))
        assert not [k for k in keys if any(w in k.lower() for w in forbidden)], name


def test_ground_truth_is_labelled_as_simulated(scenario):
    _, _, truth = scenario
    assert "simulated" in truth.disclaimer.lower() and "not real-world" in truth.disclaimer.lower()


def test_annotation_assumptions_equal_project_config(scenario):
    """Answer keys must use the same rule parameters as the configuration (no silent drift)."""
    _, _, truth = scenario
    assert truth.assumptions == CONFIG.monitoring


def test_expected_record_counts(scenario):
    name, raw, truth = scenario
    expected = {
        "scenario_a_normal": dict(frames=20, telemetry=20, rejected=0, obs=20, events=11, gaps=0),
        "scenario_b_security": dict(frames=23, telemetry=23, rejected=0, obs=23, events=13, gaps=0),
        "scenario_c_edge_cases": dict(
            frames=13, telemetry=9, rejected=1, obs=13, events=10, gaps=2
        ),
    }[name]
    assert len(raw.frames) == expected["frames"]
    assert len(raw.telemetry) == expected["telemetry"]
    assert len(raw.rejected) == expected["rejected"]
    assert len(truth.expected_observations) == expected["obs"]
    assert len(truth.expected_events) == expected["events"]
    assert len(truth.expected_gaps) == expected["gaps"]


# ---- references --------------------------------------------------------------------------
def test_ground_truth_references_are_consistent(scenario):
    _, raw, truth = scenario
    assert check_references(raw, truth) == []


def test_reference_checker_detects_problems(data_dir):
    raw = load_raw_scenario(data_dir / "raw" / "scenario_b_security.json")
    truth = load_ground_truth(data_dir / "annotations" / "scenario_b_security.json")

    bad_obs = [truth.expected_observations[0].model_copy(update={"frame_id": "B-NOPE"})]
    problems = check_references(raw, truth.model_copy(update={"expected_observations": bad_obs}))
    assert any("unknown frame_id B-NOPE" in p for p in problems)

    shifted = truth.expected_events[0].model_copy(
        update={"end_time": truth.expected_events[0].end_time + timedelta(seconds=1)}
    )
    problems = check_references(
        raw, truth.model_copy(update={"expected_events": [shifted, *truth.expected_events[1:]]})
    )
    assert any("do not match evidence frame times" in p for p in problems)

    other = truth.model_copy(update={"scenario_id": "scenario_a_normal"})
    assert any("mismatch" in p for p in check_references(raw, other))

    no_events = truth.model_copy(update={"expected_events": []})  # alerts now dangle
    assert any("unknown event_ref" in p for p in check_references(raw, no_events))


# ---- duplicates / ordering / sequence / telemetry ----------------------------------------
def test_duplicate_frame_ids_match_ground_truth(scenario):
    _, raw, truth = scenario
    assert duplicate_frame_ids(raw.frames) == truth.ingestion_issues.duplicate_frame_ids


def test_duplicate_frames_are_identical_copies(scenario):
    _, raw, _ = scenario
    seen = {}
    for f in raw.frames:
        assert seen.setdefault(f.frame_id, f) == f


def test_out_of_order_frames_match_ground_truth(scenario):
    _, raw, truth = scenario
    latest, late = None, []
    for f in raw.frames:  # arrival order
        if latest is not None and f.timestamp < latest:
            late.append(f.frame_id)
        latest = f.timestamp if latest is None else max(latest, f.timestamp)
    assert late == truth.ingestion_issues.out_of_order_frame_ids


def test_missing_sequence_numbers_match_ground_truth(scenario):
    _, raw, truth = scenario
    found = ref.missing_sequences([f.sequence for f in raw.frames])
    assert found == truth.ingestion_issues.missing_sequence_numbers


def test_telemetry_problems_match_ground_truth(scenario):
    _, raw, truth = scenario
    issues = truth.ingestion_issues
    assert [r.record_id for r in raw.rejected] == issues.rejected_telemetry_ids
    usable = {t.telemetry_id for t in raw.telemetry}
    none_ref = [f.frame_id for f in raw.frames if f.telemetry_id is None]
    unusable = [
        f.frame_id
        for f in raw.frames
        if f.telemetry_id is not None and f.telemetry_id not in usable
    ]
    assert sorted(set(none_ref)) == sorted(issues.frames_without_telemetry_ref)
    assert sorted(set(unusable)) == sorted(issues.frames_with_unusable_telemetry_ref)


def test_invalid_telemetry_is_rejected_with_reasons(data_dir):
    raw = load_raw_scenario(data_dir / "raw" / "scenario_c_edge_cases.json")
    (bad,) = raw.rejected
    assert bad.record_type == "telemetry" and bad.record_id == "C-T006"
    assert any("latitude" in e for e in bad.errors) and any("battery_pct" in e for e in bad.errors)


# ---- chronology --------------------------------------------------------------------------
def test_clean_scenarios_arrive_in_chronological_order(data_dir):
    for name in ("scenario_a_normal", "scenario_b_security"):
        raw = load_raw_scenario(data_dir / "raw" / f"{name}.json")
        stamps = [f.timestamp for f in raw.frames]
        assert stamps == sorted(stamps), name
        assert [f.sequence for f in raw.frames] == list(range(1, len(raw.frames) + 1))


# ---- monitoring gaps (zone-specific vs drone-wide) ---------------------------------------
def test_zone_gaps_match_configured_limit(scenario):
    _, raw, truth = scenario
    rules = truth.assumptions
    by_zone = defaultdict(list)
    for f in raw.frames:
        by_zone[f.zone].append(f.timestamp)
    found = sorted(
        (zone, a, b)
        for zone, times in by_zone.items()
        for a, b in ref.zone_gaps(times, rules.expected_frame_interval_s, rules.gap_grace_period_s)
    )
    expected = sorted(
        (g.zone, g.start_time, g.end_time) for g in truth.expected_gaps if g.zone is not None
    )
    assert found == expected


def test_drone_wide_gaps_have_no_inferred_zone(scenario):
    _, _, truth = scenario
    for g in truth.expected_gaps:
        assert (g.reason.value == "missing_sequence") == (g.zone is None)


def test_no_empty_observation_inside_a_gap(scenario):
    _, raw, truth = scenario
    when, where = _when(raw), _where(raw)
    for g in truth.expected_gaps:
        for o in truth.expected_observations:
            if o.kind is ObservationKind.EMPTY and (g.zone is None or where[o.frame_id] == g.zone):
                assert not (g.start_time < when[o.frame_id] < g.end_time)


def test_no_empty_period_bridges_a_gap(scenario):
    _, raw, truth = scenario
    when = _when(raw)
    limit = truth.assumptions.gap_limit_s
    for ev in truth.expected_events:
        if ev.type is EventType.ZONE_EMPTY_PERIOD:
            stamps = sorted(when[f] for f in ev.evidence_frame_ids)
            assert all(s <= limit for s in ref.spacings_s(stamps)), ev.event_ref


def test_scenario_a_boundary_sits_exactly_on_the_gap_limit(data_dir):
    """A's warehouse is silent for exactly 1200 s: not a gap (limit is 1200 + 300)."""
    raw = load_raw_scenario(data_dir / "raw" / "scenario_a_normal.json")
    times = [f.timestamp for f in raw.frames if f.zone is Zone.WAREHOUSE]
    assert max(ref.spacings_s(times)) == 1200
    assert ref.zone_gaps(times, 1200, 300) == []
    assert ref.zone_gaps(times, 900, 0) != []  # without tolerance it would be flagged


def test_scenario_c_warehouse_gap_is_not_an_empty_period(data_dir):
    truth = load_ground_truth(data_dir / "annotations" / "scenario_c_edge_cases.json")
    (gap,) = [g for g in truth.expected_gaps if g.zone is Zone.WAREHOUSE]
    assert not [
        e
        for e in truth.expected_events
        if e.type is EventType.ZONE_EMPTY_PERIOD and e.zone is Zone.WAREHOUSE
    ]
    assert gap.after_frame_id == "C-F003" and gap.before_frame_id == "C-F013"
    assert (gap.end_time - gap.start_time).total_seconds() == 1560  # > 1500 limit


# ---- event timing ------------------------------------------------------------------------
def test_event_timing_follows_evidence_spacing(scenario):
    _, raw, truth = scenario
    when = _when(raw)
    tolerance = truth.assumptions.loitering.max_sighting_spacing_s
    for ev in truth.expected_events:
        stamps = [when[f] for f in ev.evidence_frame_ids]
        if ev.type is EventType.DWELL:
            assert ev.timing.value == ref.span_timing(stamps, tolerance), ev.event_ref
        if ev.type is EventType.ZONE_ENTRY:
            assert ev.timing is EventTiming.FIRST_SEEN and ev.start_time == ev.end_time
        if ev.type is EventType.ZONE_EXIT:
            assert ev.timing is EventTiming.WITHIN_WINDOW and ev.end_time > ev.start_time


def test_scenario_a_parked_vehicle_dwell_is_only_estimated(data_dir):
    truth = load_ground_truth(data_dir / "annotations" / "scenario_a_normal.json")
    by_ref = {e.event_ref: e for e in truth.expected_events}
    assert by_ref["A-EV05"].timing is EventTiming.SAMPLED_SPAN  # 40 s apart at the gate
    assert by_ref["A-EV08"].timing is EventTiming.ESTIMATED_SPAN  # 450 s / 600 s apart


# ---- alerts re-derived from the rules ----------------------------------------------------
def test_expected_loitering_alerts_match_rule_definition(scenario):
    _, raw, truth = scenario
    rule = truth.assumptions.loitering
    when, where = _when(raw), _where(raw)
    labels = {e.label: e for e in truth.expected_entities}
    derived = set()
    for label, entity in labels.items():
        if entity.object_type not in rule.object_types:
            continue
        for zone in rule.zones:
            frames = sorted(
                (f for f in entity.frame_ids if where[f] is zone), key=lambda f: when[f]
            )
            for i in ref.loitering_triggers(
                [when[f] for f in frames], rule.threshold_s, rule.max_sighting_spacing_s
            ):
                derived.add((label, frames[i]))
    expected = {
        (a.entity_labels[0], a.trigger_frame_id)
        for a in truth.expected_alerts
        if a.rule_id == "loitering"
    }
    assert derived == expected


def test_expected_restricted_zone_alerts_match_rule_definition(scenario):
    _, _, truth = scenario
    rule = truth.assumptions.restricted_zone
    uncertain = {o.object_label: o.uncertain for o in truth.expected_observations if o.object_label}
    kinds = {e.label: e.object_type for e in truth.expected_entities}
    derived = {
        ev.event_ref
        for ev in truth.expected_events
        if ev.type is EventType.ZONE_ENTRY
        and ref.restricted_zone_applies(
            rule,
            ev.zone,
            kinds[ev.entity_labels[0]],
            0.3 if uncertain[ev.entity_labels[0]] else None,
        )
    }
    expected = {
        r
        for a in truth.expected_alerts
        if a.rule_id == "restricted_zone_entry"
        for r in a.event_refs
    }
    assert derived == expected


# ---- scenario-specific content -----------------------------------------------------------
def test_scenario_a_has_no_alerts_gaps_or_people(data_dir):
    truth = load_ground_truth(data_dir / "annotations" / "scenario_a_normal.json")
    assert truth.expected_alerts == [] and truth.expected_gaps == []
    assert all(o.object_type != "person" for o in truth.expected_observations)
    empties = [o for o in truth.expected_observations if o.kind is ObservationKind.EMPTY]
    assert len(empties) == 14


def test_scenario_b_alerts_follow_rules_not_the_clock(data_dir):
    truth = load_ground_truth(data_dir / "annotations" / "scenario_b_security.json")
    assert {a.rule_id for a in truth.expected_alerts} == {"loitering", "restricted_zone_entry"}
    loiter = next(a for a in truth.expected_alerts if a.rule_id == "loitering")
    assert loiter.trigger_frame_id == "B-F016"  # re-derived from timestamps in the test above
    # The person walking past just before local midnight is explicitly a non-alert.
    near_midnight = [n for n in truth.expected_non_alerts if "B-F005" in n.frame_ids]
    assert any(n.rule_id == "loitering" for n in near_midnight)
    # A repeat of the loitering alert on the next frame is explicitly forbidden.
    assert any(n.frame_ids == ["B-F017"] for n in truth.expected_non_alerts)


def test_scenario_b_second_person_is_only_a_possible_match(data_dir):
    truth = load_ground_truth(data_dir / "annotations" / "scenario_b_security.json")
    third = next(e for e in truth.expected_entities if e.label == "person_3")
    assert third.possible_same_as == ["person_2"]  # hypothesis only, not merged


def test_scenario_c_covers_every_edge_case(data_dir):
    raw = load_raw_scenario(data_dir / "raw" / "scenario_c_edge_cases.json")
    truth = load_ground_truth(data_dir / "annotations" / "scenario_c_edge_cases.json")
    obs = truth.expected_observations
    assert sum(1 for o in obs if o.frame_id == "C-F004") == 2  # multi-object frame
    (partial,) = [o for o in obs if o.visibility is not None]
    assert partial.unknown_attributes == ["color", "make", "model", "plate"]
    assert partial.attributes.color is None and partial.object_type == "vehicle"
    assert [o.frame_id for o in obs if o.uncertain] == ["C-F007"]
    assert {g.reason.value for g in truth.expected_gaps} == {
        "no_frames_in_interval",
        "missing_sequence",
    }
    assert sum(1 for o in obs if o.frame_id == "C-F005") == 1  # duplicate is one detection
    assert [f.frame_id for f in raw.frames].count("C-F005") == 2


def test_uncertain_events_are_flagged(data_dir):
    truth = load_ground_truth(data_dir / "annotations" / "scenario_c_edge_cases.json")
    assert {e.event_ref for e in truth.expected_events if e.uncertain} == {"C-EV09", "C-EV10"}
