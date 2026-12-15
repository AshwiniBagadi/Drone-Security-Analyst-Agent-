"""Event inference from visits and zone timelines, with an evidence trail for every event.

- ZONE_ENTRY  : first sighting of a visit; FIRST_SEEN (entry no later than that instant).
- DWELL       : visit with >= 2 sightings; first..last sighting; SAMPLED_SPAN if every spacing is
                within ``loitering.max_sighting_spacing_s``, else ESTIMATED_SPAN.
- ZONE_EXIT   : only when a later explicit empty frame confirms absence with no gap or re-sighting
                before it; WITHIN_WINDOW (last sighting .. confirming frame). Disappearing into
                a gap or into non-empty frames infers nothing.
- ZONE_PRESENCE: a certain detection whose entity association is ambiguous. Presence is
                established by the observation; the entity is not, so the event carries no entity
                (never an entry/exit/dwell). Distinct from a CandidateEvent, which stays uncertain.
- ZONE_EMPTY_PERIOD: >= 2 consecutive explicit empty samples joined by EMPTY_SPAN intervals; so it
                never crosses a gap, a drone-wide gap, or a non-empty sample.
Only associated (certain) entities produce entity events; uncertain observations produce none.
Nothing is extrapolated beyond sightings. Event ids are assigned in chronological order.
"""

from dataclasses import dataclass, field
from datetime import datetime

from aeris.config import PropertyConfig
from aeris.ingestion.models import IngestionReport
from aeris.models.event import Event, EventTiming, EventType
from aeris.models.gap import GapReason
from aeris.models.observation import Observation
from aeris.reasoning.models import (
    AssociationDecision,
    AssociationOutcome,
    EventEvidence,
    ExitStatus,
    IntervalKind,
    SampleState,
    Visit,
    ZoneTimeline,
)
from aeris.timeutil import local_date, to_local

_TYPE_ORDER = {
    EventType.ZONE_ENTRY: 0,
    EventType.DWELL: 1,
    EventType.ZONE_EXIT: 2,
    EventType.ZONE_PRESENCE: 3,
    EventType.ZONE_EMPTY_PERIOD: 4,
}
_TIMING_NOTE = {
    EventTiming.FIRST_SEEN: "start = end = first sighting; the real entry was no later than this",
    EventTiming.WITHIN_WINDOW: (
        "the exit happened somewhere inside [last sighting, first later frame confirming absence]"
    ),
    EventTiming.SAMPLED_SPAN: "first..last sample; samples close enough to treat as continuous",
    EventTiming.ESTIMATED_SPAN: (
        "first..last sample only; samples too far apart to show continuous presence between them"
    ),
}


@dataclass
class _Draft:
    type: EventType
    zone: object
    start: datetime
    end: datetime
    timing: EventTiming
    entity_ids: list[str]
    observation_ids: list[str]
    summary: str
    rule: str
    visit_id: str | None = None
    caveats: list[str] = field(default_factory=list)


@dataclass(frozen=True)
class EventResult:
    events: list[Event]
    evidence: list[EventEvidence]
    dwell_event_by_visit: dict[str, str]
    entry_event_by_visit: dict[str, str]
    presence_event_by_obs: dict[str, str] = field(default_factory=dict)


