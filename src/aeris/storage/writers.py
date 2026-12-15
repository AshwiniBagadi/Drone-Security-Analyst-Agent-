"""Write side of the repositories: each ``save_*`` writes one aggregate inside the caller's
transaction. Nothing here commits; ``AerisDatabase.save_run`` owns the transaction.
"""

import sqlite3
from collections.abc import Iterable

from aeris.alerts.models import AlertRecord, AlertReport, AlertStatus, SuppressedAlert
from aeris.ingestion.models import IngestionReport
from aeris.perception.pipeline import PerceptionReport
from aeris.reasoning.models import ReasoningReport
from aeris.storage.codec import enum_value, jdump, observation_search_text, opt_time, to_db_time
from aeris.storage.connection import IntegrityViolation
from aeris.storage.schema import RELATION_BY_NAME

LOITERING_RULE = "loitering"


def insert(conn: sqlite3.Connection, table: str, row: dict[str, object]) -> None:
    cols = ", ".join(row)
    marks = ", ".join("?" for _ in row)
    conn.execute(f"INSERT INTO {table} ({cols}) VALUES ({marks})", tuple(row.values()))


def link(
    conn: sqlite3.Connection, relation: str, run_id: str, owner_id: str, targets: Iterable[str]
) -> None:
    """Store an ordered list of references; a missing target fails on the foreign key."""
    r = RELATION_BY_NAME[relation]
    for pos, target in enumerate(targets):
        insert(
            conn,
            relation,
            {"run_id": run_id, r.owner_col: owner_id, "pos": pos, r.target_col: target},
        )


# ------------------------------------------------------------------------------------ ingestion
def save_ingestion(
    conn: sqlite3.Connection,
    run_id: str,
    report: IngestionReport,
    perception: PerceptionReport | None,
) -> None:
    for item in report.ordered_frames:
        f = item.frame
        insert(
            conn,
            "frames",
            {
                "run_id": run_id,
                "frame_id": f.frame_id,
                "timestamp": to_db_time(f.timestamp),
                "zone": f.zone.value,
                "drone_id": f.drone_id,
                "sequence": f.sequence,
                "description": f.description,
                "telemetry_ref": f.telemetry_id,
                "arrival_index": item.arrival_index,
                "out_of_order": int(item.out_of_order),
            },
        )
    for t in report.telemetry:
        insert(
            conn,
            "telemetry",
            {
                "run_id": run_id,
                "telemetry_id": t.telemetry_id,
                "timestamp": to_db_time(t.timestamp),
                "drone_id": t.drone_id,
                "latitude": t.latitude,
                "longitude": t.longitude,
                "altitude_m": t.altitude_m,
                "battery_pct": t.battery_pct,
                "zone": enum_value(t.zone),
            },
        )
    for k in report.telemetry_links:
        insert(
            conn,
            "frame_telemetry_links",
            {
                "run_id": run_id,
                "frame_id": k.frame_id,
                "method": k.method.value,
                "telemetry_id": k.telemetry_id,
                "delta_s": k.delta_s,
                "reason": enum_value(k.reason),
                "candidate_ids": jdump(k.candidate_ids),
            },
        )
    for d in report.gaps:
        g = d.gap
        insert(
            conn,
            "monitoring_gaps",
            {
                "run_id": run_id,
                "gap_id": g.gap_id,
                "zone": enum_value(g.zone),
                "start_time": to_db_time(g.start_time),
                "end_time": to_db_time(g.end_time),
                "reason": g.reason.value,
                "missing_sequences": jdump(g.missing_sequences),
                "after_frame_id": d.after_frame_id,
                "before_frame_id": d.before_frame_id,
                "after_sequence": d.after_sequence,
                "before_sequence": d.before_sequence,
            },
        )
    for pos, i in enumerate(report.issues):
        insert(
            conn,
            "ingestion_issues",
            {
                "run_id": run_id,
                "pos": pos,
                "code": i.code.value,
                "severity": i.severity.value,
                "message": i.message,
                "frame_ids": jdump(i.frame_ids),
                "telemetry_ids": jdump(i.telemetry_ids),
            },
        )
    for c in report.conflicts:
        insert(
            conn,
            "ingestion_conflicts",
            {
                "run_id": run_id,
                "record_type": c.record_type,
                "record_id": c.record_id,
                "differing_fields": jdump(c.differing_fields),
                "versions": jdump([v.model_dump(mode="json") for v in c.versions]),
            },
        )
    rejected = [*report.rejected_frames, *report.rejected_telemetry]
    for pos, r in enumerate(rejected):
        insert(
            conn,
            "rejected_records",
            {
                "run_id": run_id,
                "pos": pos,
                "record_type": r.record_type,
                "source_index": r.index,
                "record_id": r.record_id,
                "errors": jdump(r.errors),
            },
        )
    if perception is not None:
        for p in perception.frames:
            insert(
                conn,
                "frame_perception",
                {
                    "run_id": run_id,
                    "frame_id": p.frame_id,
                    "status": p.status.value,
                    "warnings": jdump([w.model_dump(mode="json") for w in p.warnings]),
                },
            )


