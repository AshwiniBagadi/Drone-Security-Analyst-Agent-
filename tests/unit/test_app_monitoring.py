"""Monitoring view models: evidence-bounded zone states and timelines."""

from datetime import timedelta

import pytest

from aeris.app import build_overview, database_session, playback_times, run_ids_for, seed_scenarios
from aeris.app.monitoring import EntryKind, build_zone_cards, build_zone_timeline
from aeris.models.common import Zone
from aeris.reasoning.models import ZoneStateKind
from tests.unit.storage_builders import BLUE, EMPTY, MAYBE, REAL_CFG, f, saved
from tests.unit.test_app_layer import CFG, settings

EMPTY_STATES = {ZoneStateKind.OBSERVED_EMPTY, ZoneStateKind.EMPTY_BETWEEN_SAMPLES}


@pytest.fixture(scope="module")
def db(tmp_path_factory):
    s = settings(tmp_path_factory.mktemp("monitoring"))
    with database_session(s) as database:
        seed_scenarios(database, s, CFG)
        yield database


def card(cards, zone):
    return next(c for c in cards if c.zone is zone)


@pytest.mark.parametrize("key", ["A", "B", "C", "All"])
def test_every_scope_covers_all_four_zones(db, key):
    ids = run_ids_for(key)
    cards = build_zone_cards(db, CFG, ids)
    assert [c.zone for c in cards] == list(Zone)
    frames = sum(len(db.ingestion.frames(r)) for r in ids)
    assert sum(c.frames for c in cards) == frames
    for zone in Zone:
        entries = build_zone_timeline(db, ids, zone)
        assert sum(e.frame_id is not None for e in entries) == card(cards, zone).frames
        assert [e.at for e in entries] == sorted(e.at for e in entries)


def test_no_future_record_appears_in_playback(db):
    for key in ("A", "B", "C", "All"):
        ids = run_ids_for(key)
        for t in playback_times(db, ids):
            for c in build_zone_cards(db, CFG, ids, t):
                assert c.latest_sample_at is None or c.latest_sample_at <= t
                assert c.last_object is None or c.last_object.timestamp <= t
            for zone in Zone:
                for e in build_zone_timeline(db, ids, zone, t):
                    assert e.at is None or e.at <= t
                    assert e.until is None or e.until <= t
                    assert all(x.end_time <= t for x in (*e.events, *e.candidates))


def test_empty_is_only_claimed_at_an_explicit_empty_sample(db):
    for key in ("A", "B", "C", "All"):
        ids = run_ids_for(key)
        for t in playback_times(db, ids):
            for c in build_zone_cards(db, CFG, ids, t):
                if c.state in EMPTY_STATES:
                    assert c.state is ZoneStateKind.OBSERVED_EMPTY
                    assert c.latest_sample_at == t
            for z in build_overview(db, ids, t).zones:  # both pages agree
                assert z.state_at_reference == card(build_zone_cards(db, CFG, ids, t), z.zone).state


def test_a_monitoring_gap_is_never_confirmed_empty(db):
    ids = run_ids_for("C")
    gap = next(g for g in db.ingestion.gaps(ids[0]) if g.gap.zone is Zone.WAREHOUSE).gap
    step = (gap.end_time - gap.start_time) / 8
    for i in range(1, 8):
        t = gap.start_time + i * step
        c = card(build_zone_cards(db, CFG, ids, t), Zone.WAREHOUSE)
        assert c.state is ZoneStateKind.MONITORING_GAP and c.state not in EMPTY_STATES
        assert c.zone_gaps == 1
        entries = build_zone_timeline(db, ids, Zone.WAREHOUSE, t)
        (open_gap,) = [e for e in entries if e.kind is EntryKind.GAP]
        assert open_gap.until is None  # its end is still in the future
        assert not any(e.kind is EntryKind.EMPTY and e.at > gap.start_time for e in entries)
    done = build_zone_timeline(db, ids, Zone.WAREHOUSE)
    assert [e.until for e in done if e.kind is EntryKind.GAP] == [gap.end_time]


def test_a_synthetic_gap_between_two_empty_frames_stays_a_gap():
    store = saved([f("E1", 0, "garage", EMPTY), f("E2", 7200, "garage", EMPTY)])[0]
    start, end = (x.frame.timestamp for x in store.ingestion.frames("r1"))
    mid = start + (end - start) / 2
    c = card(build_zone_cards(store, REAL_CFG, ["r1"], mid), Zone.GARAGE)
    assert c.state is ZoneStateKind.MONITORING_GAP
    kinds = [e.kind for e in build_zone_timeline(store, ["r1"], Zone.GARAGE)]
    assert kinds == [EntryKind.EMPTY, EntryKind.GAP, EntryKind.EMPTY]


