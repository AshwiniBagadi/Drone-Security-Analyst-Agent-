"""Read-only view models of the Monitoring page: zone cards and zone timelines.

Built from stored records only. No sample, position or activity is interpolated; an entry is
either a received frame, a recorded gap, or an explicit statement that nothing is known.
Playback: nothing later than the reference time is returned (a gap that had started is shown,
without its end if that lies in the future).
"""

from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import datetime
from enum import StrEnum

from aeris.app.zone_state import zone_state
from aeris.config import PropertyConfig
from aeris.ingestion.models import LinkMethod, TelemetryLink
from aeris.models.common import Zone
from aeris.models.event import Event
from aeris.models.observation import Observation, ObservationKind
from aeris.models.telemetry import TelemetrySample
from aeris.reasoning.models import CandidateEvent, SampleState, ZoneStateKind
from aeris.storage import AerisDatabase, HistoryQueries


class EntryKind(StrEnum):
    OBJECT = "object"
    EMPTY = "empty"
    UNCERTAIN = "uncertain"
    INCONCLUSIVE = "inconclusive"
    GAP = "gap"
    UNKNOWN = "unknown"


_SAMPLE_KIND = {
    SampleState.OBJECTS_OBSERVED: EntryKind.OBJECT,
    SampleState.OBSERVED_EMPTY: EntryKind.EMPTY,
    SampleState.UNCERTAIN: EntryKind.UNCERTAIN,
    SampleState.INCONCLUSIVE: EntryKind.INCONCLUSIVE,
}


@dataclass(frozen=True)
class Telemetry:
    link: TelemetryLink | None  # None: no link record stored
    sample: TelemetrySample | None  # None: nothing was linked

    @property
    def available(self) -> bool:
        return self.sample is not None

    @property
    def reason(self) -> str | None:
        if self.available:
            return None
        if self.link is None or self.link.method is not LinkMethod.NONE:
            return "no telemetry record stored"
        return self.link.reason.value.replace("_", " ")


@dataclass(frozen=True)
class TimelineEntry:
    kind: EntryKind
    at: datetime | None  # None only for "no data at all"
    run_id: str | None = None
    until: datetime | None = None  # end of a gap, only if known at the reference time
    frame_id: str | None = None
    text: str = ""  # frame description, or why nothing is known
    drone_wide: bool = False
    observations: list[Observation] = field(default_factory=list)
    telemetry: Telemetry | None = None
    events: list[Event] = field(default_factory=list)  # confirmed only
    candidates: list[CandidateEvent] = field(default_factory=list)  # never mixed with events
    findings: list[str] = field(default_factory=list)
    alerts: list[str] = field(default_factory=list)


@dataclass(frozen=True)
class ZoneCard:
    zone: Zone
    state: ZoneStateKind | None
    latest_sample_at: datetime | None
    latest_sample_state: SampleState | None
    run_id: str | None
    frames: int
    observations: int  # observation records, including explicit "empty" ones
    last_object: Observation | None
    last_object_uncertain: bool
    zone_gaps: int
    drone_wide_gaps: int  # zone unknown; may or may not concern this zone


def build_zone_cards(
    db: AerisDatabase,
    config: PropertyConfig,
    run_ids: Sequence[str],
    reference: datetime | None = None,
) -> list[ZoneCard]:
    q = HistoryQueries(db.conn)
    timelines = [(run, tl) for run in run_ids for tl in db.reasoning.timelines(run)]
    gaps = _started_gaps(q, run_ids, reference)
    threshold = config.monitoring.uncertain_confidence_below
    cards = []
    for zone in Zone:
        frames = [
            r for run in run_ids for r in q.search_frames(run_id=run, zone=zone, end=reference)
        ]
        seen = [
            r.item
            for run in run_ids
            for r in q.search_observations(run_id=run, zone=zone, end=reference)
        ]
        detections = [o for o in seen if o.kind is ObservationKind.DETECTION]

        def certain(o: Observation) -> bool:
            return o.confidence is None or o.confidence >= threshold

        # latest detection; at the same instant a certain one is preferred over an uncertain one
        last = max(
            detections,
            key=lambda o: (o.timestamp, certain(o), o.observation_id),
            default=None,
        )
        state = zone_state(zone, timelines, reference)
        cards.append(
            ZoneCard(
                zone=zone,
                state=state.kind,
                latest_sample_at=state.last_sample and state.last_sample.timestamp,
                latest_sample_state=state.last_sample and state.last_sample.state,
                run_id=state.run_id,
                frames=len(frames),
                observations=len(seen),
                last_object=last,
                last_object_uncertain=last is not None and not certain(last),
                zone_gaps=sum(g.item.gap.zone is zone for g in gaps),
                drone_wide_gaps=sum(g.item.gap.zone is None for g in gaps),
            )
        )
    return cards


