"""Alert views and operator actions (``aeris.app.alerts``)."""

from datetime import UTC, datetime, timedelta

from aeris.alerts.models import AlertStatus
from aeris.app import database_session, run_ids_for, seed_scenarios
from aeris.app.alerts import (
    AlertFilter,
    alert_detail,
    allowed_actions,
    change_alert_status,
    list_alerts,
)
from aeris.models.alert import AlertSeverity
from aeris.models.common import Zone
from tests.unit.storage_builders import ambiguous_frames, entry_frames, presence_frames, saved
from tests.unit.test_app_layer import CFG, settings

B = "scenario_b_security"
AT = datetime(2030, 1, 1, tzinfo=UTC)


def seeded(tmp_path):
    s = settings(tmp_path)
    with database_session(s) as db:
        seed_scenarios(db, s, CFG)
    return s


def test_counts_ignore_filters_and_filters_narrow_the_list(tmp_path):
    with database_session(seeded(tmp_path)) as db:
        ids = run_ids_for("All")
        view = list_alerts(db, ids)
        assert (view.total, view.active, len(view.rows)) == (2, 2, 2)
        assert [r.record.alert.alert_id for r in view.rows] == ["ALR-002", "ALR-001"]
        assert all(r.run_id == B and r.object_type == "person" for r in view.rows)

        def found(**kw):
            v = list_alerts(db, ids, AlertFilter(**kw))
            assert v.total == 2
            return [r.record.alert.alert_id for r in v.rows]

        assert found(severity=AlertSeverity.HIGH) == ["ALR-002"]
        assert found(zone=Zone.MAIN_GATE) == ["ALR-001"]
        assert found(rule_id="loitering") == ["ALR-001"]
        assert found(status=AlertStatus.RESOLVED) == []
        assert found(manual_review=True) == []
        assert len(found(manual_review=False)) == 2
        later = view.rows[0].record.alert.timestamp
        assert found(start=later) == ["ALR-002"]
        assert found(end=later - timedelta(seconds=1)) == ["ALR-001"]
        assert list_alerts(db, ids, reference_time=later - timedelta(seconds=1)).total == 1
        assert list_alerts(db, run_ids_for("A")).total == 0


def test_alert_ids_are_scoped_by_run(tmp_path):
    db, _, _ = saved(entry_frames(), "one", tmp_path / "two.db")
    other = saved(presence_frames(), "two", tmp_path / "two.db")[0]
    rows = list_alerts(other, ["one", "two"]).rows
    assert sorted((r.run_id, r.record.alert.alert_id) for r in rows) == [
        ("one", "ALR-001"),
        ("two", "ALR-001"),
    ]
    assert alert_detail(db, "one", "ALR-001").evidence.alert.alert.rule_id.endswith("entry")
    assert alert_detail(db, "two", "ALR-001").evidence.alert.alert.rule_id.endswith("presence")
    assert alert_detail(db, "one", "ALR-999") is None


def test_evidence_is_complete_and_matches_the_references(tmp_path):
    with database_session(seeded(tmp_path)) as db:
        for row in list_alerts(db, [B]).rows:
            d = alert_detail(db, B, row.record.alert.alert_id)
            assert d.missing == []
            assert [f.frame.frame_id for f in d.evidence.frames] == row.record.frame_ids
            assert [e.event_id for e in d.evidence.events] == row.record.alert.event_ids


def test_missing_evidence_is_reported_not_invented(tmp_path):
    with database_session(seeded(tmp_path)) as db:
        record = next(a for a in db.alerts.alerts(B) if a.alert.alert_id == "ALR-001")
        assert len(record.frame_ids) > 1
        db.conn.execute(
            "DELETE FROM loitering_findings WHERE run_id = ? AND finding_id = ?",
            (B, record.finding_id),
        )
        assert alert_detail(db, B, "ALR-001").missing == [f"finding {record.finding_id}"]