# ------------------------------------------------------------------------------------ reasoning
def save_reasoning(conn: sqlite3.Connection, run_id: str, rr: ReasoningReport) -> None:
    for e in rr.entities:
        insert(
            conn,
            "entities",
            {
                "run_id": run_id,
                "entity_id": e.entity_id,
                "object_type": e.object_type.value,
                "color": e.attributes.color,
                "make": e.attributes.make,
                "model": e.attributes.model,
                "plate": e.attributes.plate,
                "first_seen": to_db_time(e.first_seen),
                "last_seen": to_db_time(e.last_seen),
                "last_zone": e.last_zone.value,
            },
        )
    for o in rr.observations:
        insert(
            conn,
            "observations",
            {
                "run_id": run_id,
                "observation_id": o.observation_id,
                "frame_id": o.frame_id,
                "timestamp": to_db_time(o.timestamp),
                "zone": o.zone.value,
                "kind": o.kind.value,
                "object_type": enum_value(o.object_type),
                "color": o.attributes.color,
                "make": o.attributes.make,
                "model": o.attributes.model,
                "plate": o.attributes.plate,
                "action": enum_value(o.action),
                "visibility": enum_value(o.visibility),
                "confidence": o.confidence,
                "entity_id": o.entity_id,
                "association_confidence": o.association_confidence,
                "search_text": observation_search_text(o),
            },
        )
    for e in rr.entities:
        link(conn, "entity_observations", run_id, e.entity_id, e.observation_ids)
    for d in rr.decisions:
        insert(
            conn,
            "association_decisions",
            {
                "run_id": run_id,
                "observation_id": d.observation_id,
                "frame_id": d.frame_id,
                "outcome": d.outcome.value,
                "entity_id": d.entity_id,
                "compatible_entity_ids": jdump(d.compatible_entity_ids),
                "rejected": jdump([x.model_dump(mode="json") for x in d.rejected]),
                "supporting_observation_ids": jdump(d.supporting_observation_ids),
                "reason": d.reason,
            },
        )
    evidence = {ev.event_id: ev for ev in rr.evidence}
    for e in rr.events:
        insert(
            conn,
            "events",
            {
                "run_id": run_id,
                "event_id": e.event_id,
                "type": e.type.value,
                "zone": e.zone.value,
                "start_time": to_db_time(e.start_time),
                "end_time": to_db_time(e.end_time),
                "timing": e.timing.value,
                "confidence": e.confidence,
                "summary": e.summary,
            },
        )
        link(conn, "event_entities", run_id, e.event_id, e.entity_ids)
        link(conn, "event_observations", run_id, e.event_id, e.observation_ids)
        ev = evidence.get(e.event_id)
        if ev is not None:
            insert(
                conn,
                "event_evidence",
                {
                    "run_id": run_id,
                    "event_id": e.event_id,
                    "rule": ev.rule,
                    "local_start": ev.local_start,
                    "local_end": ev.local_end,
                    "spans_local_midnight": int(ev.spans_local_midnight),
                    "timing_note": ev.timing_note,
                    "caveats": jdump(ev.caveats),
                },
            )
            link(conn, "event_frames", run_id, e.event_id, ev.frame_ids)
            link(conn, "event_gaps", run_id, e.event_id, ev.overlapping_gap_ids)
    for c in rr.candidate_events:
        insert(
            conn,
            "candidate_events",
            {
                "run_id": run_id,
                "candidate_id": c.candidate_id,
                "candidate_type": c.candidate_type.value,
                "zone": c.zone.value,
                "object_type": enum_value(c.object_type),
                "start_time": to_db_time(c.start_time),
                "end_time": to_db_time(c.end_time),
                "timing": c.timing.value,
                "local_start": c.local_start,
                "local_end": c.local_end,
                "uncertainty_reasons": jdump([r.value for r in c.uncertainty_reasons]),
                "uncertainty_detail": c.uncertainty_detail,
                "not_confirmed_because": c.not_confirmed_because,
                "min_observation_confidence": c.min_observation_confidence,
                "caveats": jdump(c.caveats),
                "summary": c.summary,
            },
        )
        link(conn, "candidate_entities", run_id, c.candidate_id, c.entity_hypothesis_ids)
        link(conn, "candidate_observations", run_id, c.candidate_id, c.observation_ids)
        link(conn, "candidate_frames", run_id, c.candidate_id, c.frame_ids)
        link(conn, "candidate_gaps", run_id, c.candidate_id, c.overlapping_gap_ids)
    for t in rr.timelines:
        insert(
            conn,
            "zone_timelines",
            {"run_id": run_id, "zone": t.zone.value, "never_observed": int(t.never_observed)},
        )
        for s in t.samples:
            insert(
                conn,
                "zone_samples",
                {
                    "run_id": run_id,
                    "zone": t.zone.value,
                    "frame_id": s.frame_id,
                    "timestamp": to_db_time(s.timestamp),
                    "state": s.state.value,
                    "observation_ids": jdump(s.observation_ids),
                },
            )
        for pos, iv in enumerate(t.intervals):
            insert(
                conn,
                "zone_intervals",
                {
                    "run_id": run_id,
                    "zone": t.zone.value,
                    "pos": pos,
                    "start_time": to_db_time(iv.start_time),
                    "end_time": to_db_time(iv.end_time),
                    "start_frame_id": iv.start_frame_id,
                    "end_frame_id": iv.end_frame_id,
                    "kind": iv.kind.value,
                    "gap_id": iv.gap_id,
                    "drone_gap_ids": jdump(iv.drone_gap_ids),
                },
            )
    for lf in rr.loitering_findings:
        insert(
            conn,
            "loitering_findings",
            {
                "run_id": run_id,
                "finding_id": lf.finding_id,
                "entity_id": lf.entity_id,
                "zone": lf.zone.value,
                "object_type": lf.object_type.value,
                "dwell_event_id": lf.dwell_event_id,
                "trigger_observation_id": lf.trigger_observation_id,
                "trigger_frame_id": lf.trigger_frame_id,
                "trigger_time": to_db_time(lf.trigger_time),
                "run_start_time": to_db_time(lf.run_start_time),
                "duration_s": lf.duration_s,
                "threshold_s": lf.threshold_s,
            },
        )
        link(conn, "loitering_observations", run_id, lf.finding_id, lf.observation_ids)
    for rf in rr.restricted_zone_findings:
        insert(
            conn,
            "restricted_zone_findings",
            {
                "run_id": run_id,
                "finding_id": rf.finding_id,
                "zone": rf.zone.value,
                "observation_id": rf.observation_id,
                "frame_id": rf.frame_id,
                "time": to_db_time(rf.time),
                "object_type": rf.object_type.value,
                "confidence": rf.confidence,
                "entity_id": rf.entity_id,
                "entry_event_id": rf.entry_event_id,
                "qualifies": int(rf.qualifies),
                "reason": rf.reason,
                "identity_ambiguous": int(rf.identity_ambiguous),
                "presence_event_id": rf.presence_event_id,
                "ambiguity_reason": rf.ambiguity_reason,
                "entry_established": int(rf.entry_established),
                "entry_basis": rf.entry_basis,
            },
        )
        link(
            conn, "restricted_compatible_entities", run_id, rf.finding_id, rf.compatible_entity_ids
        )
        link(conn, "restricted_entry_basis", run_id, rf.finding_id, rf.entry_basis_observation_ids)


