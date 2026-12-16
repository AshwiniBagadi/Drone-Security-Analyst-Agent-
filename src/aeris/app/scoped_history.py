"""The only view of history the dashboard analyst's tools get: a scenario scope as of a time.

``ScopedHistory`` offers exactly the query methods the agent tools call and applies the limits
BEFORE any record reaches the model. It deliberately does not subclass ``HistoryQueries``: a
method it does not define cannot be reached (the tool fails instead of seeing everything).

Rules:
- only runs in the scope; a run id outside it behaves like one that does not exist;
- a record is visible only when everything it rests on is at or before the reference time;
- summaries that could carry later information are rebuilt from the visible records (entity
  summaries, alert repeat counts and endings, empty spans);
- alert status is the current one, but operator notes are not passed on.
"""

from collections.abc import Sequence
from datetime import datetime
from typing import Any

from aeris.alerts.models import AlertRecord
from aeris.models.common import ObjectAttributes, Zone
from aeris.models.entity import Entity
from aeris.reasoning.models import IntervalKind, ZoneStateAt, ZoneStateKind, ZoneTimeline
from aeris.storage import AerisDatabase, HistoryQueries
from aeris.storage.codec import InRun
from aeris.storage.queries import (
    _CONFIRMED_EMPTY,
    _EXPLAIN,
    AlertEvidence,
    LocationStatus,
    TextHit,
    VehicleHistory,
    VehicleTrack,
)

_ALL = 1_000_000  # "no limit" for the underlying ranked search, which is filtered afterwards
_ATTRIBUTES = tuple(ObjectAttributes.model_fields)


