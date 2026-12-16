"""The application composition layer: settings, seeding, sessions and the overview view model."""

import threading
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from aeris.alerts.lifecycle import acknowledge, resolve
from aeris.alerts.models import AlertStatus
from aeris.app import (
    SCENARIOS,
    AppSettings,
    build_overview,
    database_session,
    playback_times,
    run_ids_for,
    run_pipeline,
    seed_scenarios,
)
from aeris.config import load_config
from aeris.datasets.loader import load_raw_scenario
from aeris.models.alert import AlertSeverity
from aeris.models.common import Zone
from aeris.reasoning.models import SampleState, ZoneStateKind
from aeris.storage import HistoryQueries
from tests.unit.storage_builders import scenario

ROOT = Path(__file__).resolve().parents[2]
CFG = load_config(ROOT / "config" / "property.json")
LATER = datetime(2030, 1, 1, tzinfo=UTC)


def settings(tmp_path: Path) -> AppSettings:
    return AppSettings.from_env({"AERIS_DB_PATH": str(tmp_path / "db" / "a.db")}, base_dir=ROOT)


@pytest.fixture
def seeded(tmp_path):
    s = settings(tmp_path)
    with database_session(s) as db:
        assert [r.status for r in seed_scenarios(db, s, CFG)] == ["created"] * 3
        yield s, db


def test_settings_defaults_and_overrides(tmp_path):
    s = AppSettings.from_env({}, base_dir=tmp_path)
    assert s.db_path == tmp_path / "data/processed/aeris.db"
    assert s.data_dir == tmp_path / "data/raw"
    assert s.config_path == tmp_path / "config/property.json"
    other = AppSettings.from_env(
        {"AERIS_DB_PATH": "x.db", "AERIS_DATA_DIR": "  "}, base_dir=tmp_path
    )
    assert other.db_path == tmp_path / "x.db"
    assert other.data_dir == tmp_path / "data/raw"  # blank = unset
    assert s.display_path(s.db_path) == "data/processed/aeris.db"
    assert s.display_path(Path("/elsewhere/secret/z.db")) == "z.db"


def test_scenario_selection():
    assert run_ids_for("B") == ["scenario_b_security"]
    assert run_ids_for("All") == [s.run_id for s in SCENARIOS]
    with pytest.raises(ValueError):
        run_ids_for("D")


@pytest.mark.parametrize("key", ["A", "B", "C"])
def test_pipeline_matches_the_tested_composition(key):
    run_id = run_ids_for(key)[0]
    raw = load_raw_scenario(ROOT / "data" / "raw" / f"{run_id}.json")
    result = run_pipeline(raw.frames, raw.telemetry, CFG, raw.rejected)
    expected = scenario(run_id)
    assert tuple(result) == tuple(expected)


def test_session_creates_the_folder_and_closes(tmp_path):
    s = settings(tmp_path)
    with database_session(s) as db:
        assert s.db_path.exists()
    with pytest.raises(Exception, match="closed"):
        db.conn.execute("SELECT 1")


def test_each_thread_can_open_its_own_session(seeded):
    s, _ = seeded
    seen = []

    def work():
        with database_session(s) as other:
            seen.append(len(other.runs.list_ids()))

    thread = threading.Thread(target=work)
    thread.start()
    thread.join()
    assert seen == [3]


def test_seeding_is_idempotent_and_keeps_alert_history(seeded):
    s, db = seeded
    record = HistoryQueries(db.conn).get_alerts(run_id="scenario_b_security")[0]
    at = LATER
    db.update_alert(record.run_id, acknowledge(record.item, at, "seen"))
    other = HistoryQueries(db.conn).get_alerts(run_id="scenario_b_security")[1]
    db.update_alert(other.run_id, resolve(other.item, at + timedelta(seconds=1), "done"))

    with database_session(s) as again:
        assert [r.status for r in seed_scenarios(again, s, CFG)] == ["unchanged"] * 3
        after = {a.item.alert.alert_id: a.item for a in HistoryQueries(again.conn).get_alerts()}
    assert after[record.item.alert.alert_id].status is AlertStatus.ACKNOWLEDGED
    assert after[record.item.alert.alert_id].history[-1].note == "seen"
    assert after[other.item.alert.alert_id].status is AlertStatus.RESOLVED

    view = build_overview(db, run_ids_for("All"))
    assert view.status_counts[AlertStatus.ACKNOWLEDGED] == 1
    assert view.status_counts[AlertStatus.RESOLVED] == 1
    assert view.active_alerts == 1


