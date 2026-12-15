"""Historical query layer over the stored records.

Plain Python methods (future agent tools will call them; no LLM here). Every filter is optional
and bound as a parameter. Times are timezone-aware datetimes of any offset (converted to UTC);
ranges are inclusive. Results are ``InRun[...]`` because domain ids restart in each run.

Rules these methods keep:
- a missing observation is never "empty": ``get_location_status`` answers only from stored
  explicit empty samples/spans and reports gaps and unknowns as such;
- vehicle history groups sightings only by the stored entity *hypothesis*; sightings without one
  (including ambiguous ones) are returned separately, never merged;
- candidate events are only returned by ``get_candidate_events``.
"""

import sqlite3
from datetime import date, datetime, time, timedelta
from typing import Literal
from zoneinfo import ZoneInfo

from aeris.alerts.models import AlertRecord, AlertStatus
from aeris.ingestion.models import DetectedGap, IngestedFrame
from aeris.models.alert import AlertSeverity
from aeris.models.common import AerisModel, ObjectType, UtcDatetime, Zone
from aeris.models.entity import Entity
from aeris.models.event import Event, EventType
from aeris.models.observation import Observation, ObservationKind
from aeris.reasoning.models import (
    CandidateEvent,
    EventEvidence,
    LoiteringFinding,
    RestrictedZoneFinding,
    ZoneStateAt,
    ZoneStateKind,
)
from aeris.storage import readers
from aeris.storage.codec import InRun, fts_match_expression, to_db_time
from aeris.storage.connection import StorageError
from aeris.storage.readers import Where

VEHICLE_TYPES = (
    ObjectType.CAR,
    ObjectType.SUV,
    ObjectType.TRUCK,
    ObjectType.VAN,
    ObjectType.VEHICLE,
)
TextKind = Literal["frame", "observation", "event", "candidate_event", "alert"]
_FTS_SOURCES: dict[str, tuple[str, str, str, str, str, str]] = {
    # kind: (fts table, content table, id column, zone expr, time column, snippet column index)
    "frame": ("fts_frames", "frames", "frame_id", "t.zone", "t.timestamp", "0"),
    "observation": (
        "fts_observations",
        "observations",
        "observation_id",
        "t.zone",
        "t.timestamp",
        "0",
    ),
    "event": ("fts_events", "events", "event_id", "t.zone", "t.start_time", "0"),
    "candidate_event": (
        "fts_candidate_events",
        "candidate_events",
        "candidate_id",
        "t.zone",
        "t.start_time",
        "0",
    ),
    "alert": ("fts_alerts", "alerts", "alert_id", "t.zone", "t.alert_timestamp", "0"),
}
_CONFIRMED_EMPTY = {ZoneStateKind.OBSERVED_EMPTY, ZoneStateKind.EMPTY_BETWEEN_SAMPLES}


def local_day_bounds(day: date, tz_name: str) -> tuple[datetime, datetime]:
    """Inclusive UTC bounds of one calendar day at the property (e.g. 'today' in Asia/Kolkata).
    The caller supplies the date: this layer never reads the clock."""
    tz = ZoneInfo(tz_name)
    start = datetime.combine(day, time.min, tzinfo=tz)
    end = datetime.combine(day + timedelta(days=1), time.min, tzinfo=tz) - timedelta(microseconds=1)
    return start, end


class TextHit(AerisModel):
    kind: str
    run_id: str
    record_id: str
    zone: Zone | None = None
    at: UtcDatetime
    snippet: str
    rank: float  # FTS5 bm25: lower (more negative) is a better match


class LocationStatus(AerisModel):
    run_id: str
    state: ZoneStateAt
    confirmed_empty: bool  # True only for explicit empty evidence, never for missing data
    explanation: str


class VehicleTrack(AerisModel):
    """Sightings the reasoning layer associated with one entity HYPOTHESIS (not proof)."""

    run_id: str
    entity: Entity
    observations: list[Observation]
    first_seen: UtcDatetime
    last_seen: UtcDatetime


class UnassociatedSighting(AerisModel):
    run_id: str
    observation: Observation
    association_outcome: str | None  # e.g. "ambiguous" or "not_associable"
    compatible_entity_ids: list[str]


