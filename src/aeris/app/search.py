"""Historical search: filter handling and view models over ``HistoryQueries``. Read-only.

Rules kept here:
- playback: no record is returned unless all the evidence behind it is at or before the
  reference time;
- confirmed events and candidate events are separate views and are never mixed;
- vehicle sightings are grouped only by the stored entity hypothesis, and only the sightings
  themselves are shown (the stored entity summary may contain later evidence);
- an empty result is not evidence that nothing happened: the frames received and the monitoring
  gaps of the searched range are reported next to it.
"""

from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import date, datetime, time
from enum import StrEnum
from zoneinfo import ZoneInfo

from aeris.ingestion.models import DetectedGap, IngestedFrame
from aeris.models.common import ObjectType, Zone
from aeris.models.event import EventType
from aeris.models.observation import Observation
from aeris.storage import AerisDatabase, HistoryQueries
from aeris.storage.codec import InRun, fts_match_expression
from aeris.storage.queries import VEHICLE_TYPES, local_day_bounds

MAX_TEXT = 200
RESULT_LIMIT = 50
__all__ = ["MAX_TEXT", "RESULT_LIMIT", "VEHICLE_TYPES", "SearchError", "View", "search"]


class View(StrEnum):
    FRAMES = "frames"
    OBSERVATIONS = "observations"
    EVENTS = "events"
    CANDIDATES = "candidates"
    VEHICLES = "vehicles"


# Filters each view can apply correctly through its query method.
TEXT_VIEWS = (View.FRAMES, View.OBSERVATIONS, View.EVENTS, View.CANDIDATES)


class SearchError(ValueError):
    """The filters cannot be searched; the message is safe to show."""


@dataclass(frozen=True)
class SearchFilter:
    text: str | None = None
    zone: Zone | None = None
    object_type: ObjectType | None = None  # observations and vehicle history only
    event_type: EventType | None = None  # confirmed events only
    start: datetime | None = None
    end: datetime | None = None


@dataclass(frozen=True)
class SearchRow:
    run_id: str
    record_id: str
    at: datetime  # sort key: the latest evidence time of the record
    record: object  # IngestedFrame, Observation, Event, CandidateEvent, VehicleTrack, ...
    frame_ids: tuple[str, ...]  # supporting frames

    @property
    def key(self) -> str:
        return f"{self.run_id}|{self.record_id}"


@dataclass(frozen=True)
class SearchResult:
    rows: list[SearchRow] = field(default_factory=list)
    total: int = 0
    frames_in_range: int = 0  # frames received for the zone and time filters, ignoring the rest
    gaps: list[InRun[DetectedGap]] = field(default_factory=list)
    notice: str | None = None  # why nothing could be searched

    @property
    def truncated(self) -> bool:
        return self.total > len(self.rows)


@dataclass(frozen=True)
class EvidenceFrame:
    frame: IngestedFrame
    observations: list[Observation]
    findings: list[str]  # restricted-zone / loitering findings triggered on this frame


def local_range(
    tz_name: str,
    from_date: date | None,
    from_time: time | None,
    to_date: date | None,
    to_time: time | None,
) -> tuple[datetime | None, datetime | None]:
    """Property-local form values -> inclusive bounds. A date without a time covers the whole
    day at that end; an end time includes its whole minute."""
    if (from_time and not from_date) or (to_time and not to_date):
        raise SearchError("A time needs a date: choose the date as well, or clear the time.")
    tz = ZoneInfo(tz_name)
    start = end = None
    if from_date:
        start = local_day_bounds(from_date, tz_name)[0]
        if from_time:
            start = datetime.combine(from_date, from_time, tzinfo=tz)
    if to_date:
        end = local_day_bounds(to_date, tz_name)[1]
        if to_time:
            end = datetime.combine(to_date, to_time.replace(second=59, microsecond=999999), tz)
    if start and end and start > end:
        raise SearchError("The range ends before it starts.")
    return start, end


def _clean_text(text: str | None) -> str | None:
    text = (text or "").strip()
    if not text:
        return None
    if len(text) > MAX_TEXT:
        raise SearchError(f"Search text is too long (at most {MAX_TEXT} characters).")
    if fts_match_expression(text) is None:
        raise SearchError("Search text has no letters or digits to search for.")
    return text


