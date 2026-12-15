"""Candidate events: possible interpretations of uncertain evidence, kept apart from ``Event``.

A candidate is produced for
- an UNCERTAIN detection (known object type, confidence below ``uncertain_confidence_below``):
  a possible entry; a possible dwell if several consecutive uncertain sightings of the same type
  follow each other closely; a possible exit if the next sample of the zone is an explicit empty
  frame with no monitoring gap in between;
- a certain detection whose entity association is AMBIGUOUS: a possible presence.
No candidate is produced for unknown-type detections, inconclusive frames or missing frames: that
is not enough evidence to say anything. Uncertain sightings are grouped into a run only by zone,
object type and time proximity - a grouping, never an identity claim. Candidates never enter
``ReasoningReport.events`` and nothing in the alert stage reads them.
"""

from dataclasses import dataclass
from datetime import datetime

from aeris.config import PropertyConfig
from aeris.ingestion.models import IngestionReport
from aeris.models.common import ObjectType
from aeris.models.event import EventTiming
from aeris.models.gap import GapReason
from aeris.models.observation import Observation, ObservationKind
from aeris.reasoning.events import _overlaps
from aeris.reasoning.models import (
    AssociationDecision,
    AssociationOutcome,
    CandidateEvent,
    CandidateType,
    IntervalKind,
    SampleState,
    UncertaintyReason,
    ZoneTimeline,
)
from aeris.timeutil import to_local

_ORDER = {
    CandidateType.POSSIBLE_ZONE_ENTRY: 0,
    CandidateType.POSSIBLE_PRESENCE: 1,
    CandidateType.POSSIBLE_DWELL: 2,
    CandidateType.POSSIBLE_ZONE_EXIT: 3,
}


@dataclass
class _Draft:
    type: CandidateType
    zone: object
    object_type: ObjectType | None
    start: datetime
    end: datetime
    timing: EventTiming
    obs: list[Observation]
    reasons: list[UncertaintyReason]
    detail: str
    why: str
    entities: list[str]
    caveats: list[str]
    summary: str


def infer_candidates(
    observations: list[Observation],
    decisions: list[AssociationDecision],
    timelines: list[ZoneTimeline],
    ingestion: IngestionReport,
    config: PropertyConfig,
) -> list[CandidateEvent]:
    below = config.monitoring.uncertain_confidence_below
    by_id = {o.observation_id: o for o in observations}
    drafts: list[_Draft] = []
    for tl in timelines:
        drafts.extend(_uncertain_runs(tl, by_id, below, config))
    for d in decisions:
        if d.outcome is AssociationOutcome.AMBIGUOUS:
            o = by_id[d.observation_id]
            drafts.append(
                _Draft(
                    CandidateType.POSSIBLE_PRESENCE, o.zone, o.object_type, o.timestamp,
                    o.timestamp, EventTiming.FIRST_SEEN, [o],
                    [UncertaintyReason.AMBIGUOUS_ASSOCIATION],
                    f"{len(d.compatible_entity_ids)} entity hypotheses fit equally "
                    f"({', '.join(d.compatible_entity_ids)}): {d.reason}",
                    "the object's presence is a confirmed zone_presence event, but which entity it "
                    "is cannot be decided; an entry/exit/dwell event would need a single entity",
                    list(d.compatible_entity_ids), [],
                    f"possible presence of a {o.object_type.value} in {o.zone.value} at "
                    f"{o.frame_id}; entity ambiguous",
                )
            )  # fmt: skip
    drafts.sort(
        key=lambda d: (d.start, d.end, _ORDER[d.type], d.zone.value, d.obs[0].observation_id)
    )
    drone_gaps = [g.gap for g in ingestion.gaps if g.gap.reason is GapReason.MISSING_SEQUENCE]
    out: list[CandidateEvent] = []
    for n, d in enumerate(drafts, start=1):
        frames: dict[str, datetime] = {}
        for o in d.obs:
            frames.setdefault(o.frame_id, o.timestamp)
        ordered = sorted(frames.items(), key=lambda kv: (kv[1], kv[0]))
        overlapping = [g for g in drone_gaps if _overlaps(g.start_time, g.end_time, d.start, d.end)]
        caveats = list(d.caveats) + [
            f"drone-wide gap {g.gap_id} (missing sequence {g.missing_sequences}) overlaps this "
            "window; the lost frame's zone is unknown"
            for g in overlapping
        ]
        confs = [o.confidence for o in d.obs if o.confidence is not None]
        out.append(
            CandidateEvent(
                candidate_id=f"CAND-{n:03d}",
                candidate_type=d.type,
                zone=d.zone,
                object_type=d.object_type,
                entity_hypothesis_ids=d.entities,
                observation_ids=[o.observation_id for o in d.obs],
                frame_ids=[f for f, _ in ordered],
                frame_timestamps=[t for _, t in ordered],
                start_time=d.start,
                end_time=d.end,
                timing=d.timing,
                local_start=to_local(d.start, config.timezone).isoformat(),
                local_end=to_local(d.end, config.timezone).isoformat(),
                uncertainty_reasons=d.reasons,
                uncertainty_detail=d.detail,
                not_confirmed_because=d.why,
                min_observation_confidence=min(confs) if confs else None,
                caveats=caveats,
                overlapping_gap_ids=[g.gap_id for g in overlapping],
                summary=d.summary,
            )
        )
    return out


