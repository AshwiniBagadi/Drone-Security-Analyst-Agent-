"""Phase 9: the agent over the three persisted scenarios (mock model, real tools, real data).

Reference time: 2025-01-16 20:00 UTC = 2025-01-17 01:30 in Kolkata, so 'today' at the property
is 2025-01-17 although the UTC date is the 16th. Scenario B straddles local midnight.
"""

from datetime import UTC, datetime
from zoneinfo import ZoneInfo

import pytest

from aeris.agent import Agent
from aeris.llm import MockLLMClient
from aeris.models.common import Zone
from aeris.storage import HistoryQueries
from tests.unit.agent_builders import (
    NOW_AFTER_LOCAL_MIDNIGHT,
    TZ,
    clock,
    scenario_agent,
    scenario_db,
)

IST = ZoneInfo(TZ)


@pytest.fixture(scope="module")
def world():
    db = scenario_db()
    return db, HistoryQueries(db.conn)


def ask(world, question, **kw):
    _, q = world
    return Agent(MockLLMClient(), q, TZ, clock(NOW_AFTER_LOCAL_MIDNIGHT), **kw).ask(question)


def names(a):
    return [t.call.name for t in a.tool_calls]


def test_alerts_today_use_the_property_date_not_the_utc_date(world):
    a = ask(world, "What security alerts were generated today?")
    assert names(a) == ["get_alerts"]
    assert "ALR-001" in a.text and "ALR-002" in a.text and "scenario_b_security" in a.text
    assert a.interpreted_ranges[0]["start_utc"].startswith("2025-01-16T18:30:00")
    persisted = {x.item.alert.alert_id for x in world[1].get_alerts()}
    assert {e.record_id for e in a.evidence if e.kind == "alert"} == persisted


def test_alerts_yesterday_are_empty_because_they_happened_after_local_midnight(world):
    a = ask(world, "What security alerts were generated yesterday?")
    assert names(a) == ["get_alerts"] and "No matching records were found" in a.text
    assert not [e for e in a.evidence if e.kind == "alert"]


def test_evidence_for_the_restricted_zone_alert_shows_an_established_entry(world):
    a = ask(world, "Show the evidence supporting alert ALR-002")
    assert names(a) == ["get_alerts", "get_alert_evidence"] and a.rounds == 2
    assert "entry established: True" in a.text and "B-F009" in a.text and "B-F020" in a.text
    assert "entry: a transition into the restricted zone is established" in a.text
    frames = {e.record_id for e in a.evidence if e.kind == "frame"}
    assert {"B-F009", "B-F020"} <= frames
    assert not any("PRESENCE" in x for x in a.limitations)


def test_person_inside_the_warehouse_cites_the_exact_observations(world):
    a = ask(world, "Has a person been observed inside the warehouse?")
    direct = world[1].search_observations(zone=Zone.WAREHOUSE)
    person_ids = {
        x.item.observation_id
        for x in direct
        if x.item.object_type and x.item.object_type.value == "person"
    }
    assert names(a) == ["search_observations"] and person_ids == {"OBS-B-F020-01", "OBS-B-F021-01"}
    assert person_ids <= {e.record_id for e in a.evidence if e.kind == "observation"}
    assert all(
        x.run_id == "scenario_b_security" for x in direct if x.item.observation_id in person_ids
    )
    assert "scenario_a_normal" not in a.text  # nobody was in A's warehouse
    assert any("not continuous monitoring" in x for x in a.limitations)


def test_warehouse_gaps_are_reported_as_unknown_not_empty(world):
    a = ask(world, "Were there any monitoring gaps in the warehouse?")
    assert names(a) == ["get_monitoring_gaps"]
    assert "GAP-warehouse-20250118T033100Z" in a.text and "GAP-SEQ-D1-6" in a.text
    assert "UNKNOWN, not empty" in a.text and "scenario_c_edge_cases" in a.text
    assert "confirmed empty: True" not in a.text


def test_candidate_events_stay_candidates(world):
    a = ask(world, "Were there any possible events?")
    assert names(a) == ["get_candidate_events"]
    assert "CAND-001" in a.text and "CAND-002" in a.text
    assert a.text.count("CANDIDATE, NOT CONFIRMED") == 2 and "CONFIRMED dwell" not in a.text
    assert any("NOT confirmed events" in x for x in a.limitations)


def test_blue_suv_last_seen_matches_the_stored_entity_hypothesis(world):
    a = ask(world, "When was a blue SUV last seen?")
    assert names(a) == ["get_vehicle_history"]
    track = world[1].get_vehicle_history(color="blue", object_type=None).tracks[0]
    assert track.entity.entity_id == "ENT-001" and track.run_id == "scenario_a_normal"
    assert "entity HYPOTHESIS ENT-001" in a.text and "Not proof of one vehicle" in a.text
    last_local = track.last_seen.astimezone(IST)
    assert last_local.strftime("%Y-%m-%d %H:%M") in a.text


def test_zone_inside_a_gap_is_unknown_in_the_run_that_has_the_gap(world):
    a = ask(world, "Is the warehouse empty at 09:10 on 2025-01-18?")  # inside C's 09:01-09:27 gap
    assert names(a) == ["get_location_status"]
    assert "scenario_c_edge_cases] warehouse at 2025-01-18 09:10:00: monitoring_gap" in a.text
    assert "confirmed empty: True" not in a.text
    assert any("explicit empty evidence" in x for x in a.limitations)


def test_midnight_crossing_range_returns_exactly_the_stored_observations(world):
    q = "Show all observations from the main gate between 2025-01-16T23:30 and 2025-01-17T00:10"
    a = ask(world, q)
    assert names(a) == ["search_observations"]
    rng = a.interpreted_ranges[0]
    assert rng["start_utc"].startswith("2025-01-16T18:00") and rng["end_utc"].startswith(
        "2025-01-16T18:40"
    )
    direct = world[1].search_observations(
        zone=Zone.MAIN_GATE,
        start=datetime(2025, 1, 16, 18, 0, tzinfo=UTC),
        end=datetime(2025, 1, 16, 18, 40, tzinfo=UTC),
    )
    assert direct
    got = {e.record_id for e in a.evidence if e.kind == "observation"}
    assert got == {x.item.observation_id for x in direct}
    days = {x.item.timestamp.astimezone(IST).date().isoformat() for x in direct}
    assert days == {"2025-01-16", "2025-01-17"}  # the range really crosses local midnight


def test_the_agent_never_changes_the_database(world):
    db, _ = world
    before = {r: db.runs.counts(r) for r in db.runs.list_ids()}
    for question in ("alerts today", "evidence for alert ALR-001", "gaps in the warehouse"):
        ask(world, question)
    assert {r: db.runs.counts(r) for r in db.runs.list_ids()} == before
    assert [r.status.value for r in db.alerts.alerts("scenario_b_security")] == ["new", "new"]


def test_scenario_agent_helper_builds_a_working_agent():
    assert scenario_agent().ask("alerts today").tool_calls[0].call.name == "get_alerts"
