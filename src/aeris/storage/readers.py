"""Read side: SQL rows -> the existing Pydantic models (validated again on the way out).

Every ``select_*`` returns ``InRun[...]`` records in a deterministic order (time, then run id,
then record id). ``Where`` collects optional filters; values are always bound parameters, never
formatted into SQL.
"""

import sqlite3
from collections.abc import Sequence
from typing import Any

from aeris.alerts.models import AlertRecord, SuppressedAlert
from aeris.ingestion.models import DetectedGap, IngestedFrame, TelemetryLink
from aeris.models.entity import Entity
from aeris.models.event import Event
from aeris.models.frame import Frame
from aeris.models.gap import MonitoringGap
from aeris.models.observation import Observation
from aeris.models.telemetry import TelemetrySample
from aeris.reasoning.models import (
    CandidateEvent,
    EventEvidence,
    LoiteringFinding,
    RestrictedZoneFinding,
    ZoneInterval,
    ZoneSample,
    ZoneTimeline,
)
from aeris.storage.codec import InRun, jload
from aeris.storage.schema import RELATION_BY_NAME


class Where:
    """Accumulates ``AND``-ed conditions with their bound parameters."""

    def __init__(self) -> None:
        self.clauses: list[str] = []
        self.params: list[Any] = []

    def add(self, clause: str, *params: Any) -> "Where":
        self.clauses.append(clause)
        self.params.extend(params)
        return self

    def eq(self, column: str, value: Any) -> "Where":
        return self if value is None else self.add(f"{column} = ?", value)

    def one_of(self, column: str, values: Sequence[Any] | None) -> "Where":
        if values is None:
            return self
        if not values:
            return self.add("0")  # an explicit empty list matches nothing
        return self.add(f"{column} IN ({', '.join('?' for _ in values)})", *values)

    def sql(self) -> str:
        return (" WHERE " + " AND ".join(self.clauses)) if self.clauses else ""


def _select(
    conn: sqlite3.Connection, table: str, order: str, w: Where | None, limit: int | None
) -> list[sqlite3.Row]:
    w = w or Where()
    sql = f"SELECT * FROM {table}{w.sql()} ORDER BY {order}"
    params = list(w.params)
    if limit is not None:
        sql += " LIMIT ?"
        params.append(limit)
    return conn.execute(sql, params).fetchall()


def ids_of(conn: sqlite3.Connection, relation: str, run_id: str, owner_id: str) -> list[str]:
    r = RELATION_BY_NAME[relation]
    rows = conn.execute(
        f"SELECT {r.target_col} FROM {relation} WHERE run_id = ? AND {r.owner_col} = ? "
        "ORDER BY pos",
        (run_id, owner_id),
    ).fetchall()
    return [row[0] for row in rows]


def _attrs(row: sqlite3.Row) -> dict[str, Any]:
    return {k: row[k] for k in ("color", "make", "model", "plate")}


# -------------------------------------------------------------------------------- ingestion
def select_frames(
    conn: sqlite3.Connection, w: Where | None = None, limit: int | None = None
) -> list[InRun[IngestedFrame]]:
    out = []
    for r in _select(conn, "frames", "timestamp, run_id, frame_id", w, limit):
        frame = Frame.model_validate(
            {
                "frame_id": r["frame_id"],
                "timestamp": r["timestamp"],
                "zone": r["zone"],
                "drone_id": r["drone_id"],
                "sequence": r["sequence"],
                "description": r["description"],
                "telemetry_id": r["telemetry_ref"],
            }
        )
        item = IngestedFrame(
            frame=frame, arrival_index=r["arrival_index"], out_of_order=bool(r["out_of_order"])
        )
        out.append(InRun(run_id=r["run_id"], item=item))
    return out


def select_telemetry(
    conn: sqlite3.Connection, w: Where | None = None, limit: int | None = None
) -> list[InRun[TelemetrySample]]:
    keys = ("telemetry_id", "timestamp", "drone_id", "latitude", "longitude")
    keys += ("altitude_m", "battery_pct", "zone")
    return [
        InRun(run_id=r["run_id"], item=TelemetrySample.model_validate({k: r[k] for k in keys}))
        for r in _select(conn, "telemetry", "timestamp, run_id, telemetry_id", w, limit)
    ]