def _uncertain_runs(
    tl: ZoneTimeline,
    by_id: dict[str, Observation],
    below: float,
    config: PropertyConfig,
) -> list[_Draft]:
    spacing = config.monitoring.loitering.max_sighting_spacing_s
    continuity = config.reasoning.continuity_gap_s
    runs: list[tuple[list[Observation], int]] = []  # (observations, last sample index)
    open_runs: dict[ObjectType, int] = {}  # object type -> index into runs
    for i, s in enumerate(tl.samples):
        for oid in s.observation_ids:
            o = by_id[oid]
            if not _is_uncertain(o, below):
                continue
            k = open_runs.get(o.object_type)
            if k is not None:
                obs, last_i = runs[k]
                close = (
                    last_i == i - 1
                    and (o.timestamp - obs[-1].timestamp).total_seconds() <= continuity
                    and tl.intervals[i - 1].kind is not IntervalKind.MONITORING_GAP
                )
                if close:
                    obs.append(o)
                    runs[k] = (obs, i)
                    continue
            runs.append(([o], i))
            open_runs[o.object_type] = len(runs) - 1
    drafts: list[_Draft] = []
    for obs, last_i in runs:
        first, last = obs[0], obs[-1]
        tname = first.object_type.value
        conf = min(o.confidence for o in obs)
        reasons = [UncertaintyReason.LOW_CONFIDENCE]
        detail = f"perception confidence {conf} is below the uncertainty threshold {below}"
        why = (
            "project policy: no confirmed event is inferred from an uncertain observation; "
            "the sighting is kept as a candidate only"
        )
        caveats = [
            "sightings are grouped by zone, object type and time only; not an identity claim"
        ]
        nxt = tl.samples[last_i + 1] if last_i + 1 < len(tl.samples) else None
        iv = tl.intervals[last_i] if last_i < len(tl.intervals) else None
        if iv is not None and iv.kind is IntervalKind.MONITORING_GAP:
            caveats.append(
                f"the next sample of {tl.zone.value} follows monitoring gap {iv.gap_id}: absence "
                "after the last uncertain sighting is not established, so no possible exit"
            )
        group: list[_Draft] = []
        shared = (tl.zone, first.object_type, reasons, detail, why, caveats)

        def make(type_, start, end, timing, members, text, group=group, shared=shared):
            group.append(_draft(type_, start, end, timing, members, text, *shared))

        make(
            CandidateType.POSSIBLE_ZONE_ENTRY, first.timestamp, first.timestamp,
            EventTiming.FIRST_SEEN, [first],
            f"possible {tname} entry into {tl.zone.value} at {first.frame_id} (uncertain)",
        )  # fmt: skip
        if len(obs) >= 2:
            gaps = [
                (b.timestamp - a.timestamp).total_seconds()
                for a, b in zip(obs, obs[1:], strict=False)
            ]
            timing = (
                EventTiming.SAMPLED_SPAN
                if all(g <= spacing for g in gaps)
                else EventTiming.ESTIMATED_SPAN
            )
            make(
                CandidateType.POSSIBLE_DWELL, first.timestamp, last.timestamp, timing, list(obs),
                f"possible {tname} presence in {tl.zone.value} across {len(obs)} uncertain "
                "sightings",
            )  # fmt: skip
        if (
            nxt is not None
            and nxt.state is SampleState.OBSERVED_EMPTY
            and iv is not None
            and iv.kind is not IntervalKind.MONITORING_GAP
        ):
            empty = by_id[nxt.observation_ids[0]]
            make(
                CandidateType.POSSIBLE_ZONE_EXIT, last.timestamp, empty.timestamp,
                EventTiming.WITHIN_WINDOW, [last, empty],
                f"possible {tname} exit from {tl.zone.value} between {last.frame_id} and "
                f"{empty.frame_id} (uncertain)",
            )  # fmt: skip
        drafts.extend(group)
    return drafts


def _draft(
    type_, start, end, timing, members, text, zone, object_type, reasons, detail, why, caveats
):
    return _Draft(
        type_, zone, object_type, start, end, timing, members, reasons, detail, why, [], caveats,
        text,
    )  # fmt: skip


def _is_uncertain(o: Observation, below: float) -> bool:
    return (
        o.kind is ObservationKind.DETECTION
        and o.object_type is not ObjectType.UNKNOWN
        and o.confidence is not None
        and o.confidence < below
    )
