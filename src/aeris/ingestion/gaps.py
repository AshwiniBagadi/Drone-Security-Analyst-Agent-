"""Monitoring-gap detection. A gap means 'expected data did not arrive'; it is never 'empty'.

Two kinds, deliberately separate:
1. Zone-specific gaps - from received frame timestamps. For each zone, consecutive trusted frames
   further apart than ``expected_frame_interval_s + gap_grace_period_s`` (STRICTLY greater) leave
   a gap between them. An empty frame is a received frame: it is coverage, never a gap.
2. Drone-wide sequence gaps - from skipped sequence numbers of one drone. The lost frame's zone is
   unknown, so ``zone`` stays ``None``; no zone is ever inferred.

First/last-frame policy (conservative): nothing is known about a zone before its first received
frame or after its last, so NO gap is created there and no start/end of monitoring is invented.
Sequence numbers before the lowest or after the highest received one are likewise not counted as
missing. Zone coverage (first/last frame per zone) is reported instead, and a zone with no frames
at all is reported as never observed.

Only trusted (accepted) frames bound a gap; quarantined frames never do. A quarantined frame's
sequence number still counts as 'received' so it does not fake a missing number.
"""

from collections import defaultdict
from collections.abc import Mapping, Sequence
from datetime import datetime

from aeris.ingestion.models import (
    DetectedGap,
    IngestionIssue,
    IssueCode,
    IssueSeverity,
    ZoneCoverage,
)
from aeris.models.common import Zone
from aeris.models.frame import Frame
from aeris.models.gap import GapReason, MonitoringGap


def _stamp(moment: datetime) -> str:
    return moment.strftime("%Y%m%dT%H%M%SZ")


def detect_zone_gaps(ordered: Sequence[Frame], limit_s: int) -> list[DetectedGap]:
    """``ordered`` must be chronological (it is, coming from the frame stage)."""
    by_zone: dict[Zone, list[Frame]] = defaultdict(list)
    for f in ordered:
        by_zone[f.zone].append(f)
    gaps: list[DetectedGap] = []
    for zone, frames in by_zone.items():
        for prev, nxt in zip(frames, frames[1:], strict=False):
            if (nxt.timestamp - prev.timestamp).total_seconds() > limit_s:
                gaps.append(
                    DetectedGap(
                        gap=MonitoringGap(
                            gap_id=f"GAP-{zone.value}-{_stamp(prev.timestamp)}",
                            zone=zone,
                            start_time=prev.timestamp,
                            end_time=nxt.timestamp,
                            reason=GapReason.NO_FRAMES_IN_INTERVAL,
                        ),
                        after_frame_id=prev.frame_id,
                        before_frame_id=nxt.frame_id,
                        after_sequence=prev.sequence,
                        before_sequence=nxt.sequence,
                    )
                )
    return gaps


def _runs(numbers: list[int]) -> list[list[int]]:
    runs: list[list[int]] = []
    for n in numbers:
        if runs and n == runs[-1][-1] + 1:
            runs[-1].append(n)
        else:
            runs.append([n])
    return runs


def detect_sequence_gaps(
    ordered: Sequence[Frame], extra_present: Mapping[str, set[int]]
) -> tuple[list[DetectedGap], list[IngestionIssue]]:
    """Drone-wide gaps. ``extra_present`` = sequence numbers seen only on quarantined frames."""
    by_drone: dict[str, list[Frame]] = defaultdict(list)
    for f in ordered:
        if f.sequence is not None:
            by_drone[f.drone_id].append(f)
    gaps: list[DetectedGap] = []
    issues: list[IngestionIssue] = []
    for drone, frames in by_drone.items():
        present = {f.sequence for f in frames} | set(extra_present.get(drone, ()))
        missing = sorted(set(range(min(present), max(present) + 1)) - present)
        for run in _runs(missing):
            below = [f for f in frames if f.sequence < run[0]]
            above = [f for f in frames if f.sequence > run[-1]]
            if not below or not above:
                issues.append(_unbounded(drone, run, "no trusted frame on one side"))
                continue
            lo_seq = max(f.sequence for f in below)
            hi_seq = min(f.sequence for f in above)
            after = max(
                (f for f in below if f.sequence == lo_seq), key=lambda f: (f.timestamp, f.frame_id)
            )
            before = min(
                (f for f in above if f.sequence == hi_seq), key=lambda f: (f.timestamp, f.frame_id)
            )
            if before.timestamp <= after.timestamp:
                issues.append(_unbounded(drone, run, "timestamps do not increase across the hole"))
                continue
            gaps.append(
                DetectedGap(
                    gap=MonitoringGap(
                        gap_id=f"GAP-SEQ-{drone}-{run[0]}",
                        zone=None,
                        start_time=after.timestamp,
                        end_time=before.timestamp,
                        reason=GapReason.MISSING_SEQUENCE,
                        missing_sequences=run,
                    ),
                    after_frame_id=after.frame_id,
                    before_frame_id=before.frame_id,
                    after_sequence=after.sequence,
                    before_sequence=before.sequence,
                )
            )
            issues.append(
                IngestionIssue(
                    code=IssueCode.MISSING_SEQUENCE,
                    severity=IssueSeverity.WARNING,
                    message=(
                        f"drone {drone}: sequence {run} never received (between "
                        f"{after.frame_id} and {before.frame_id}); affected zone unknown"
                    ),
                    frame_ids=[after.frame_id, before.frame_id],
                )
            )
    return gaps, issues


def _unbounded(drone: str, run: list[int], why: str) -> IngestionIssue:
    return IngestionIssue(
        code=IssueCode.SEQUENCE_GAP_UNBOUNDED,
        severity=IssueSeverity.WARNING,
        message=f"drone {drone}: sequence {run} missing but no gap recorded ({why})",
    )


def zone_coverage(ordered: Sequence[Frame]) -> tuple[list[ZoneCoverage], list[IngestionIssue]]:
    coverage: list[ZoneCoverage] = []
    issues: list[IngestionIssue] = []
    for zone in Zone:
        frames = [f for f in ordered if f.zone is zone]
        if frames:
            coverage.append(
                ZoneCoverage(
                    zone=zone,
                    frame_count=len(frames),
                    first_frame_id=frames[0].frame_id,
                    first_time=frames[0].timestamp,
                    last_frame_id=frames[-1].frame_id,
                    last_time=frames[-1].timestamp,
                )
            )
        else:
            coverage.append(ZoneCoverage(zone=zone, frame_count=0))
            issues.append(
                IngestionIssue(
                    code=IssueCode.ZONE_NEVER_OBSERVED,
                    severity=IssueSeverity.WARNING,
                    message=f"no frame received for zone {zone.value}: its state is unknown",
                )
            )
    return coverage, issues
