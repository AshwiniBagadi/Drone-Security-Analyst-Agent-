"""Historical search: filters, playback, evidence separation and read-only behaviour."""

from datetime import date, datetime, time, timedelta
from zoneinfo import ZoneInfo

import pytest

from aeris.app import database_session, playback_times, run_ids_for, seed_scenarios
from aeris.app.search import (
    MAX_TEXT,
    SearchError,
    SearchFilter,
    View,
    evidence,
    local_range,
    search,
)
from aeris.models.common import ObjectType, Zone
from aeris.models.event import EventType
from tests.unit.storage_builders import BLUE, EMPTY, f, saved
from tests.unit.test_app_layer import CFG, settings

TZ = "Asia/Kolkata"
IST = ZoneInfo(TZ)


@pytest.fixture(scope="module")
def db(tmp_path_factory):
    s = settings(tmp_path_factory.mktemp("search"))
    with database_session(s) as database:
        seed_scenarios(database, s, CFG)
        yield database


@pytest.mark.parametrize("view", list(View))
def test_each_view_returns_records_of_its_own_scope(db, view):
    everything = search(db, view, run_ids_for("All"), limit=1000)
    assert everything.total == len(everything.rows) > 0
    assert [r.at for r in everything.rows] == sorted((r.at for r in everything.rows), reverse=True)
    per_scope = [search(db, view, run_ids_for(k), limit=1000) for k in "ABC"]
    assert sum(r.total for r in per_scope) == everything.total
    for key, result in zip("ABC", per_scope, strict=True):
        assert {r.run_id for r in result.rows} <= set(run_ids_for(key))


@pytest.mark.parametrize("view", [View.FRAMES, View.OBSERVATIONS, View.EVENTS, View.CANDIDATES])
def test_zone_filter(db, view):
    for zone in Zone:
        rows = search(db, view, run_ids_for("All"), SearchFilter(zone=zone), limit=1000).rows
        for row in rows:
            record = getattr(row.record, "frame", row.record)
            assert record.zone is zone


def test_object_and_event_type_filters(db):
    ids = run_ids_for("All")
    people = search(db, View.OBSERVATIONS, ids, SearchFilter(object_type=ObjectType.PERSON))
    assert people.rows and all(r.record.object_type is ObjectType.PERSON for r in people.rows)
    dwell = search(db, View.EVENTS, ids, SearchFilter(event_type=EventType.DWELL))
    assert dwell.rows and all(r.record.type is EventType.DWELL for r in dwell.rows)
    vehicles = search(db, View.VEHICLES, ids, SearchFilter(object_type=ObjectType.PERSON))
    assert vehicles.total == 0


def test_text_search_matches_literally(db):
    hits = search(db, View.FRAMES, run_ids_for("All"), SearchFilter(text="warehouse"))
    assert hits.rows and all("warehouse" in r.record.frame.description.lower() for r in hits.rows)


@pytest.mark.parametrize(
    "text",
    [
        "'; DROP TABLE frames; --",
        'a" OR "b',
        "NEAR(person, 2)",
        "description:person*",
        "((( AND NOT",
        "x " * 100,
        "पार्किंग ☂",
    ],
)
@pytest.mark.parametrize("view", list(View))
def test_hostile_text_is_searched_safely(db, view, text):
    before = list(db.conn.iterdump())
    result = search(db, view, run_ids_for("All"), SearchFilter(text=text[:MAX_TEXT]))
    assert result.total >= 0
    assert list(db.conn.iterdump()) == before


@pytest.mark.parametrize(("text", "word"), [("!!! ??? ...", "letters"), ("a" * 201, "too long")])
def test_unsearchable_text_is_explained_not_reported_as_no_results(db, text, word):
    result = search(db, View.FRAMES, run_ids_for("All"), SearchFilter(text=text))
    assert word in result.notice and result.rows == []


def test_local_dates_cover_whole_days_and_cross_midnight():
    start, end = local_range(TZ, date(2025, 1, 16), None, date(2025, 1, 16), None)
    assert start == datetime(2025, 1, 16, tzinfo=IST)
    assert end == datetime(2025, 1, 16, 23, 59, 59, 999999, tzinfo=IST)
    start, end = local_range(TZ, date(2025, 1, 16), time(23, 55), date(2025, 1, 17), time(0, 5))
    assert end - start == timedelta(minutes=10, seconds=59, microseconds=999999)
    for bad in [(None, time(1), None, None), (date(2025, 1, 2), None, date(2025, 1, 1), None)]:
        with pytest.raises(SearchError):
            local_range(TZ, *bad)


