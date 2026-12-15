"""Phase 8: schema, foreign keys, atomic/idempotent writes, round trips, lifecycle persistence."""

import sqlite3
from datetime import UTC, datetime, timedelta, timezone

import pytest

from aeris.alerts import AlertStatus, acknowledge, resolve
from aeris.storage import (
    SCHEMA_VERSION,
    AerisDatabase,
    IntegrityViolation,
    RunConflictError,
    SchemaVersionError,
    open_database,
)
from aeris.storage.codec import to_db_time
from aeris.storage.connection import initialize, schema_version
from aeris.storage.schema import FTS_TABLES, RELATIONS
from tests.unit.storage_builders import (
    EMPTY,
    WALK,
    ambiguous_frames,
    entry_frames,
    f,
    pipeline,
    presence_frames,
    saved,
)

T = datetime(2025, 3, 1, 10, 0, tzinfo=UTC)


def names(conn, kind="table"):
    rows = conn.execute("SELECT name FROM sqlite_master WHERE type = ?", (kind,)).fetchall()
    return {r[0] for r in rows}


# -- initialisation / schema -------------------------------------------------------------------
def test_initialization_creates_schema_version_and_enforces_foreign_keys():
    conn = open_database()
    tables = names(conn)
    assert {"runs", "frames", "observations", "events", "candidate_events", "alerts"} <= tables
    assert {r.name for r in RELATIONS} <= tables and {t[0] for t in FTS_TABLES} <= tables
    assert schema_version(conn) == SCHEMA_VERSION
    assert conn.execute("PRAGMA foreign_keys").fetchone()[0] == 1


def test_initialize_twice_is_a_no_op_and_a_newer_schema_is_refused(tmp_path):
    path = tmp_path / "aeris.db"
    open_database(path).close()
    conn = open_database(path)  # reopen: nothing is re-created or lost
    assert initialize(conn) == SCHEMA_VERSION
    conn.execute("PRAGMA user_version = 99")
    conn.close()
    with pytest.raises(SchemaVersionError):
        open_database(path)


def test_candidate_events_and_confirmed_events_are_different_tables():
    conn = open_database()
    event_cols = {r[1] for r in conn.execute("PRAGMA table_info(events)")}
    cand_cols = {r[1] for r in conn.execute("PRAGMA table_info(candidate_events)")}
    assert "candidate_id" not in event_cols and "event_id" not in cand_cols


# -- foreign keys ------------------------------------------------------------------------------
def test_foreign_keys_reject_dangling_references():
    db, q, p = saved(entry_frames())
    conn = db.conn
    with pytest.raises(sqlite3.IntegrityError):  # observation of a frame that does not exist
        conn.execute(
            "INSERT INTO observations (run_id, observation_id, frame_id, timestamp, zone, kind, "
            "search_text) VALUES ('r1', 'X', 'NO-FRAME', '2025-01-01T00:00:00.000000Z', "
            "'garage', 'empty', 'x')"
        )
    with pytest.raises(sqlite3.IntegrityError):  # alert citing an event that does not exist
        conn.execute(
            "INSERT INTO alert_events (run_id, alert_id, pos, event_id) "
            "VALUES ('r1', 'ALERT-001', 9, 'EV-NOPE')"
        )
    with pytest.raises(sqlite3.IntegrityError):  # a candidate id cannot stand in for an event id
        conn.execute(
            "INSERT INTO alert_events (run_id, alert_id, pos, event_id) "
            "VALUES ('r1', 'ALERT-001', 9, 'CAND-001')"
        )


def test_stored_references_are_all_valid_after_a_save():
    db, _, _ = saved(ambiguous_frames())
    assert db.conn.execute("PRAGMA foreign_key_check").fetchall() == []