def select_telemetry_links(
    conn: sqlite3.Connection, w: Where | None = None
) -> list[InRun[TelemetryLink]]:
    out = []
    for r in _select(conn, "frame_telemetry_links", "run_id, frame_id", w, None):
        link = TelemetryLink.model_validate(
            {
                "frame_id": r["frame_id"],
                "method": r["method"],
                "telemetry_id": r["telemetry_id"],
                "delta_s": r["delta_s"],
                "reason": r["reason"],
                "candidate_ids": jload(r["candidate_ids"]),
            }
        )
        out.append(InRun(run_id=r["run_id"], item=link))
    return out


def select_gaps(
    conn: sqlite3.Connection, w: Where | None = None, limit: int | None = None
) -> list[InRun[DetectedGap]]:
    out = []
    for r in _select(conn, "monitoring_gaps", "start_time, run_id, gap_id", w, limit):
        gap = MonitoringGap.model_validate(
            {
                "gap_id": r["gap_id"],
                "zone": r["zone"],
                "start_time": r["start_time"],
                "end_time": r["end_time"],
                "reason": r["reason"],
                "missing_sequences": jload(r["missing_sequences"]),
            }
        )
        detected = DetectedGap(
            gap=gap,
            after_frame_id=r["after_frame_id"],
            before_frame_id=r["before_frame_id"],
            after_sequence=r["after_sequence"],
            before_sequence=r["before_sequence"],
        )
        out.append(InRun(run_id=r["run_id"], item=detected))
    return out


# -------------------------------------------------------------------------------- reasoning
def select_entities(
    conn: sqlite3.Connection, w: Where | None = None, limit: int | None = None
) -> list[InRun[Entity]]:
    out = []
    for r in _select(conn, "entities", "first_seen, run_id, entity_id", w, limit):
        entity = Entity.model_validate(
            {
                "entity_id": r["entity_id"],
                "object_type": r["object_type"],
                "attributes": _attrs(r),
                "first_seen": r["first_seen"],
                "last_seen": r["last_seen"],
                "last_zone": r["last_zone"],
                "observation_ids": ids_of(conn, "entity_observations", r["run_id"], r["entity_id"]),
            }
        )
        out.append(InRun(run_id=r["run_id"], item=entity))
    return out


def select_observations(
    conn: sqlite3.Connection, w: Where | None = None, limit: int | None = None
) -> list[InRun[Observation]]:
    out = []
    for r in _select(conn, "observations", "timestamp, run_id, observation_id", w, limit):
        obs = Observation.model_validate(
            {
                "observation_id": r["observation_id"],
                "frame_id": r["frame_id"],
                "timestamp": r["timestamp"],
                "zone": r["zone"],
                "kind": r["kind"],
                "object_type": r["object_type"],
                "attributes": _attrs(r),
                "action": r["action"],
                "visibility": r["visibility"],
                "confidence": r["confidence"],
                "entity_id": r["entity_id"],
                "association_confidence": r["association_confidence"],
            }
        )
        out.append(InRun(run_id=r["run_id"], item=obs))
    return out


def select_events(
    conn: sqlite3.Connection, w: Where | None = None, limit: int | None = None
) -> list[InRun[Event]]:
    out = []
    for r in _select(conn, "events", "start_time, run_id, event_id", w, limit):
        run, eid = r["run_id"], r["event_id"]
        event = Event.model_validate(
            {
                "event_id": eid,
                "type": r["type"],
                "zone": r["zone"],
                "start_time": r["start_time"],
                "end_time": r["end_time"],
                "timing": r["timing"],
                "entity_ids": ids_of(conn, "event_entities", run, eid),
                "observation_ids": ids_of(conn, "event_observations", run, eid),
                "confidence": r["confidence"],
                "summary": r["summary"],
            }
        )
        out.append(InRun(run_id=run, item=event))
    return out


def select_event_evidence(
    conn: sqlite3.Connection, run_id: str, event_id: str
) -> EventEvidence | None:
    r = conn.execute(
        "SELECT * FROM event_evidence WHERE run_id = ? AND event_id = ?", (run_id, event_id)
    ).fetchone()
    if r is None:
        return None
    frame_ids = ids_of(conn, "event_frames", run_id, event_id)
    times = {
        row["frame_id"]: row["timestamp"]
        for row in conn.execute(
            "SELECT frame_id, timestamp FROM frames WHERE run_id = ?", (run_id,)
        )
    }
    return EventEvidence.model_validate(
        {
            "event_id": event_id,
            "rule": r["rule"],
            "frame_ids": frame_ids,
            "frame_timestamps": [times[f] for f in frame_ids],
            "observation_ids": ids_of(conn, "event_observations", run_id, event_id),
            "local_start": r["local_start"],
            "local_end": r["local_end"],
            "spans_local_midnight": bool(r["spans_local_midnight"]),
            "timing_note": r["timing_note"],
            "caveats": jload(r["caveats"]),
            "overlapping_gap_ids": ids_of(conn, "event_gaps", run_id, event_id),
        }
    )