# ---------------------------------------------------------------------------------------- alerts
def _finding_kind(rule_id: str) -> str:
    return "loitering" if rule_id == LOITERING_RULE else "restricted_zone"


def _finding_exists(conn: sqlite3.Connection, run_id: str, kind: str, finding_id: str) -> bool:
    table = "loitering_findings" if kind == "loitering" else "restricted_zone_findings"
    row = conn.execute(
        f"SELECT 1 FROM {table} WHERE run_id = ? AND finding_id = ?", (run_id, finding_id)
    ).fetchone()
    return row is not None


def save_alert(conn: sqlite3.Connection, run_id: str, rec: AlertRecord) -> None:
    a = rec.alert
    kind = _finding_kind(a.rule_id)
    if not _finding_exists(conn, run_id, kind, rec.finding_id):
        raise IntegrityViolation(
            f"alert {a.alert_id} cites {kind} finding {rec.finding_id}, which is not stored"
        )
    insert(
        conn,
        "alerts",
        {
            "run_id": run_id,
            "alert_id": a.alert_id,
            "rule_id": a.rule_id,
            "severity": a.severity.value,
            "alert_timestamp": to_db_time(a.timestamp),
            "zone": enum_value(a.zone),
            "message": a.message,
            "recommendation": a.recommendation,
            "status": rec.status.value,
            "incident_id": rec.incident_id,
            "incident_key": rec.incident_key,
            "finding_kind": kind,
            "finding_id": rec.finding_id,
            "trigger_frame_id": rec.trigger_frame_id,
            "trigger_observation_id": rec.trigger_observation_id,
            "first_occurrence": to_db_time(rec.first_occurrence),
            "last_occurrence": to_db_time(rec.last_occurrence),
            "occurrence_count": rec.occurrence_count,
            "repeat_finding_ids": jdump(rec.repeat_finding_ids),
            "reason": rec.reason,
            "new_incident_because": rec.new_incident_because,
            "severity_rationale": rec.severity_rationale,
            "identity_confirmed": int(rec.identity_confirmed),
            "requires_manual_review": int(rec.requires_manual_review),
            "review_reason": rec.review_reason,
            "evidence_caveats": jdump(rec.evidence_caveats),
            "condition_ended_event_id": rec.condition_ended_event_id,
            "condition_ended_at": opt_time(rec.condition_ended_at),
        },
    )
    link(conn, "alert_events", run_id, a.alert_id, a.event_ids)
    link(conn, "alert_gaps", run_id, a.alert_id, a.gap_ids)
    link(conn, "alert_entities", run_id, a.alert_id, a.entity_ids)
    link(conn, "alert_observations", run_id, a.alert_id, rec.observation_ids)
    link(conn, "alert_frames", run_id, a.alert_id, rec.frame_ids)
    link(conn, "alert_compatible_entities", run_id, a.alert_id, rec.compatible_entity_ids)
    link(conn, "alert_ambiguity_candidates", run_id, a.alert_id, rec.ambiguity_candidate_ids)
    for pos, h in enumerate(rec.history):
        _insert_history(conn, run_id, a.alert_id, pos, h.status, h.at, h.note)


