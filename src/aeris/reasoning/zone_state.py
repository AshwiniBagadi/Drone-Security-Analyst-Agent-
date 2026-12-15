"""Zone-state reconstruction: what can be established about each zone over time.

Per zone, from RECEIVED frames only:
- a SAMPLE per frame: objects observed / observed empty / uncertain / inconclusive. A frame with
  detections says nothing about objects it did not mention, so it never establishes emptiness.
- an INTERVAL between consecutive samples:
  * MONITORING_GAP - the ingestion stage found silence longer than the gap limit (never filled);
  * EMPTY_SPAN     - both ends explicitly empty, within the gap limit, and no drone-wide gap
                     (unknown zone) overlaps it - the configured sampling assumption justifies
                     treating the zone as empty between them;
  * UNRESOLVED     - anything else: no claim.
Before a zone's first frame and after its last, the state is unknown; a zone with no frame is
NEVER_OBSERVED. A missing frame is never an empty sample.
"""

from aeris.ingestion.models import DetectedGap, IngestionReport
from aeris.models.common import Zone
from aeris.models.gap import GapReason
from aeris.models.observation import Observation
from aeris.perception.base import PerceptionStatus
from aeris.perception.pipeline import PerceptionReport
from aeris.reasoning.models import (
    IntervalKind,
    SampleState,
    ZoneInterval,
    ZoneSample,
    ZoneTimeline,
)


def build_timelines(
    ingestion: IngestionReport, perception: PerceptionReport, uncertain_below: float
) -> list[ZoneTimeline]:
    results = {r.frame_id: r for r in perception.frames}
    zone_gaps = {
        (g.gap.zone, g.after_frame_id, g.before_frame_id): g.gap.gap_id
        for g in ingestion.gaps
        if g.gap.zone is not None
    }
    drone_gaps = [g for g in ingestion.gaps if g.gap.reason is GapReason.MISSING_SEQUENCE]

    timelines: list[ZoneTimeline] = []
    for zone in Zone:
        frames = [i.frame for i in ingestion.ordered_frames if i.frame.zone is zone]
        samples = [_sample(f, results.get(f.frame_id), uncertain_below) for f in frames]
        intervals = [
            _interval(a, b, zone_gaps, drone_gaps)
            for a, b in zip(samples, samples[1:], strict=False)
        ]
        timelines.append(
            ZoneTimeline(
                zone=zone, never_observed=not samples, samples=samples, intervals=intervals
            )
        )
    return timelines


def _sample(frame, result, uncertain_below: float) -> ZoneSample:
    obs: list[Observation] = list(result.observations) if result else []
    if result is None or result.status is PerceptionStatus.INCONCLUSIVE:
        state = SampleState.INCONCLUSIVE
    elif result.status is PerceptionStatus.EMPTY:
        state = SampleState.OBSERVED_EMPTY
    elif any(o.confidence is None or o.confidence >= uncertain_below for o in obs):
        state = SampleState.OBJECTS_OBSERVED  # at least one certain detection
    elif obs:
        state = SampleState.UNCERTAIN  # only low-confidence detections
    else:
        state = SampleState.INCONCLUSIVE
    return ZoneSample(
        zone=frame.zone,
        frame_id=frame.frame_id,
        timestamp=frame.timestamp,
        state=state,
        observation_ids=[o.observation_id for o in obs],
    )


def _interval(
    a: ZoneSample,
    b: ZoneSample,
    zone_gaps: dict[tuple, str],
    drone_gaps: list[DetectedGap],
) -> ZoneInterval:
    overlapping = [
        g.gap.gap_id
        for g in drone_gaps
        if g.gap.start_time < b.timestamp and g.gap.end_time > a.timestamp
    ]
    gap_id = zone_gaps.get((a.zone, a.frame_id, b.frame_id))
    if gap_id is not None:
        kind = IntervalKind.MONITORING_GAP
    elif (
        a.state is SampleState.OBSERVED_EMPTY
        and b.state is SampleState.OBSERVED_EMPTY
        and not overlapping
    ):
        kind = IntervalKind.EMPTY_SPAN
    else:
        kind = IntervalKind.UNRESOLVED
    return ZoneInterval(
        zone=a.zone,
        start_time=a.timestamp,
        end_time=b.timestamp,
        start_frame_id=a.frame_id,
        end_frame_id=b.frame_id,
        kind=kind,
        gap_id=gap_id,
        drone_gap_ids=overlapping,
    )