class VehicleHistory(AerisModel):
    tracks: list[VehicleTrack]
    unassociated: list[UnassociatedSighting]
    note: str = (
        "Tracks group sightings by entity hypothesis; two sightings in different tracks are not "
        "claimed to be different vehicles, and unassociated sightings are not claimed to belong "
        "to any track."
    )


class AlertEvidence(AerisModel):
    run_id: str
    alert: AlertRecord
    events: list[Event]
    event_evidence: list[EventEvidence]
    observations: list[Observation]
    frames: list[IngestedFrame]
    gaps: list[DetectedGap]
    entities: list[Entity]  # confirmed identity (if any)
    compatible_entities: list[Entity]  # unmerged hypotheses of an ambiguous identity
    candidate_events: list[CandidateEvent]  # context only
    loitering_finding: LoiteringFinding | None = None
    restricted_zone_finding: RestrictedZoneFinding | None = None


class HistoryQueries:
    def __init__(self, conn: sqlite3.Connection) -> None:
        self.conn = conn

    # ------------------------------------------------------------------ filter helpers
    @staticmethod
    def _point(w: Where, column: str, start: datetime | None, end: datetime | None) -> None:
        if start is not None:
            w.add(f"{column} >= ?", to_db_time(start))
        if end is not None:
            w.add(f"{column} <= ?", to_db_time(end))

    @staticmethod
    def _overlap(w: Where, lo: str, hi: str, start: datetime | None, end: datetime | None) -> None:
        if start is not None:
            w.add(f"{hi} >= ?", to_db_time(start))
        if end is not None:
            w.add(f"{lo} <= ?", to_db_time(end))

    @staticmethod
    def _text(w: Where, fts: str, text: str | None) -> bool:
        """Add a full-text condition; returns False when the text has nothing searchable."""
        if text is None:
            return True
        expr = fts_match_expression(text)
        if expr is None:
            return False
        w.add(f"row_id IN (SELECT rowid FROM {fts} WHERE {fts} MATCH ?)", expr)
        return True

    # ------------------------------------------------------------------ frames / observations
    def search_frames(
        self,
        text: str | None = None,
        *,
        zone: Zone | None = None,
        start: datetime | None = None,
        end: datetime | None = None,
        frame_id: str | None = None,
        run_id: str | None = None,
        limit: int | None = None,
    ) -> list[InRun[IngestedFrame]]:
        """Frames by description text, zone, id and time. Empty/unsearchable text -> no results."""
        w = Where().eq("run_id", run_id).eq("zone", zone and zone.value).eq("frame_id", frame_id)
        self._point(w, "timestamp", start, end)
        if not self._text(w, "fts_frames", text):
            return []
        return readers.select_frames(self.conn, w, limit)

    def search_observations(
        self,
        text: str | None = None,
        *,
        zone: Zone | None = None,
        object_type: ObjectType | None = None,
        kind: ObservationKind | None = None,
        entity_id: str | None = None,
        frame_id: str | None = None,
        min_confidence: float | None = None,
        start: datetime | None = None,
        end: datetime | None = None,
        run_id: str | None = None,
        limit: int | None = None,
    ) -> list[InRun[Observation]]:
        w = Where().eq("run_id", run_id).eq("zone", zone and zone.value)
        w.eq("object_type", object_type and object_type.value).eq("kind", kind and kind.value)
        w.eq("entity_id", entity_id).eq("frame_id", frame_id)
        if min_confidence is not None:
            w.add("confidence >= ?", min_confidence)
        self._point(w, "timestamp", start, end)
        if not self._text(w, "fts_observations", text):
            return []
        return readers.select_observations(self.conn, w, limit)

    # ------------------------------------------------------------------ events
    def get_events(
        self,
        *,
        event_type: EventType | None = None,
        zone: Zone | None = None,
        entity_id: str | None = None,
        start: datetime | None = None,
        end: datetime | None = None,
        text: str | None = None,
        run_id: str | None = None,
        limit: int | None = None,
    ) -> list[InRun[Event]]:
        """CONFIRMED events overlapping the range. Candidate events are never returned here."""
        w = Where().eq("run_id", run_id).eq("zone", zone and zone.value)
        w.eq("type", event_type and event_type.value)
        if entity_id is not None:
            w.add(
                "EXISTS (SELECT 1 FROM event_entities x WHERE x.run_id = events.run_id "
                "AND x.event_id = events.event_id AND x.entity_id = ?)",
                entity_id,
            )
        self._overlap(w, "start_time", "end_time", start, end)
        if not self._text(w, "fts_events", text):
            return []
        return readers.select_events(self.conn, w, limit)

    def get_candidate_events(
        self,
        *,
        zone: Zone | None = None,
        entity_id: str | None = None,
        start: datetime | None = None,
        end: datetime | None = None,
        text: str | None = None,
        run_id: str | None = None,
        limit: int | None = None,
    ) -> list[InRun[CandidateEvent]]:
        """Possible interpretations of uncertain evidence (never confirmed events)."""
        w = Where().eq("run_id", run_id).eq("zone", zone and zone.value)
        if entity_id is not None:
            w.add(
                "EXISTS (SELECT 1 FROM candidate_entities x "
                "WHERE x.run_id = candidate_events.run_id "
                "AND x.candidate_id = candidate_events.candidate_id AND x.entity_id = ?)",
                entity_id,
            )
        self._overlap(w, "start_time", "end_time", start, end)
        if not self._text(w, "fts_candidate_events", text):
            return []
        return readers.select_candidates(self.conn, w, limit)

    # ------------------------------------------------------------------ alerts
    def get_alerts(
        self,
        *,
        status: AlertStatus | None = None,
        severity: AlertSeverity | None = None,
        rule_id: str | None = None,
        zone: Zone | None = None,
        requires_manual_review: bool | None = None,
        start: datetime | None = None,
        end: datetime | None = None,
        text: str | None = None,
        run_id: str | None = None,
        limit: int | None = None,
    ) -> list[InRun[AlertRecord]]:
        w = Where().eq("run_id", run_id).eq("status", status and status.value)
        w.eq("severity", severity and severity.value).eq("rule_id", rule_id)
        w.eq("zone", zone and zone.value)
        if requires_manual_review is not None:
            w.add("requires_manual_review = ?", int(requires_manual_review))
        self._point(w, "alert_timestamp", start, end)
        if not self._text(w, "fts_alerts", text):
            return []
        return readers.select_alerts(self.conn, w, limit)

    def get_alert_evidence(self, run_id: str, alert_id: str) -> AlertEvidence | None:
        """Everything an alert rests on, resolved through the stored references."""
        found = readers.select_alerts(
            self.conn, Where().eq("run_id", run_id).eq("alert_id", alert_id)
        )
        if not found:
            return None
        rec = found[0].item

        def pick(rows, key, ids):  # keep the alert's own ordering of ids
            by_id = {key(r.item): r.item for r in rows}
            return [by_id[i] for i in ids if i in by_id]

        events = readers.select_events(
            self.conn, Where().eq("run_id", run_id).one_of("event_id", rec.alert.event_ids)
        )
        obs = readers.select_observations(
            self.conn, Where().eq("run_id", run_id).one_of("observation_id", rec.observation_ids)
        )
        frames = readers.select_frames(
            self.conn, Where().eq("run_id", run_id).one_of("frame_id", rec.frame_ids)
        )
        gaps = readers.select_gaps(
            self.conn, Where().eq("run_id", run_id).one_of("gap_id", rec.alert.gap_ids)
        )
        wanted_entities = [*rec.alert.entity_ids, *rec.compatible_entity_ids]
        ents = readers.select_entities(
            self.conn, Where().eq("run_id", run_id).one_of("entity_id", wanted_entities)
        )
        cands = readers.select_candidates(
            self.conn,
            Where().eq("run_id", run_id).one_of("candidate_id", rec.ambiguity_candidate_ids),
        )
        kind = self.conn.execute(
            "SELECT finding_kind FROM alerts WHERE run_id = ? AND alert_id = ?", (run_id, alert_id)
        ).fetchone()[0]
        loit = rest = None
        fw = Where().eq("run_id", run_id).eq("finding_id", rec.finding_id)
        if kind == "loitering":
            loit = next((x.item for x in readers.select_loitering_findings(self.conn, fw)), None)
        else:
            rest = next((x.item for x in readers.select_restricted_findings(self.conn, fw)), None)
        return AlertEvidence(
            run_id=run_id,
            alert=rec,
            events=pick(events, lambda e: e.event_id, rec.alert.event_ids),
            event_evidence=[
                ev
                for eid in rec.alert.event_ids
                if (ev := readers.select_event_evidence(self.conn, run_id, eid)) is not None
            ],
            observations=pick(obs, lambda o: o.observation_id, rec.observation_ids),
            frames=pick(frames, lambda f: f.frame.frame_id, rec.frame_ids),
            gaps=pick(gaps, lambda g: g.gap.gap_id, rec.alert.gap_ids),
            entities=pick(ents, lambda e: e.entity_id, rec.alert.entity_ids),
            compatible_entities=pick(ents, lambda e: e.entity_id, rec.compatible_entity_ids),
            candidate_events=pick(cands, lambda c: c.candidate_id, rec.ambiguity_candidate_ids),
            loitering_finding=loit,
            restricted_zone_finding=rest,
        )

    # ------------------------------------------------------------------ gaps / location
    def get_monitoring_gaps(
        self,
        *,
        zone: Zone | None = None,
        include_drone_wide: bool = True,
        start: datetime | None = None,
        end: datetime | None = None,
        run_id: str | None = None,
    ) -> list[InRun[DetectedGap]]:
        """Gaps overlapping the range. With a zone, drone-wide gaps (zone unknown) are included
        unless ``include_drone_wide=False``: they may hide that zone, so they are not dropped."""
        w = Where().eq("run_id", run_id)
        if zone is not None:
            if include_drone_wide:
                w.add("(zone = ? OR zone IS NULL)", zone.value)
            else:
                w.add("zone = ?", zone.value)
        elif not include_drone_wide:
            w.add("zone IS NOT NULL")
        self._overlap(w, "start_time", "end_time", start, end)
        return readers.select_gaps(self.conn, w)

    def get_location_status(
        self, zone: Zone, at: datetime, *, run_id: str | None = None
    ) -> list[LocationStatus]:
        """What the stored evidence establishes about ``zone`` at ``at``, per run.

        ``confirmed_empty`` is True only for explicit empty evidence (an empty sample, or the span
        between two empty samples). No frames, a monitoring gap, an unresolved interval or the
        time outside the observed range is reported as such - never as empty.
        """
        w = Where().eq("run_id", run_id).eq("zone", zone.value)
        out = []
        for tl in readers.select_timelines(self.conn, w):
            state = tl.item.state_at(at)
            out.append(
                LocationStatus(
                    run_id=tl.run_id,
                    state=state,
                    confirmed_empty=state.kind in _CONFIRMED_EMPTY,
                    explanation=_EXPLAIN[state.kind],
                )
            )
        return out

    # ------------------------------------------------------------------ vehicles
    def get_vehicle_history(
        self,
        *,
        object_type: ObjectType | None = None,
        color: str | None = None,
        make: str | None = None,
        model: str | None = None,
        plate: str | None = None,
        entity_id: str | None = None,
        zone: Zone | None = None,
        start: datetime | None = None,
        end: datetime | None = None,
        run_id: str | None = None,
    ) -> VehicleHistory:
        """Vehicle sightings grouped by entity hypothesis; the rest listed separately.

        An attribute filter matches a sighting that states it itself, or whose entity hypothesis
        carries it. Nothing is merged beyond what the reasoning layer already associated.
        """
        w = Where().eq("run_id", run_id).eq("kind", "detection").eq("zone", zone and zone.value)
        types = [object_type] if object_type is not None else list(VEHICLE_TYPES)
        w.one_of("object_type", [t.value for t in types]).eq("entity_id", entity_id)
        for column, value in (("color", color), ("make", make), ("model", model), ("plate", plate)):
            if value is not None:
                w.add(
                    f"(lower(observations.{column}) = lower(?) OR EXISTS (SELECT 1 FROM entities e "
                    "WHERE e.run_id = observations.run_id AND e.entity_id = observations.entity_id "
                    f"AND lower(e.{column}) = lower(?)))",
                    value,
                    value,
                )
        self._point(w, "timestamp", start, end)
        sightings = readers.select_observations(self.conn, w)
        entities = {
            (e.run_id, e.item.entity_id): e.item
            for e in readers.select_entities(self.conn, Where().eq("run_id", run_id))
        }
        grouped: dict[tuple[str, str], list[Observation]] = {}
        loose: list[UnassociatedSighting] = []
        for s in sightings:
            o = s.item
            if o.entity_id is not None:
                grouped.setdefault((s.run_id, o.entity_id), []).append(o)
                continue
            d = self.conn.execute(
                "SELECT outcome, compatible_entity_ids FROM association_decisions "
                "WHERE run_id = ? AND observation_id = ?",
                (s.run_id, o.observation_id),
            ).fetchone()
            loose.append(
                UnassociatedSighting(
                    run_id=s.run_id,
                    observation=o,
                    association_outcome=None if d is None else d["outcome"],
                    compatible_entity_ids=[]
                    if d is None
                    else _json_list(d["compatible_entity_ids"]),
                )
            )
        tracks = [
            VehicleTrack(
                run_id=run,
                entity=entities[(run, eid)],
                observations=obs,
                first_seen=obs[0].timestamp,
                last_seen=obs[-1].timestamp,
            )
            for (run, eid), obs in grouped.items()
        ]
        tracks.sort(key=lambda t: (t.first_seen, t.run_id, t.entity.entity_id))
        return VehicleHistory(tracks=tracks, unassociated=loose)

    # ------------------------------------------------------------------ full-text
    def search_text(
        self,
        text: str,
        *,
        kinds: tuple[TextKind, ...] | None = None,
        run_id: str | None = None,
        limit: int = 50,
    ) -> list[TextHit]:
        """Ranked keyword search across frames, observations, events, candidates and alerts.
        Every word is matched literally (all words must occur); operators are not interpreted."""
        expr = fts_match_expression(text)
        if expr is None:
            return []
        hits: list[TextHit] = []
        for kind in kinds or tuple(_FTS_SOURCES):
            fts, table, id_col, zone_expr, time_col, _ = _FTS_SOURCES[kind]
            sql = (
                f"SELECT t.run_id AS run_id, t.{id_col} AS record_id, {zone_expr} AS zone, "
                f"{time_col} AS at, snippet({fts}, -1, '[', ']', '...', 12) AS snippet, "
                f"{fts}.rank AS rank FROM {fts} JOIN {table} t ON t.row_id = {fts}.rowid "
                f"WHERE {fts} MATCH ?"
            )
            params: list[object] = [expr]
            if run_id is not None:
                sql += " AND t.run_id = ?"
                params.append(run_id)
            try:
                rows = self.conn.execute(sql, params).fetchall()
            except sqlite3.OperationalError as exc:  # cannot happen with a quoted expression
                raise StorageError(f"full-text query failed: {exc}") from exc
            hits += [TextHit(kind=kind, **dict(r)) for r in rows]
        hits.sort(key=lambda h: (h.rank, h.at, h.run_id, h.kind, h.record_id))
        return hits[:limit]

    def verify_text_index(self) -> None:
        """Raise ``StorageError`` if any full-text index disagrees with its source table."""
        for fts in (s[0] for s in _FTS_SOURCES.values()):
            try:
                self.conn.execute(f"INSERT INTO {fts} ({fts}) VALUES ('integrity-check')")
            except sqlite3.DatabaseError as exc:
                raise StorageError(f"{fts} is out of sync with its table: {exc}") from exc


def _json_list(text: str) -> list[str]:
    import json

    return list(json.loads(text))


_EXPLAIN: dict[ZoneStateKind, str] = {
    ZoneStateKind.NEVER_OBSERVED: "No frame of this zone was ever received: nothing is known.",
    ZoneStateKind.OBJECTS_OBSERVED: "Objects were observed in the zone at this instant.",
    ZoneStateKind.OBSERVED_EMPTY: "A frame at this instant explicitly showed the zone empty.",
    ZoneStateKind.EMPTY_BETWEEN_SAMPLES: (
        "Between two explicit empty frames with no gap: observed empty."
    ),
    ZoneStateKind.UNCERTAIN: "Only uncertain detections: neither empty nor confirmed present.",
    ZoneStateKind.INCONCLUSIVE: "A frame arrived but showed nothing conclusive.",
    ZoneStateKind.MONITORING_GAP: "Inside a monitoring gap: the zone state is unknown.",
    ZoneStateKind.UNKNOWN: "No evidence at this time (between samples, or outside the data).",
}