def search(
    db: AerisDatabase,
    view: View,
    run_ids: Sequence[str],
    filters: SearchFilter | None = None,
    reference: datetime | None = None,
    limit: int = RESULT_LIMIT,
) -> SearchResult:
    """Newest first. ``total`` counts every match; ``rows`` holds at most ``limit`` of them."""
    filters = filters or SearchFilter()
    try:
        text = _clean_text(filters.text) if view in TEXT_VIEWS else None
    except SearchError as exc:
        return SearchResult(notice=str(exc))
    end = filters.end
    if reference is not None and (end is None or end > reference):
        end = reference
    if filters.start and end and filters.start > end:
        return SearchResult(
            notice="The range starts after the reference time. Later records are not shown."
        )

    q = HistoryQueries(db.conn)
    rows: list[SearchRow] = []
    gaps: list[InRun[DetectedGap]] = []
    frames_in_range = 0
    for run in run_ids:
        span = {"zone": filters.zone, "start": filters.start, "end": end, "run_id": run}
        rows += _rows(q, view, run, filters, text, span, reference)
        frames_in_range += len(q.search_frames(**span))
        gaps += [
            g
            for g in q.get_monitoring_gaps(**span)
            if reference is None or g.item.gap.start_time < reference
        ]
    rows.sort(key=lambda r: (r.at, r.run_id, r.record_id), reverse=True)
    return SearchResult(rows[:limit], len(rows), frames_in_range, gaps)


def _rows(
    q: HistoryQueries,
    view: View,
    run: str,
    filters: SearchFilter,
    text: str | None,
    span: dict,
    reference: datetime | None,
) -> list[SearchRow]:
    if view is View.FRAMES:
        return [
            SearchRow(
                run, f.item.frame.frame_id, f.item.frame.timestamp, f.item, (f.item.frame.frame_id,)
            )
            for f in q.search_frames(text, **span)
        ]
    if view is View.OBSERVATIONS:
        return [
            SearchRow(run, o.item.observation_id, o.item.timestamp, o.item, (o.item.frame_id,))
            for o in q.search_observations(text, object_type=filters.object_type, **span)
        ]
    if view is View.VEHICLES:
        kind = filters.object_type
        if kind is not None and kind not in VEHICLE_TYPES:
            return []
        history = q.get_vehicle_history(object_type=kind, **span)
        tracks = [
            SearchRow(
                run,
                t.entity.entity_id,
                t.last_seen,
                t,
                tuple(dict.fromkeys(o.frame_id for o in t.observations)),
            )
            for t in history.tracks
        ]
        return tracks + [
            SearchRow(
                run,
                u.observation.observation_id,
                u.observation.timestamp,
                u,
                (u.observation.frame_id,),
            )
            for u in history.unassociated
        ]

    observed = {o.item.observation_id: o.item for o in q.search_observations(run_id=run)}
    if view is View.EVENTS:
        found = q.get_events(event_type=filters.event_type, text=text, **span)
        records = [(e.item.event_id, e.item) for e in found]
    else:
        records = [(c.item.candidate_id, c.item) for c in q.get_candidate_events(text=text, **span)]
    rows = []
    for record_id, record in records:
        support = [observed[i] for i in record.observation_ids]
        latest = max([record.end_time, *(o.timestamp for o in support)])
        if reference is not None and latest > reference:
            continue  # part of its evidence has not happened yet
        frame_ids = tuple(dict.fromkeys(o.frame_id for o in support))
        rows.append(SearchRow(run, record_id, latest, record, frame_ids))
    return rows


def evidence(db: AerisDatabase, row: SearchRow, reference: datetime | None) -> list[EvidenceFrame]:
    """The supporting frames of one result, oldest first, none later than the reference time."""
    q = HistoryQueries(db.conn)
    run = row.run_id
    findings: dict[str, list[str]] = {}
    for f in db.reasoning.restricted_zone_findings(run):
        label = "entry established" if f.entry_established else "presence only, entry not shown"
        findings.setdefault(f.frame_id, []).append(f"{f.finding_id} restricted zone: {label}")
    for f in db.reasoning.loitering_findings(run):
        findings.setdefault(f.trigger_frame_id, []).append(f"{f.finding_id} loitering")
    out = []
    for frame_id in row.frame_ids:
        for found in q.search_frames(run_id=run, frame_id=frame_id, end=reference):
            out.append(
                EvidenceFrame(
                    frame=found.item,
                    observations=[
                        o.item for o in q.search_observations(run_id=run, frame_id=frame_id)
                    ],
                    findings=findings.get(frame_id, []),
                )
            )
    return sorted(out, key=lambda e: (e.frame.frame.timestamp, e.frame.frame.frame_id))