# -- timestamps --------------------------------------------------------------------------------
def test_timestamps_are_stored_as_fixed_width_utc_and_round_trip():
    ist = timezone(timedelta(hours=5, minutes=30))
    local = datetime(2025, 3, 1, 15, 30, 0, 250000, tzinfo=ist)
    assert to_db_time(local) == "2025-03-01T10:00:00.250000Z"
    assert to_db_time(T) < to_db_time(T + timedelta(microseconds=1))
    with pytest.raises(ValueError):
        to_db_time(datetime(2025, 3, 1, 10, 0))  # naive refused
    db, _, p = saved(entry_frames())
    stored = db.ingestion.frames("r1")
    assert [i.frame.timestamp for i in stored] == [
        i.frame.timestamp for i in p.ingestion.ordered_frames
    ]
    assert all(i.frame.timestamp.utcoffset() == timedelta(0) for i in stored)


# -- round trips -------------------------------------------------------------------------------
def test_pipeline_records_round_trip_unchanged():
    db, _, p = saved(ambiguous_frames())
    r = p.reasoning
    key = lambda x: next(v for k, v in x.model_dump().items() if k.endswith("_id"))  # noqa: E731
    assert sorted(db.reasoning.entities("r1"), key=key) == sorted(r.entities, key=key)
    assert sorted(db.reasoning.events("r1"), key=key) == sorted(r.events, key=key)
    assert sorted(db.reasoning.candidate_events("r1"), key=key) == sorted(
        r.candidate_events, key=key
    )
    assert db.alerts.alerts("r1") == p.alerts.alerts
    assert db.reasoning.timelines("r1") == sorted(r.timelines, key=lambda t: t.zone.value)
    for ev in r.evidence:
        assert db.reasoning.event_evidence("r1", ev.event_id) == ev


def test_entry_established_metadata_round_trips():
    for frames, established in ((entry_frames(), True), (presence_frames(), False)):
        db, _, p = saved(frames)
        (stored,) = db.reasoning.restricted_zone_findings("r1")
        assert stored == p.reasoning.restricted_zone_findings[0]
        assert stored.entry_established is established
        assert bool(stored.entry_basis) is established
        assert bool(stored.entry_basis_observation_ids) is established
        (rec,) = db.alerts.alerts("r1")
        assert rec.alert.rule_id == (
            "restricted_zone_entry" if established else "restricted_zone_presence"
        )


def test_ambiguous_identity_and_manual_review_fields_round_trip():
    db, _, p = saved(ambiguous_frames())
    (rec,) = db.alerts.alerts("r1")
    (orig,) = p.alerts.alerts
    assert rec == orig
    assert not rec.identity_confirmed and rec.requires_manual_review and rec.review_reason
    assert rec.compatible_entity_ids == ["ENT-001", "ENT-002"] and rec.alert.entity_ids == []
    (finding,) = db.reasoning.restricted_zone_findings("r1")
    assert finding.identity_ambiguous and finding.compatible_entity_ids == ["ENT-001", "ENT-002"]
    event_types = {e.event_id: e.type.value for e in db.reasoning.events("r1")}
    assert event_types[rec.alert.event_ids[0]] == "zone_presence"


def test_candidates_stay_out_of_confirmed_events():
    from tests.unit.storage_builders import MAYBE

    db, q, p = saved([f("E0", 0, "warehouse", EMPTY), f("U1", 60, "warehouse", MAYBE)])
    assert p.reasoning.candidate_events and p.alerts.alerts == []
    cand_ids = {c.candidate_id for c in db.reasoning.candidate_events("r1")}
    event_ids = {e.event_id for e in db.reasoning.events("r1")}
    assert cand_ids and not cand_ids & event_ids
    assert [c.item.candidate_id for c in q.get_candidate_events()] == sorted(cand_ids)
    assert all(e.item.event_id not in cand_ids for e in q.get_events())


# -- atomic and idempotent writes --------------------------------------------------------------
def test_a_failing_write_rolls_back_everything():
    p = pipeline(entry_frames())
    broken = p.alerts.alerts[0].model_copy(update={"finding_id": "NO-SUCH-FINDING"})
    alerts = p.alerts.model_copy(update={"alerts": [broken]})
    db = AerisDatabase()
    with pytest.raises(IntegrityViolation):
        db.save_run("r1", p.ingestion, p.reasoning, alerts, p.perception)
    for table in ("runs", "frames", "observations", "events", "alerts", "zone_samples"):
        assert db.conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0] == 0
    assert not db.conn.in_transaction
    db.save_run("r1", p.ingestion, p.reasoning, p.alerts, p.perception)  # a retry works
    assert db.runs.counts("r1")["alerts"] == 1


