"""Visits: an entity's stay in one zone, built only from that entity's own sightings.

A new visit starts when the entity is seen in a different zone, or when between two same-zone
sightings the zone was observed EMPTY (the entity had gone) or a MONITORING GAP lies (nothing is
known across it). Exit status is decided from the zone timeline: the first LATER explicit empty
frame confirms absence; a gap or a re-sighting before that means no exit can be claimed.
"""

from aeris.models.entity import Entity
from aeris.models.event import EventTiming
from aeris.models.observation import Observation
from aeris.reasoning.models import (
    ExitStatus,
    IntervalKind,
    SampleState,
    Visit,
    ZoneTimeline,
)


def build_visits(
    entities: list[Entity],
    observations: list[Observation],
    timelines: list[ZoneTimeline],
    max_sighting_spacing_s: int,
) -> list[Visit]:
    by_id = {o.observation_id: o for o in observations}
    timeline = {t.zone: t for t in timelines}
    index = {z: {s.frame_id: i for i, s in enumerate(t.samples)} for z, t in timeline.items()}
    visits: list[Visit] = []
    for entity in entities:
        sightings = sorted(
            (by_id[i] for i in entity.observation_ids),
            key=lambda o: (o.timestamp, o.observation_id),
        )
        groups: list[list[Observation]] = []
        for o in sightings:
            if groups and not _split(groups[-1][-1], o, timeline[o.zone], index[o.zone]):
                groups[-1].append(o)
            else:
                groups.append([o])
        for n, group in enumerate(groups, start=1):
            visits.append(_visit(entity, n, group, timeline, index, by_id, max_sighting_spacing_s))
    visits.sort(key=lambda v: (v.first_seen, v.entity_id, v.visit_id))
    return visits


def _split(prev: Observation, nxt: Observation, tl: ZoneTimeline, idx: dict[str, int]) -> bool:
    if prev.zone is not nxt.zone:
        return True
    i, j = idx[prev.frame_id], idx[nxt.frame_id]
    if any(tl.intervals[k].kind is IntervalKind.MONITORING_GAP for k in range(i, j)):
        return True
    return any(tl.samples[k].state is SampleState.OBSERVED_EMPTY for k in range(i + 1, j))


def _visit(entity, n, group, timeline, index, by_id, max_spacing_s) -> Visit:
    zone = group[-1].zone
    tl, idx = timeline[zone], index[zone]
    times = [o.timestamp for o in group]
    timing = None
    if len(group) >= 2:
        spacings = [(b - a).total_seconds() for a, b in zip(times, times[1:], strict=False)]
        timing = (
            EventTiming.SAMPLED_SPAN
            if all(x <= max_spacing_s for x in spacings)
            else EventTiming.ESTIMATED_SPAN
        )
    status = ExitStatus.NO_CONFIRMING_FRAME
    exit_frame = exit_obs = None
    for k in range(idx[group[-1].frame_id] + 1, len(tl.samples)):
        if tl.intervals[k - 1].kind is IntervalKind.MONITORING_GAP:
            status = ExitStatus.GAP_BEFORE_CONFIRMATION
            break
        sample = tl.samples[k]
        if any(by_id[i].entity_id == entity.entity_id for i in sample.observation_ids):
            status = ExitStatus.RESIGHTED
            break
        if sample.state is SampleState.OBSERVED_EMPTY:
            status = ExitStatus.CONFIRMED
            exit_frame, exit_obs = sample.frame_id, sample.observation_ids[0]
            break
    return Visit(
        visit_id=f"{entity.entity_id}-V{n}",
        entity_id=entity.entity_id,
        zone=zone,
        observation_ids=[o.observation_id for o in group],
        frame_ids=[o.frame_id for o in group],
        first_seen=times[0],
        last_seen=times[-1],
        dwell_timing=timing,
        exit_status=status,
        exit_frame_id=exit_frame,
        exit_observation_id=exit_obs,
    )