def infer_events(
    visits: list[Visit],
    timelines: list[ZoneTimeline],
    observations: list[Observation],
    decisions: list[AssociationDecision],
    ingestion: IngestionReport,
    config: PropertyConfig,
) -> EventResult:
    by_id = {o.observation_id: o for o in observations}
    continuity_entities = {
        d.entity_id for d in decisions if d.outcome is AssociationOutcome.CONTINUITY_MATCH
    }
    drafts: list[_Draft] = []
    for v in visits:
        first, last = by_id[v.observation_ids[0]], by_id[v.observation_ids[-1]]
        eid = v.entity_id
        drafts.append(
            _Draft(
                EventType.ZONE_ENTRY, v.zone, first.timestamp, first.timestamp,
                EventTiming.FIRST_SEEN, [eid], [first.observation_id],
                f"{eid} first seen in {v.zone.value} at {first.frame_id}", "entry", v.visit_id,
            )
        )  # fmt: skip
        if len(v.observation_ids) >= 2 and v.dwell_timing is not None:
            drafts.append(
                _Draft(
                    EventType.DWELL, v.zone, v.first_seen, v.last_seen, v.dwell_timing, [eid],
                    list(v.observation_ids),
                    f"{eid} observed in {v.zone.value} across {len(v.observation_ids)} sightings",
                    "dwell", v.visit_id,
                )
            )  # fmt: skip
        if v.exit_status is ExitStatus.CONFIRMED and v.exit_observation_id:
            ex = by_id[v.exit_observation_id]
            drafts.append(
                _Draft(
                    EventType.ZONE_EXIT, v.zone, last.timestamp, ex.timestamp,
                    EventTiming.WITHIN_WINDOW, [eid], [last.observation_id, ex.observation_id],
                    f"{eid} left {v.zone.value} between {last.frame_id} and {ex.frame_id}",
                    "exit", v.visit_id,
                )
            )  # fmt: skip
        if eid in continuity_entities:
            for d in drafts:
                if d.visit_id == v.visit_id:
                    d.caveats.append(
                        "entity association rests on same-zone continuity only (no attribute "
                        "evidence); it is a hypothesis"
                    )
    for tl in timelines:
        drafts.extend(_empty_periods(tl, by_id))
    for d in decisions:
        if d.outcome is AssociationOutcome.AMBIGUOUS:
            o = by_id[d.observation_id]
            drafts.append(
                _Draft(
                    EventType.ZONE_PRESENCE, o.zone, o.timestamp, o.timestamp,
                    EventTiming.SAMPLED_SPAN, [], [o.observation_id],
                    f"{o.object_type.value} present in {o.zone.value} at {o.frame_id}; entity "
                    "association ambiguous",
                    "presence_ambiguous",
                    caveats=[
                        "identity unresolved: compatible entity hypotheses "
                        f"{d.compatible_entity_ids} were not merged and no entity is assigned; "
                        "entry vs continued presence is not established"
                    ],
                )
            )  # fmt: skip

    drafts.sort(
        key=lambda d: (
            d.start, d.end, _TYPE_ORDER[d.type], d.zone.value, tuple(d.entity_ids),
            d.observation_ids[0],
        )
    )  # fmt: skip
    tz = config.timezone
    drone_gaps = [g.gap for g in ingestion.gaps if g.gap.reason is GapReason.MISSING_SEQUENCE]
    events: list[Event] = []
    evidence: list[EventEvidence] = []
    dwell_by_visit: dict[str, str] = {}
    entry_by_visit: dict[str, str] = {}
    presence_by_obs: dict[str, str] = {}
    for n, d in enumerate(drafts, start=1):
        event_id = f"EV-{n:03d}"
        events.append(
            Event(
                event_id=event_id,
                type=d.type,
                zone=d.zone,
                start_time=d.start,
                end_time=d.end,
                timing=d.timing,
                entity_ids=d.entity_ids,
                observation_ids=d.observation_ids,
                summary=d.summary,
            )
        )
        if d.visit_id and d.type is EventType.DWELL:
            dwell_by_visit[d.visit_id] = event_id
        if d.type is EventType.ZONE_PRESENCE:
            presence_by_obs[d.observation_ids[0]] = event_id
        if d.visit_id and d.type is EventType.ZONE_ENTRY:
            entry_by_visit[d.visit_id] = event_id
        frames = _frames(d.observation_ids, by_id)
        overlapping = [g for g in drone_gaps if _overlaps(g.start_time, g.end_time, d.start, d.end)]
        caveats = list(d.caveats)
        if d.timing is EventTiming.ESTIMATED_SPAN:
            caveats.append(
                f"sightings are more than {config.monitoring.loitering.max_sighting_spacing_s}s "
                "apart: presence between them is an estimate, not shown"
            )
        for g in overlapping:
            caveats.append(
                f"drone-wide gap {g.gap_id} (missing sequence {g.missing_sequences}) overlaps this "
                "window; the lost frame's zone is unknown"
            )
        evidence.append(
            EventEvidence(
                event_id=event_id,
                rule=d.rule,
                frame_ids=[f for f, _ in frames],
                frame_timestamps=[t for _, t in frames],
                observation_ids=d.observation_ids,
                local_start=to_local(d.start, tz).isoformat(),
                local_end=to_local(d.end, tz).isoformat(),
                spans_local_midnight=local_date(d.start, tz) != local_date(d.end, tz),
                timing_note=_TIMING_NOTE[d.timing],
                caveats=caveats,
                overlapping_gap_ids=[g.gap_id for g in overlapping],
            )
        )
    return EventResult(events, evidence, dwell_by_visit, entry_by_visit, presence_by_obs)


def _overlaps(g_start: datetime, g_end: datetime, start: datetime, end: datetime) -> bool:
    if start == end:
        return g_start < start < g_end
    return g_start < end and g_end > start


def _frames(obs_ids: list[str], by_id: dict[str, Observation]) -> list[tuple[str, datetime]]:
    seen: dict[str, datetime] = {}
    for i in obs_ids:
        o = by_id[i]
        seen.setdefault(o.frame_id, o.timestamp)
    return sorted(seen.items(), key=lambda kv: (kv[1], kv[0]))


def _empty_periods(tl: ZoneTimeline, by_id: dict[str, Observation]) -> list[_Draft]:
    runs: list[list[int]] = []
    for i, s in enumerate(tl.samples):
        if s.state is not SampleState.OBSERVED_EMPTY:
            continue
        joined = (
            runs and runs[-1][-1] == i - 1 and tl.intervals[i - 1].kind is IntervalKind.EMPTY_SPAN
        )
        if joined:
            runs[-1].append(i)
        else:
            runs.append([i])
    drafts: list[_Draft] = []
    for run in runs:
        if len(run) < 2:
            continue  # one empty frame is a point, not a period
        samples = [tl.samples[i] for i in run]
        obs_ids = [o for s in samples for o in s.observation_ids]
        drafts.append(
            _Draft(
                EventType.ZONE_EMPTY_PERIOD, tl.zone, samples[0].timestamp, samples[-1].timestamp,
                EventTiming.SAMPLED_SPAN, [], obs_ids,
                f"{tl.zone.value} observed empty in {len(samples)} consecutive frames",
                "empty_period",
            )
        )  # fmt: skip
    return drafts