def _insert_history(conn, run_id, alert_id, pos, status: AlertStatus, at, note: str) -> None:
    insert(
        conn,
        "alert_history",
        {
            "run_id": run_id,
            "alert_id": alert_id,
            "pos": pos,
            "status": status.value,
            "at": to_db_time(at),
            "note": note,
        },
    )


def save_suppressed(
    conn: sqlite3.Connection, run_id: str, items: Iterable[SuppressedAlert]
) -> None:
    for pos, s in enumerate(items):
        insert(
            conn,
            "suppressed_alerts",
            {
                "run_id": run_id,
                "pos": pos,
                "finding_id": s.finding_id,
                "rule_id": s.rule_id,
                "zone": s.zone.value,
                "frame_id": s.frame_id,
                "time": to_db_time(s.time),
                "reason": s.reason.value,
                "detail": s.detail,
                "duplicate_of_alert_id": s.duplicate_of_alert_id,
                "incident_id": s.incident_id,
            },
        )


def save_alerts(conn: sqlite3.Connection, run_id: str, report: AlertReport) -> None:
    for rec in report.alerts:
        save_alert(conn, run_id, rec)
    save_suppressed(conn, run_id, report.suppressed)


def update_alert_lifecycle(conn: sqlite3.Connection, run_id: str, rec: AlertRecord) -> None:
    """Persist a status change. The stored history must be a prefix of the new one: history is
    append-only, so a record that rewrites or shortens it is refused."""
    stored = conn.execute(
        "SELECT status, at, note FROM alert_history WHERE run_id = ? AND alert_id = ? ORDER BY pos",
        (run_id, rec.alert.alert_id),
    ).fetchall()
    if not stored:
        raise IntegrityViolation(f"alert {rec.alert.alert_id} is not stored in run {run_id}")
    new = [(h.status.value, to_db_time(h.at), h.note) for h in rec.history]
    if new[: len(stored)] != [tuple(r) for r in stored]:
        raise IntegrityViolation("alert history is append-only; the new history rewrites it")
    for pos in range(len(stored), len(rec.history)):
        h = rec.history[pos]
        _insert_history(conn, run_id, rec.alert.alert_id, pos, h.status, h.at, h.note)
    conn.execute(
        "UPDATE alerts SET status = ? WHERE run_id = ? AND alert_id = ?",
        (rec.status.value, run_id, rec.alert.alert_id),
    )