def test_between_two_empty_samples_the_state_is_unknown_in_playback():
    store = saved([f("E1", 0, "garage", EMPTY), f("E2", 600, "garage", EMPTY)])[0]
    mid = store.ingestion.frames("r1")[0].frame.timestamp + timedelta(minutes=5)
    assert card(build_zone_cards(store, REAL_CFG, ["r1"], mid), Zone.GARAGE).state is (
        ZoneStateKind.UNKNOWN
    )
    entries = build_zone_timeline(store, ["r1"], Zone.GARAGE, mid)
    assert [e.kind for e in entries] == [EntryKind.EMPTY, EntryKind.UNKNOWN]


def test_uncertain_and_inconclusive_are_not_empty():
    frames = [
        f("U1", 0, "warehouse", MAYBE),
        f("I1", 300, "garage", "The picture is too blurred to tell anything."),
    ]
    store = saved(frames)[0]
    cards = build_zone_cards(store, REAL_CFG, ["r1"])
    assert card(cards, Zone.WAREHOUSE).state is ZoneStateKind.UNCERTAIN
    assert card(cards, Zone.WAREHOUSE).last_object_uncertain
    assert card(cards, Zone.GARAGE).state is ZoneStateKind.INCONCLUSIVE
    assert card(cards, Zone.GARAGE).observations == 0
    assert build_zone_timeline(store, ["r1"], Zone.GARAGE)[0].kind is EntryKind.INCONCLUSIVE
    entry = build_zone_timeline(store, ["r1"], Zone.WAREHOUSE)[0]
    assert entry.kind is EntryKind.UNCERTAIN and entry.events == [] and entry.candidates


def test_a_zone_without_data_is_unknown(db):
    store = saved([f("V1", 0, "main_gate", BLUE)])[0]
    c = card(build_zone_cards(store, REAL_CFG, ["r1"]), Zone.GARAGE)
    assert c.state is ZoneStateKind.NEVER_OBSERVED
    assert (c.frames, c.latest_sample_at, c.last_object) == (0, None, None)
    (entry,) = build_zone_timeline(store, ["r1"], Zone.GARAGE)
    assert entry.kind is EntryKind.UNKNOWN and "No data" in entry.text


def test_drone_wide_gaps_are_shown_as_zone_unknown_everywhere(db):
    ids = run_ids_for("C")
    assert any(g.gap.zone is None for g in db.ingestion.gaps(ids[0]))
    for zone in Zone:
        wide = [e for e in build_zone_timeline(db, ids, zone) if e.drone_wide]
        assert len(wide) == 1 and wide[0].kind is EntryKind.UNKNOWN
    assert all(c.drone_wide_gaps == 1 for c in build_zone_cards(db, CFG, ids))
    assert sum(c.zone_gaps for c in build_zone_cards(db, CFG, ids)) == 1


def test_missing_telemetry_is_labelled_with_its_reason(db):
    ids = run_ids_for("C")
    entries = [e for z in Zone for e in build_zone_timeline(db, ids, z) if e.frame_id]
    missing = [e for e in entries if not e.telemetry.available]
    assert sorted(e.telemetry.reason for e in missing) == [
        "no reference no candidate",
        "reference missing",
        "reference rejected",
    ]
    linked = [e for e in entries if e.telemetry.available]
    assert linked and all(e.telemetry.sample.telemetry_id == e.telemetry.link.telemetry_id
                          for e in linked)  # fmt: skip


def test_confirmed_events_and_candidates_stay_separate(db):
    ids = run_ids_for("C")
    entries = build_zone_timeline(db, ids, Zone.MAIN_GATE)
    assert any(e.candidates for e in entries)
    for e in entries:
        assert all(x.event_id.startswith("EV-") for x in e.events)
        assert all(c.candidate_id.startswith("CAND-") for c in e.candidates)


def test_alerts_and_findings_are_referenced_on_their_trigger_frame(db):
    ids = run_ids_for("B")
    entries = build_zone_timeline(db, ids, Zone.WAREHOUSE)
    hit = next(e for e in entries if e.alerts)
    assert hit.alerts == ["ALR-002"] and "entry" in hit.findings[0]
    before = build_zone_timeline(db, ids, Zone.WAREHOUSE, hit.at - timedelta(seconds=1))
    assert not any(e.alerts or e.findings for e in before)