def test_entry_presence_and_ambiguous_identity_stay_distinct(tmp_path):
    entry = alert_detail(saved(entry_frames())[0], "r1", "ALR-001").evidence
    assert entry.restricted_zone_finding.entry_established
    presence = alert_detail(saved(presence_frames())[0], "r1", "ALR-001").evidence
    assert not presence.restricted_zone_finding.entry_established
    assert presence.alert.alert.rule_id == "restricted_zone_presence"

    db = saved(ambiguous_frames())[0]
    rows = list_alerts(db, ["r1"], AlertFilter(manual_review=True)).rows
    assert len(rows) == 1
    d = alert_detail(db, "r1", rows[0].record.alert.alert_id)
    assert not d.evidence.alert.identity_confirmed
    assert d.evidence.entities == []
    assert len(d.evidence.compatible_entities) == 2
    assert d.missing == []


def test_acknowledge_then_resolve_persists_across_reopen_and_reseed(tmp_path):
    s = seeded(tmp_path)
    with database_session(s) as db:
        first = change_alert_status(db, B, "ALR-001", "acknowledge", "", AT, 1)
        assert first.ok
        second = change_alert_status(
            db, B, "ALR-001", "resolve", "  guard checked  ", AT + timedelta(minutes=1), 2
        )
        assert second.ok
    with database_session(s) as db:
        assert [r.status for r in seed_scenarios(db, s, CFG)] == ["unchanged"] * 3
        record = alert_detail(db, B, "ALR-001").evidence.alert
        assert record.status is AlertStatus.RESOLVED
        assert [h.status.value for h in record.history] == ["new", "acknowledged", "resolved"]
        assert [h.note for h in record.history[1:]] == ["acknowledged", "guard checked"]
        assert list_alerts(db, [B]).active == 1


def test_refused_actions_write_nothing(tmp_path):
    with database_session(seeded(tmp_path)) as db:

        def history():
            return next(a for a in db.alerts.alerts(B) if a.alert.alert_id == "ALR-001").history

        def act(action, note="n", at=AT, expected=1, alert="ALR-001"):
            return change_alert_status(db, B, alert, action, note, at, expected).outcome

        assert act("resolve", note="   ") == "invalid"
        assert act("acknowledge", note="x" * 501) == "invalid"
        assert act("acknowledge", alert="ALR-999") == "not_found"
        assert act("acknowledge", at=datetime(2000, 1, 1, tzinfo=UTC)) == "illegal"
        assert len(history()) == 1
        assert act("acknowledge") == "done"
        assert act("acknowledge") == "stale"  # the operator saw the older state
        assert act("acknowledge", expected=2) == "illegal"
        assert act("resolve", at=AT, expected=2) == "done"
        assert act("resolve", expected=3) == "illegal"
        assert act("acknowledge", expected=3) == "illegal"
        assert len(history()) == 3


def test_a_concurrent_write_is_reported_as_stale(tmp_path, monkeypatch):
    s = seeded(tmp_path)
    with database_session(s) as db, database_session(s) as other:
        real = db.update_alert

        def someone_else_first(run_id, record):
            change_alert_status(other, B, "ALR-001", "acknowledge", "other", AT, 1)
            real(run_id, record)

        monkeypatch.setattr(db, "update_alert", someone_else_first)
        result = change_alert_status(db, B, "ALR-001", "resolve", "mine", AT + timedelta(1), 1)
        assert result.outcome == "stale"
        record = alert_detail(db, B, "ALR-001").evidence.alert
        assert [h.note for h in record.history[1:]] == ["other"]


def test_offered_actions_follow_the_status():
    assert allowed_actions(AlertStatus.NEW) == ("acknowledge", "resolve")
    assert allowed_actions(AlertStatus.ACKNOWLEDGED) == ("resolve",)
    assert allowed_actions(AlertStatus.RESOLVED) == ()