def test_repeated_save_is_idempotent_and_conflicts_are_not_overwritten():
    db, _, p = saved(entry_frames())
    before = db.runs.counts("r1")
    again = db.save_run("r1", p.ingestion, p.reasoning, p.alerts, p.perception)
    assert again.status == "unchanged" and again.counts == before
    other = pipeline(presence_frames())
    with pytest.raises(RunConflictError):
        db.save_run("r1", other.ingestion, other.reasoning, other.alerts, other.perception)
    assert db.runs.counts("r1") == before  # untouched
    replaced = db.save_run(
        "r1", other.ingestion, other.reasoning, other.alerts, other.perception, replace=True
    )
    assert replaced.status == "replaced" and replaced.counts["frames"] == 1


def test_alert_report_from_another_reasoning_run_is_refused():
    a, b = pipeline(entry_frames()), pipeline(ambiguous_frames())
    db = AerisDatabase()
    with pytest.raises(IntegrityViolation):
        db.save_run("r1", a.ingestion, a.reasoning, b.alerts)
    assert db.runs.list_ids() == []


def test_same_domain_ids_in_two_runs_do_not_collide():
    p = pipeline(entry_frames())
    db = AerisDatabase()
    db.save_run("day-1", p.ingestion, p.reasoning, p.alerts)
    db.save_run("day-2", p.ingestion, p.reasoning, p.alerts)
    assert db.runs.list_ids() == ["day-1", "day-2"]
    assert db.alerts.alerts("day-1") == db.alerts.alerts("day-2") == p.alerts.alerts


def test_delete_run_removes_every_trace():
    db, q, _ = saved(ambiguous_frames())
    db.delete_run("r1")
    for table in names(db.conn):
        if table.startswith("sqlite_") or table.startswith("fts_"):
            continue
        assert db.conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0] == 0, table
    q.verify_text_index()
    assert q.search_text("blue") == []


# -- alert lifecycle persistence ---------------------------------------------------------------
def test_alert_lifecycle_survives_reopening_the_database(tmp_path):
    path = tmp_path / "aeris.db"
    db, _, p = saved(entry_frames(), path=path)
    (rec,) = db.alerts.alerts("r1")
    acked = acknowledge(rec, T, "seen by operator")
    db.update_alert("r1", acked)
    resolved = resolve(acked, T + timedelta(minutes=5), "false alarm")
    db.update_alert("r1", resolved)
    db.close()

    reopened = AerisDatabase(path)
    (back,) = reopened.alerts.alerts("r1")
    assert back == resolved and back.status is AlertStatus.RESOLVED
    assert [h.status for h in back.history] == [
        AlertStatus.NEW,
        AlertStatus.ACKNOWLEDGED,
        AlertStatus.RESOLVED,
    ]
    # re-persisting the fresh pipeline output must NOT reset the operator's work
    again = reopened.save_run("r1", p.ingestion, p.reasoning, p.alerts, p.perception)
    assert again.status == "unchanged"
    assert reopened.alerts.alerts("r1")[0].status is AlertStatus.RESOLVED


def test_alert_history_is_append_only_and_unknown_alerts_are_refused():
    db, _, _ = saved(entry_frames())
    (rec,) = db.alerts.alerts("r1")
    acked = acknowledge(rec, T)
    db.update_alert("r1", acked)
    rewritten = acked.model_copy(
        update={
            "history": [acked.history[0].model_copy(update={"note": "edited"}), acked.history[1]]
        }
    )
    with pytest.raises(IntegrityViolation):
        db.update_alert("r1", rewritten)
    with pytest.raises(IntegrityViolation):
        db.update_alert(
            "r1", acked.model_copy(update={"history": acked.history[:1], "status": rec.status})
        )
    with pytest.raises(IntegrityViolation):
        db.update_alert("other-run", acked)
    assert db.alerts.alerts("r1")[0] == acked


def test_walker_text_is_stored_verbatim():
    db, _, _ = saved(entry_frames())
    assert [i.frame.description for i in db.ingestion.frames("r1")][1] == WALK
