"""Scenarios A/B/C: stored and retrieved records equal the pipeline output; same outcomes."""

import pytest

from aeris.alerts.evaluation import evaluate_alerts
from aeris.datasets.loader import load_ground_truth
from aeris.storage import AerisDatabase, HistoryQueries
from tests.conftest import SCENARIOS
from tests.unit.storage_builders import scenario


def by_id(items):
    return sorted(
        items, key=lambda x: next(v for k, v in x.model_dump().items() if k.endswith("_id"))
    )


@pytest.mark.parametrize("name", SCENARIOS)
def test_scenario_records_round_trip_through_sqlite(name):
    p = scenario(name)
    db = AerisDatabase()
    db.save_run(name, p.ingestion, p.reasoning, p.alerts, p.perception)
    r = p.reasoning
    assert db.ingestion.frames(name) == p.ingestion.ordered_frames
    assert db.ingestion.telemetry(name) == p.ingestion.telemetry
    assert db.ingestion.gaps(name) == sorted(p.ingestion.gaps, key=lambda g: g.gap.start_time)
    assert by_id(db.reasoning.observations(name)) == by_id(r.observations)
    assert by_id(db.reasoning.entities(name)) == by_id(r.entities)
    assert by_id(db.reasoning.events(name)) == by_id(r.events)
    assert by_id(db.reasoning.candidate_events(name)) == by_id(r.candidate_events)
    assert db.reasoning.timelines(name) == sorted(r.timelines, key=lambda t: t.zone.value)
    assert by_id(db.reasoning.loitering_findings(name)) == by_id(r.loitering_findings)
    assert by_id(db.reasoning.restricted_zone_findings(name)) == by_id(r.restricted_zone_findings)
    assert db.alerts.alerts(name) == p.alerts.alerts
    assert db.alerts.suppressed(name) == p.alerts.suppressed
    assert [db.reasoning.event_evidence(name, e.event_id) for e in r.events] == r.evidence
    assert db.conn.execute("PRAGMA foreign_key_check").fetchall() == []
    HistoryQueries(db.conn).verify_text_index()


@pytest.mark.parametrize("name", SCENARIOS)
def test_persisting_does_not_change_alert_outcomes(name, data_dir):
    p = scenario(name)
    before = evaluate_alerts(load_ground_truth(data_dir / "annotations" / f"{name}.json"), p.alerts)
    db = AerisDatabase()
    db.save_run(name, p.ingestion, p.reasoning, p.alerts, p.perception)
    again = p.alerts.model_copy(update={"alerts": db.alerts.alerts(name)})
    after = evaluate_alerts(load_ground_truth(data_dir / "annotations" / f"{name}.json"), again)
    assert after == before
    assert (before.false_positives, before.false_negatives) == (0, 0)


def test_all_three_scenarios_share_one_database_without_collisions():
    db = AerisDatabase()
    for name in SCENARIOS:
        p = scenario(name)
        assert (
            db.save_run(name, p.ingestion, p.reasoning, p.alerts, p.perception).status == "created"
        )
        assert (
            db.save_run(name, p.ingestion, p.reasoning, p.alerts, p.perception).status
            == "unchanged"
        )
    q = HistoryQueries(db.conn)
    assert db.runs.list_ids() == sorted(SCENARIOS)
    assert {a.run_id for a in q.get_alerts()} == {"scenario_b_security"}
    assert len(q.get_alerts()) == 2


def test_scenario_b_queries_answer_the_motivating_questions():
    p = scenario("scenario_b_security")
    db = AerisDatabase()
    db.save_run("b", p.ingestion, p.reasoning, p.alerts, p.perception)
    q = HistoryQueries(db.conn)
    people = q.search_observations("person warehouse")
    assert people and all(o.item.zone.value == "warehouse" for o in people)
    rules = {a.item.alert.rule_id: a for a in q.get_alerts()}
    assert set(rules) == {"loitering", "restricted_zone_entry"}
    ev = q.get_alert_evidence("b", rules["restricted_zone_entry"].item.alert.alert_id)
    assert ev.restricted_zone_finding.entry_established and len(ev.frames) == 2
    assert q.get_events(zone=ev.restricted_zone_finding.zone)


def test_scenario_c_keeps_gaps_and_candidates_apart_from_empty_and_confirmed():
    p = scenario("scenario_c_edge_cases")
    db = AerisDatabase()
    db.save_run("c", p.ingestion, p.reasoning, p.alerts, p.perception)
    q = HistoryQueries(db.conn)
    assert len(q.get_monitoring_gaps()) == len(p.ingestion.gaps) == 2
    cands = {c.item.candidate_id for c in q.get_candidate_events()}
    assert cands == {c.candidate_id for c in p.reasoning.candidate_events} and len(cands) == 2
    assert not cands & {e.item.event_id for e in q.get_events()}
    assert q.get_alerts() == []
    for g in q.get_monitoring_gaps():
        if g.item.gap.zone is not None:
            mid = g.item.gap.start_time + (g.item.gap.end_time - g.item.gap.start_time) / 2
            (status,) = q.get_location_status(g.item.gap.zone, mid, run_id="c")
            assert not status.confirmed_empty