def test_a_local_range_selects_across_local_midnight(db):
    ids = run_ids_for("B")
    start, end = local_range(TZ, date(2025, 1, 16), time(23, 50), date(2025, 1, 17), time(0, 20))
    rows = search(db, View.FRAMES, ids, SearchFilter(start=start, end=end)).rows
    days = {r.at.astimezone(IST).date() for r in rows}
    assert days == {date(2025, 1, 16), date(2025, 1, 17)}
    assert all(start <= r.at <= end for r in rows)
    only_first = local_range(TZ, None, None, date(2025, 1, 16), None)[1]
    rows = search(db, View.FRAMES, ids, SearchFilter(end=only_first), limit=1000).rows
    assert rows and {r.at.astimezone(IST).date() for r in rows} == {date(2025, 1, 16)}


@pytest.mark.parametrize("view", list(View))
def test_nothing_after_the_reference_time_is_returned(db, view):
    ids = run_ids_for("All")
    for t in playback_times(db, ids)[::3]:
        result = search(db, view, ids, reference=t, limit=1000)
        for row in result.rows:
            assert row.at <= t
            frames = evidence(db, row, t)
            assert [e.frame.frame.frame_id for e in frames] and len(frames) == len(row.frame_ids)
            assert all(e.frame.frame.timestamp <= t for e in frames)
        assert all(g.item.gap.start_time < t for g in result.gaps)


def test_an_event_waits_for_all_of_its_evidence(db):
    ids = run_ids_for("B")
    dwell = search(db, View.EVENTS, ids, SearchFilter(event_type=EventType.DWELL)).rows[0]
    just_before = dwell.at - timedelta(seconds=1)
    shown = search(db, View.EVENTS, ids, reference=just_before, limit=1000).rows
    assert dwell.key not in {r.key for r in shown}
    later_start = SearchFilter(start=dwell.at + timedelta(days=1))
    assert "after the reference" in search(db, View.EVENTS, ids, later_start, dwell.at).notice


def test_confirmed_and_candidate_events_never_mix(db):
    ids = run_ids_for("All")
    events = search(db, View.EVENTS, ids, limit=1000).rows
    candidates = search(db, View.CANDIDATES, ids, limit=1000).rows
    assert candidates and events
    assert all(r.record_id.startswith("EV-") for r in events)
    assert all(r.record_id.startswith("CAND-") for r in candidates)


def test_vehicle_groups_are_hypotheses_built_only_from_visible_sightings():
    store = saved([f("V1", 0, "main_gate", BLUE), f("V2", 60, "main_gate", BLUE)])[0]
    (track,) = search(store, View.VEHICLES, ["r1"]).rows
    assert track.frame_ids == ("V1", "V2")
    first = store.ingestion.frames("r1")[0].frame.timestamp
    (early,) = search(store, View.VEHICLES, ["r1"], reference=first).rows
    assert early.frame_ids == ("V1",) and early.record.last_seen == first


def test_empty_results_report_coverage_and_gaps():
    store = saved([f("E1", 0, "garage", EMPTY), f("E2", 7200, "garage", EMPTY)])[0]
    none = search(store, View.VEHICLES, ["r1"], SearchFilter(zone=Zone.GARAGE))
    assert (none.total, none.frames_in_range, len(none.gaps)) == (0, 2, 1)
    unseen = search(store, View.FRAMES, ["r1"], SearchFilter(zone=Zone.WAREHOUSE))
    assert (unseen.total, unseen.frames_in_range, unseen.notice) == (0, 0, None)


def test_truncation_is_reported(db):
    ids = run_ids_for("All")
    full = search(db, View.FRAMES, ids, limit=1000)
    cut = search(db, View.FRAMES, ids, limit=5)
    assert cut.truncated and not full.truncated
    assert (len(cut.rows), cut.total) == (5, full.total)
    assert cut.rows == full.rows[:5]


def test_searching_and_inspecting_changes_nothing(db):
    before = list(db.conn.iterdump())
    for view in View:
        for row in search(db, view, run_ids_for("All"), limit=1000).rows:
            evidence(db, row, None)
    assert list(db.conn.iterdump()) == before


def test_restricted_entry_and_presence_are_labelled_on_evidence(db):
    rows = search(db, View.EVENTS, run_ids_for("B"), SearchFilter(zone=Zone.WAREHOUSE)).rows
    findings = [x for r in rows for e in evidence(db, r, None) for x in e.findings]
    assert any("entry established" in x for x in findings)
    store = saved([f("W1", 0, "warehouse", "A person is walking inside.")])[0]
    (row,) = search(store, View.FRAMES, ["r1"]).rows
    assert "presence only" in evidence(store, row, None)[0].findings[0]