def select_candidates(
    conn: sqlite3.Connection, w: Where | None = None, limit: int | None = None
) -> list[InRun[CandidateEvent]]:
    out = []
    for r in _select(conn, "candidate_events", "start_time, run_id, candidate_id", w, limit):
        run, cid = r["run_id"], r["candidate_id"]
        frame_ids = ids_of(conn, "candidate_frames", run, cid)
        times = {
            row["frame_id"]: row["timestamp"]
            for row in conn.execute(
                "SELECT frame_id, timestamp FROM frames WHERE run_id = ?", (run,)
            )
        }
        cand = CandidateEvent.model_validate(
            {
                "candidate_id": cid,
                "candidate_type": r["candidate_type"],
                "zone": r["zone"],
                "object_type": r["object_type"],
                "entity_hypothesis_ids": ids_of(conn, "candidate_entities", run, cid),
                "observation_ids": ids_of(conn, "candidate_observations", run, cid),
                "frame_ids": frame_ids,
                "frame_timestamps": [times[f] for f in frame_ids],
                "start_time": r["start_time"],
                "end_time": r["end_time"],
                "timing": r["timing"],
                "local_start": r["local_start"],
                "local_end": r["local_end"],
                "uncertainty_reasons": jload(r["uncertainty_reasons"]),
                "uncertainty_detail": r["uncertainty_detail"],
                "not_confirmed_because": r["not_confirmed_because"],
                "min_observation_confidence": r["min_observation_confidence"],
                "caveats": jload(r["caveats"]),
                "overlapping_gap_ids": ids_of(conn, "candidate_gaps", run, cid),
                "summary": r["summary"],
            }
        )
        out.append(InRun(run_id=run, item=cand))
    return out


def select_timelines(conn: sqlite3.Connection, w: Where | None = None) -> list[InRun[ZoneTimeline]]:
    out = []
    for r in _select(conn, "zone_timelines", "run_id, zone", w, None):
        run, zone = r["run_id"], r["zone"]
        samples = [
            ZoneSample.model_validate(
                {
                    "zone": zone,
                    "frame_id": s["frame_id"],
                    "timestamp": s["timestamp"],
                    "state": s["state"],
                    "observation_ids": jload(s["observation_ids"]),
                }
            )
            for s in conn.execute(
                "SELECT * FROM zone_samples WHERE run_id = ? AND zone = ? "
                "ORDER BY timestamp, frame_id",
                (run, zone),
            )
        ]
        intervals = [
            ZoneInterval.model_validate(
                {
                    "zone": zone,
                    **{
                        k: i[k]
                        for k in (
                            "start_time",
                            "end_time",
                            "start_frame_id",
                            "end_frame_id",
                            "kind",
                            "gap_id",
                        )
                    },
                    "drone_gap_ids": jload(i["drone_gap_ids"]),
                }
            )
            for i in conn.execute(
                "SELECT * FROM zone_intervals WHERE run_id = ? AND zone = ? ORDER BY pos",
                (run, zone),
            )
        ]
        tl = ZoneTimeline(
            zone=zone,
            never_observed=bool(r["never_observed"]),
            samples=samples,
            intervals=intervals,
        )
        out.append(InRun(run_id=run, item=tl))
    return out


def select_loitering_findings(
    conn: sqlite3.Connection, w: Where | None = None
) -> list[InRun[LoiteringFinding]]:
    out = []
    for r in _select(conn, "loitering_findings", "trigger_time, run_id, finding_id", w, None):
        item = LoiteringFinding.model_validate(
            {
                **{
                    k: r[k]
                    for k in (
                        "finding_id",
                        "entity_id",
                        "zone",
                        "object_type",
                        "dwell_event_id",
                        "trigger_observation_id",
                        "trigger_frame_id",
                        "trigger_time",
                        "run_start_time",
                        "duration_s",
                        "threshold_s",
                    )
                },
                "observation_ids": ids_of(
                    conn, "loitering_observations", r["run_id"], r["finding_id"]
                ),
            }
        )
        out.append(InRun(run_id=r["run_id"], item=item))
    return out