def test_a_conflicting_run_is_reported_and_never_replaced(seeded):
    s, db = seeded
    db.conn.execute("UPDATE runs SET content_hash = 'different' WHERE run_id LIKE 'scenario_b%'")
    record = HistoryQueries(db.conn).get_alerts(run_id="scenario_b_security")[0]
    db.update_alert(record.run_id, acknowledge(record.item, LATER))

    results = {r.run_id: r for r in seed_scenarios(db, s, CFG)}
    assert results["scenario_b_security"].status == "conflict"
    assert not results["scenario_b_security"].ok
    assert results["scenario_a_normal"].status == "unchanged"
    kept = HistoryQueries(db.conn).get_alerts(run_id="scenario_b_security")[0].item
    assert kept.status is AlertStatus.ACKNOWLEDGED


def test_an_unreadable_scenario_is_an_error_result(tmp_path):
    s = AppSettings.from_env(
        {"AERIS_DB_PATH": str(tmp_path / "a.db"), "AERIS_DATA_DIR": str(tmp_path)}, base_dir=ROOT
    )
    with database_session(s) as db:
        results = seed_scenarios(db, s, CFG)
        assert [r.status for r in results] == ["error"] * 3
        assert db.runs.list_ids() == []


def test_overview_counts_and_scenario_filtering(seeded):
    _, db = seeded
    everything = build_overview(db, run_ids_for("All"))
    assert everything.frame_count == 20 + 23 + 12
    assert everything.total_alerts == everything.active_alerts == 2
    assert everything.severity_counts == {
        AlertSeverity.LOW: 0,
        AlertSeverity.MEDIUM: 1,
        AlertSeverity.HIGH: 1,
    }
    assert len(everything.gaps) == 2
    assert [c.item.candidate_id for c in everything.candidates] != []
    queries = HistoryQueries(db.conn)
    assert len(everything.events) == len(queries.get_events())
    assert len(everything.candidates) == len(queries.get_candidate_events())

    a = build_overview(db, run_ids_for("A"))
    assert (a.total_alerts, len(a.gaps), a.frame_count) == (0, 0, 20)
    c = build_overview(db, run_ids_for("C"))
    assert (c.total_alerts, len(c.gaps), len(c.candidates)) == (0, 2, 2)
    assert {r.run_id for r in c.events} <= {"scenario_c_edge_cases"}
    assert [z.zone for z in c.zones] == list(Zone)


def test_reference_time_hides_later_records(seeded):
    _, db = seeded
    ids = run_ids_for("B")
    times = playback_times(db, ids)
    assert times == sorted(set(times))
    start = build_overview(db, ids, times[0])
    end = build_overview(db, ids, times[-1])
    assert start.total_alerts == 0 and end.total_alerts == 2
    assert start.frame_count < end.frame_count
    assert all(e.item.end_time <= times[0] for e in start.events)


def test_zone_states_never_report_empty_without_evidence(seeded):
    _, db = seeded
    empty_kinds = {ZoneStateKind.OBSERVED_EMPTY, ZoneStateKind.EMPTY_BETWEEN_SAMPLES}
    for key in "ABC":
        ids = run_ids_for(key)
        for t in playback_times(db, ids):
            for z in build_overview(db, ids, t).zones:
                if z.state_at_reference in empty_kinds:
                    states = HistoryQueries(db.conn).get_location_status(z.zone, t, run_id=ids[0])
                    assert states[0].confirmed_empty


def test_zone_state_inside_a_gap(seeded):
    _, db = seeded
    ids = run_ids_for("C")
    gap = next(
        g.item.gap for g in build_overview(db, ids).gaps if g.item.gap.zone is Zone.WAREHOUSE
    )
    inside = gap.start_time + (gap.end_time - gap.start_time) / 2
    zone = next(z for z in build_overview(db, ids, inside).zones if z.zone is Zone.WAREHOUSE)
    assert zone.state_at_reference is ZoneStateKind.MONITORING_GAP
    assert zone.last_sample_state in set(SampleState)


def test_a_zone_with_no_sample_yet_is_unknown(seeded):
    _, db = seeded
    ids = run_ids_for("B")
    first = playback_times(db, ids)[0]
    unsampled = [z for z in build_overview(db, ids, first).zones if z.last_sample_at is None]
    assert unsampled
    assert {z.state_at_reference for z in unsampled} <= {
        ZoneStateKind.UNKNOWN,
        ZoneStateKind.NEVER_OBSERVED,
    }