def build_zone_timeline(
    db: AerisDatabase,
    run_ids: Sequence[str],
    zone: Zone,
    reference: datetime | None = None,
) -> list[TimelineEntry]:
    """Chronological entries for one zone. Nothing is claimed between entries."""
    q = HistoryQueries(db.conn)
    entries: list[TimelineEntry] = []
    for run in run_ids:
        entries += _sample_entries(db, q, run, zone, reference)

    for g in _started_gaps(q, run_ids, reference):
        gap = g.item.gap
        if gap.zone not in (zone, None):
            continue
        ended = reference is None or gap.end_time <= reference
        text = (
            "Frames are missing and the zone they covered is unknown. This may or may not "
            "affect this zone."
            if gap.zone is None
            else "No frame arrived from this zone for longer than expected. Nothing is known "
            "about it in this period."
        )
        entries.append(
            TimelineEntry(
                kind=EntryKind.UNKNOWN if gap.zone is None else EntryKind.GAP,
                at=gap.start_time,
                until=gap.end_time if ended else None,
                run_id=g.run_id,
                text=text,
                drone_wide=gap.zone is None,
            )
        )
    # a gap starts at the frame before it: list it after that frame
    entries.sort(key=lambda e: (e.at, e.run_id, e.frame_id is None, e.frame_id or ""))

    samples = [e for e in entries if e.frame_id is not None]
    if not samples:
        entries.append(
            TimelineEntry(
                kind=EntryKind.UNKNOWN,
                at=reference,
                text="No data for this zone in the selected scenario up to the reference time.",
            )
        )
    elif reference is not None and samples[-1].at < reference:
        in_gap = any(e.kind is EntryKind.GAP and e.until is None for e in entries)
        if not in_gap:
            entries.append(
                TimelineEntry(
                    kind=EntryKind.UNKNOWN,
                    at=samples[-1].at,
                    until=reference,
                    text="No frame from this zone after the sample above. Its state since then "
                    "is unknown.",
                )
            )
    return entries


def _started_gaps(q: HistoryQueries, run_ids: Sequence[str], reference: datetime | None):
    return [
        g
        for run in run_ids
        for g in q.get_monitoring_gaps(run_id=run)
        if reference is None or g.item.gap.start_time < reference
    ]


def _sample_entries(
    db: AerisDatabase, q: HistoryQueries, run: str, zone: Zone, reference: datetime | None
) -> list[TimelineEntry]:
    def seen_by_then(moment: datetime) -> bool:
        return reference is None or moment <= reference

    frames = q.search_frames(run_id=run, zone=zone, end=reference)
    if not frames:
        return []
    states = {
        s.frame_id: s.state
        for tl in db.reasoning.timelines(run)
        if tl.zone is zone
        for s in tl.samples
    }
    observations: dict[str, list[Observation]] = {}
    for r in q.search_observations(run_id=run, zone=zone, end=reference):
        observations.setdefault(r.item.frame_id, []).append(r.item)
    links = {link.frame_id: link for link in db.ingestion.telemetry_links(run)}
    telemetry = {t.telemetry_id: t for t in db.ingestion.telemetry(run)}

    # References are shown only once everything they rest on has happened.
    events = [e.item for e in q.get_events(run_id=run, zone=zone) if seen_by_then(e.item.end_time)]
    candidates = [
        c.item
        for c in q.get_candidate_events(run_id=run, zone=zone)
        if seen_by_then(c.item.end_time)
    ]
    loitering = [f for f in db.reasoning.loitering_findings(run) if seen_by_then(f.trigger_time)]
    restricted = [f for f in db.reasoning.restricted_zone_findings(run) if seen_by_then(f.time)]
    alerts = [a.item for a in q.get_alerts(run_id=run, zone=zone, end=reference)]

    entries = []
    for r in frames:
        frame = r.item.frame
        mine = observations.get(frame.frame_id, [])
        ids = {o.observation_id for o in mine}
        link = links.get(frame.frame_id)
        state = states.get(frame.frame_id)
        entries.append(
            TimelineEntry(
                kind=EntryKind.UNKNOWN if state is None else _SAMPLE_KIND[state],
                at=frame.timestamp,
                run_id=run,
                frame_id=frame.frame_id,
                text=frame.description,
                observations=mine,
                telemetry=Telemetry(
                    link, telemetry.get(link.telemetry_id) if link and link.telemetry_id else None
                ),
                events=[e for e in events if ids & set(e.observation_ids)],
                candidates=[c for c in candidates if frame.frame_id in c.frame_ids],
                findings=[
                    f"{f.finding_id} (loitering)"
                    for f in loitering
                    if f.trigger_frame_id == frame.frame_id
                ]
                + [
                    f"{f.finding_id} (restricted zone, "
                    f"{'entry' if f.entry_established else 'presence only'})"
                    for f in restricted
                    if f.frame_id == frame.frame_id
                ],
                alerts=[a.alert.alert_id for a in alerts if a.trigger_frame_id == frame.frame_id],
            )
        )
    return entries