def select_restricted_findings(
    conn: sqlite3.Connection, w: Where | None = None
) -> list[InRun[RestrictedZoneFinding]]:
    out = []
    for r in _select(conn, "restricted_zone_findings", "time, run_id, finding_id", w, None):
        run, fid = r["run_id"], r["finding_id"]
        item = RestrictedZoneFinding.model_validate(
            {
                **{
                    k: r[k]
                    for k in (
                        "finding_id",
                        "zone",
                        "observation_id",
                        "frame_id",
                        "time",
                        "object_type",
                        "confidence",
                        "entity_id",
                        "entry_event_id",
                        "reason",
                        "presence_event_id",
                        "ambiguity_reason",
                        "entry_basis",
                    )
                },
                "qualifies": bool(r["qualifies"]),
                "identity_ambiguous": bool(r["identity_ambiguous"]),
                "entry_established": bool(r["entry_established"]),
                "compatible_entity_ids": ids_of(conn, "restricted_compatible_entities", run, fid),
                "entry_basis_observation_ids": ids_of(conn, "restricted_entry_basis", run, fid),
            }
        )
        out.append(InRun(run_id=run, item=item))
    return out


# ------------------------------------------------------------------------------------ alerts
def select_alerts(
    conn: sqlite3.Connection, w: Where | None = None, limit: int | None = None
) -> list[InRun[AlertRecord]]:
    out = []
    for r in _select(conn, "alerts", "alert_timestamp, run_id, alert_id", w, limit):
        run, aid = r["run_id"], r["alert_id"]
        history = [
            {"status": h["status"], "at": h["at"], "note": h["note"]}
            for h in conn.execute(
                "SELECT * FROM alert_history WHERE run_id = ? AND alert_id = ? ORDER BY pos",
                (run, aid),
            )
        ]
        alert = {
            "alert_id": aid,
            "rule_id": r["rule_id"],
            "severity": r["severity"],
            "timestamp": r["alert_timestamp"],
            "zone": r["zone"],
            "message": r["message"],
            "recommendation": r["recommendation"],
            "event_ids": ids_of(conn, "alert_events", run, aid),
            "gap_ids": ids_of(conn, "alert_gaps", run, aid),
            "entity_ids": ids_of(conn, "alert_entities", run, aid),
        }
        rec = AlertRecord.model_validate(
            {
                "alert": alert,
                "status": r["status"],
                **{
                    k: r[k]
                    for k in (
                        "incident_id",
                        "incident_key",
                        "finding_id",
                        "trigger_frame_id",
                        "trigger_observation_id",
                        "first_occurrence",
                        "last_occurrence",
                        "occurrence_count",
                        "reason",
                        "new_incident_because",
                        "severity_rationale",
                        "review_reason",
                        "condition_ended_event_id",
                        "condition_ended_at",
                    )
                },
                "repeat_finding_ids": jload(r["repeat_finding_ids"]),
                "observation_ids": ids_of(conn, "alert_observations", run, aid),
                "frame_ids": ids_of(conn, "alert_frames", run, aid),
                "identity_confirmed": bool(r["identity_confirmed"]),
                "requires_manual_review": bool(r["requires_manual_review"]),
                "compatible_entity_ids": ids_of(conn, "alert_compatible_entities", run, aid),
                "ambiguity_candidate_ids": ids_of(conn, "alert_ambiguity_candidates", run, aid),
                "evidence_caveats": jload(r["evidence_caveats"]),
                "history": history,
            }
        )
        out.append(InRun(run_id=run, item=rec))
    return out


def select_suppressed(
    conn: sqlite3.Connection, w: Where | None = None
) -> list[InRun[SuppressedAlert]]:
    keys = ("finding_id", "rule_id", "zone", "frame_id", "time", "reason", "detail")
    keys += ("duplicate_of_alert_id", "incident_id")
    return [
        InRun(run_id=r["run_id"], item=SuppressedAlert.model_validate({k: r[k] for k in keys}))
        for r in _select(conn, "suppressed_alerts", "run_id, pos", w, None)
    ]