class ScopedHistory:
    def __init__(self, db: AerisDatabase, run_ids: Sequence[str], reference: datetime) -> None:
        if reference.tzinfo is None:
            raise ValueError("the reference time must be timezone-aware")
        self._db = db
        self._q = HistoryQueries(db.conn)
        self.run_ids = tuple(run_ids)
        self.reference = reference

    # ------------------------------------------------------------------ helpers
    def _runs(self, run_id: str | None) -> tuple[str, ...]:
        if run_id is None:
            return self.run_ids
        return (run_id,) if run_id in self.run_ids else ()

    def _until(self, end: datetime | None) -> datetime:
        return self.reference if end is None or end > self.reference else end

    def _observations(self, run: str) -> dict[str, Any]:
        """Every observation of the run that has happened, by id."""
        found = self._q.search_observations(run_id=run, end=self.reference)
        return {r.item.observation_id: r.item for r in found}

    def _supported(self, record: Any, seen: dict[str, Any]) -> bool:
        return record.end_time <= self.reference and all(i in seen for i in record.observation_ids)

    # ------------------------------------------------------------------ frames / observations
    def search_frames(self, text=None, *, run_id=None, end=None, **filters):
        rows = []
        for run in self._runs(run_id):
            found = self._q.search_frames(text, run_id=run, end=self._until(end), **filters)
            rows += [self._frame_as_of(r) for r in found]
        return sorted(rows, key=lambda r: (r.item.frame.timestamp, r.run_id, r.item.frame.frame_id))

    def _frame_as_of(self, row):
        """'Arrived out of order' is true only if the later frame it was behind has happened."""
        if not row.item.out_of_order:
            return row
        behind = any(
            f.item.frame.timestamp > row.item.frame.timestamp
            and f.item.arrival_index < row.item.arrival_index
            for f in self._q.search_frames(run_id=row.run_id, end=self.reference)
        )
        if behind:
            return row
        return InRun(run_id=row.run_id, item=row.item.model_copy(update={"out_of_order": False}))

    def search_observations(self, text=None, *, run_id=None, end=None, **filters):
        rows = []
        for run in self._runs(run_id):
            rows += self._q.search_observations(text, run_id=run, end=self._until(end), **filters)
        return sorted(rows, key=lambda r: (r.item.timestamp, r.run_id, r.item.observation_id))

    # ------------------------------------------------------------------ events
    def get_events(self, *, run_id=None, **filters):
        rows = []
        for run in self._runs(run_id):
            seen = self._observations(run)
            found = self._q.get_events(run_id=run, **filters)
            rows += [r for r in found if self._supported(r.item, seen)]
        return sorted(rows, key=lambda r: (r.item.start_time, r.run_id, r.item.event_id))

    def get_candidate_events(self, *, run_id=None, **filters):
        rows = []
        for run in self._runs(run_id):
            seen = self._observations(run)
            found = self._q.get_candidate_events(run_id=run, **filters)
            rows += [r for r in found if self._supported(r.item, seen)]
        return sorted(rows, key=lambda r: (r.item.start_time, r.run_id, r.item.candidate_id))

    # ------------------------------------------------------------------ alerts
    def get_alerts(self, *, run_id=None, end=None, **filters):
        rows = []
        for run in self._runs(run_id):
            found = self._q.get_alerts(run_id=run, end=self._until(end), **filters)
            if not found:
                continue
            visible = self._visible_ids(run)
            times = self._finding_times(run)
            for r in found:
                record = self._alert_as_of(r.item, visible, times)
                if record is not None:
                    rows.append(InRun(run_id=run, item=record))
        return sorted(rows, key=lambda r: (r.item.alert.timestamp, r.run_id, r.item.alert.alert_id))

    def _visible_ids(self, run: str) -> dict[str, set[str]]:
        seen = self._observations(run)
        return {
            "observation": set(seen),
            "frame": {r.item.frame.frame_id for r in self.search_frames(run_id=run)},
            "event": {r.item.event_id for r in self.get_events(run_id=run)},
            "candidate": {r.item.candidate_id for r in self.get_candidate_events(run_id=run)},
            "gap": {g.gap.gap_id for g in self._db.ingestion.gaps(run)
                    if g.gap.end_time <= self.reference},
        }  # fmt: skip

    def _finding_times(self, run: str) -> dict[str, datetime]:
        times = {f.finding_id: f.trigger_time for f in self._db.reasoning.loitering_findings(run)}
        times |= {f.finding_id: f.time for f in self._db.reasoning.restricted_zone_findings(run)}
        return times

    def _alert_as_of(
        self, rec: AlertRecord, visible: dict[str, set[str]], times: dict[str, datetime]
    ) -> AlertRecord | None:
        complete = (
            set(rec.alert.event_ids) <= visible["event"]
            and set(rec.observation_ids) <= visible["observation"]
            and set(rec.frame_ids) <= visible["frame"]
            and set(rec.alert.gap_ids) <= visible["gap"]
            and rec.finding_id in times
            and times[rec.finding_id] <= self.reference
        )
        if not complete:
            return None
        repeats = [f for f in rec.repeat_finding_ids if f in times and times[f] <= self.reference]
        ended = rec.condition_ended_at is not None and rec.condition_ended_at <= self.reference
        return rec.model_copy(
            update={
                "repeat_finding_ids": repeats,
                "occurrence_count": 1 + len(repeats),
                "last_occurrence": max([rec.first_occurrence, *(times[f] for f in repeats)]),
                "condition_ended_event_id": rec.condition_ended_event_id if ended else None,
                "condition_ended_at": rec.condition_ended_at if ended else None,
                "ambiguity_candidate_ids": [
                    c for c in rec.ambiguity_candidate_ids if c in visible["candidate"]
                ],
                # operator notes are free text and not part of the drone record
                "history": [
                    rec.history[0],
                    *(h.model_copy(update={"note": "(not shared)"}) for h in rec.history[1:]),
                ],
            }
        )  # fmt: skip

    def get_alert_evidence(self, run_id: str, alert_id: str) -> AlertEvidence | None:
        if run_id not in self.run_ids:
            return None
        alerts = [r for r in self.get_alerts(run_id=run_id) if r.item.alert.alert_id == alert_id]
        if not alerts:
            return None
        record = alerts[0].item
        full = self._q.get_alert_evidence(run_id, alert_id)
        visible = self._visible_ids(run_id)
        seen = self._observations(run_id)
        return full.model_copy(
            update={
                "alert": record,
                "events": [e for e in full.events if e.event_id in visible["event"]],
                "observations": [o for o in full.observations if o.observation_id in seen],
                "frames": [f for f in full.frames if f.frame.frame_id in visible["frame"]],
                "gaps": [g for g in full.gaps if g.gap.gap_id in visible["gap"]],
                "entities": self._entities(full.entities, seen),
                "compatible_entities": self._entities(full.compatible_entities, seen),
                "candidate_events": [
                    c for c in full.candidate_events if c.candidate_id in visible["candidate"]
                ],
            }
        )

    # ------------------------------------------------------------------ entities / vehicles
    @staticmethod
    def _entity_as_of(entity: Entity, seen: dict[str, Any]) -> Entity | None:
        mine = sorted(
            (seen[i] for i in entity.observation_ids if i in seen), key=lambda o: o.timestamp
        )
        if not mine:
            return None
        stated = {
            name: next((v for o in mine if (v := getattr(o.attributes, name)) is not None), None)
            for name in _ATTRIBUTES
        }
        return entity.model_copy(
            update={
                "attributes": ObjectAttributes(**stated),
                "first_seen": mine[0].timestamp,
                "last_seen": mine[-1].timestamp,
                "last_zone": mine[-1].zone,
                "observation_ids": [o.observation_id for o in mine],
            }
        )

    def _entities(self, entities: list[Entity], seen: dict[str, Any]) -> list[Entity]:
        return [x for e in entities if (x := self._entity_as_of(e, seen)) is not None]

    def get_vehicle_history(
        self,
        *,
        object_type=None,
        color=None,
        make=None,
        model=None,
        plate=None,
        entity_id=None,
        zone=None,
        start=None,
        end=None,
        run_id=None,
    ) -> VehicleHistory:
        """Attribute filters are applied here, against visible sightings only: the stored entity
        summary used by the underlying filter may rest on later frames."""
        wanted = {"color": color, "make": make, "model": model, "plate": plate}
        wanted = {k: v.lower() for k, v in wanted.items() if v is not None}
        until = self._until(end)
        tracks: list[VehicleTrack] = []
        loose = []
        for run in self._runs(run_id):
            history = self._q.get_vehicle_history(
                object_type=object_type, entity_id=entity_id, run_id=run, end=self.reference
            )
            seen = self._observations(run)

            def in_range(o) -> bool:
                return (
                    (zone is None or o.zone is zone)
                    and (start is None or o.timestamp >= start)
                    and o.timestamp <= until
                )

            def matches(o, entity) -> bool:
                return all(
                    value
                    in {
                        str(getattr(x, key)).lower()
                        for x in (o.attributes, *([entity.attributes] if entity else []))
                        if getattr(x, key) is not None
                    }
                    for key, value in wanted.items()
                )

            for track in history.tracks:
                entity = self._entity_as_of(track.entity, seen)
                kept = [o for o in track.observations if in_range(o) and matches(o, entity)]
                if kept:
                    tracks.append(
                        VehicleTrack(
                            run_id=run,
                            entity=entity,
                            observations=kept,
                            first_seen=kept[0].timestamp,
                            last_seen=kept[-1].timestamp,
                        )
                    )
            loose += [
                u
                for u in history.unassociated
                if in_range(u.observation) and matches(u.observation, None)
            ]
        tracks.sort(key=lambda t: (t.first_seen, t.run_id, t.entity.entity_id))
        return VehicleHistory(tracks=tracks, unassociated=loose)

    # ------------------------------------------------------------------ gaps / location
    def get_monitoring_gaps(self, *, run_id=None, end=None, **filters):
        """Gaps that have started. One that has not ended by the reference time is marked open
        by the tool layer, which hides its end."""
        rows = []
        for run in self._runs(run_id):
            found = self._q.get_monitoring_gaps(run_id=run, end=self._until(end), **filters)
            rows += [g for g in found if g.item.gap.start_time < self.reference]
        return sorted(rows, key=lambda g: (g.item.gap.start_time, g.run_id, g.item.gap.gap_id))

    def get_location_status(self, zone: Zone, at: datetime, *, run_id=None):
        out = []
        for run in self._runs(run_id):
            for timeline in self._db.reasoning.timelines(run):
                if timeline.zone is zone:
                    out.append(self._status(run, timeline, at))
        return out

    def _status(self, run: str, timeline: ZoneTimeline, at: datetime) -> LocationStatus:
        kind, frames, why = ZoneStateKind.UNKNOWN, [], None
        if at > self.reference:
            why = "This time is after the reference time: nothing is available for it."
        else:
            known = ZoneTimeline(
                zone=timeline.zone,
                never_observed=False,
                samples=[s for s in timeline.samples if s.timestamp <= self.reference],
                intervals=[i for i in timeline.intervals if i.end_time <= self.reference],
            )
            state = known.state_at(at)
            kind, frames = state.kind, state.frame_ids
            open_gap = next(
                (
                    i
                    for i in timeline.intervals
                    if i.kind is IntervalKind.MONITORING_GAP
                    and i.start_time < at < i.end_time
                    and i.start_time <= self.reference < i.end_time
                ),
                None,
            )
            if open_gap is not None:
                kind, frames = ZoneStateKind.MONITORING_GAP, [open_gap.start_frame_id]
        return LocationStatus(
            run_id=run,
            state=ZoneStateAt(zone=timeline.zone, at=at, kind=kind, frame_ids=frames),
            confirmed_empty=kind in _CONFIRMED_EMPTY,
            explanation=why or _EXPLAIN[kind],
        )

    # ------------------------------------------------------------------ full-text
    def search_text(self, text, *, kinds=None, run_id=None, limit=50) -> list[TextHit]:
        hits: list[TextHit] = []
        for run in self._runs(run_id):
            found = self._q.search_text(text, kinds=kinds, run_id=run, limit=_ALL)
            if not found:
                continue
            visible = self._visible_ids(run)
            ids = {
                "frame": visible["frame"],
                "observation": visible["observation"],
                "event": visible["event"],
                "candidate_event": visible["candidate"],
                "alert": {r.item.alert.alert_id for r in self.get_alerts(run_id=run)},
            }
            hits += [h for h in found if h.record_id in ids[h.kind]]
        hits.sort(key=lambda h: (h.rank, h.at, h.run_id, h.kind, h.record_id))
        return hits[:limit]
