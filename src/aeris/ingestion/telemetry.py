"""Telemetry processing and frame<->telemetry linking.

Linking strategy (conservative: no link is better than a wrong link)
1. The frame names a telemetry id (``frame.telemetry_id``): that is the strongest evidence.
   Link (method REFERENCE) only if the sample exists, is not conflicted/rejected, belongs to the
   same drone, and its timestamp is within the tolerance of the frame's. Otherwise make NO link and
   record why; do not fall back to a timestamp guess, because the frame explicitly pointed at a
   specific sample that turned out unusable.
2. The frame names nothing: look for samples of the same drone within the tolerance. Exactly one
   nearest sample -> link (method TIMESTAMP). Two candidates equally near -> AMBIGUOUS, no link.
   None -> no link.
The tolerance is inclusive and configurable (``IngestionSettings.telemetry_match_tolerance_s``;
0 = exact timestamp match). A sample may be linked to more than one frame (e.g. two frames a
second apart); telemetry order of arrival does not matter because linking runs on the full set.
Limitations: the sample's own ``zone`` label is not cross-checked; "nearest" ignores which sample
is more plausible; no interpolation between samples.
"""

from collections.abc import Sequence
from dataclasses import dataclass

from aeris.ingestion.dedup import dedupe
from aeris.ingestion.models import (
    ConflictRecord,
    DuplicateRecord,
    IngestionIssue,
    IssueCode,
    IssueSeverity,
    LateRecord,
    LinkMethod,
    LinkReason,
    TelemetryLink,
)
from aeris.ingestion.ordering import find_late
from aeris.ingestion.validation import RejectedRecord
from aeris.models.frame import Frame
from aeris.models.telemetry import TelemetrySample


@dataclass(frozen=True)
class TelemetryStage:
    samples: list[TelemetrySample]  # accepted, chronological
    duplicates: list[DuplicateRecord]
    conflicts: list[ConflictRecord]
    late: list[LateRecord]
    rejected_ids: frozenset[str]
    conflicted_ids: frozenset[str]  # conflicting deliveries, or an id that is both valid & rejected
    issues: list[IngestionIssue]


def process_telemetry(
    items: Sequence[tuple[int, TelemetrySample]], rejected: Sequence[RejectedRecord]
) -> TelemetryStage:
    result = dedupe(items, lambda s: s.telemetry_id, "telemetry")
    late = find_late(result.accepted, lambda s: s.telemetry_id, lambda s: s.timestamp, "telemetry")
    rejected_ids = frozenset(r.record_id for r in rejected if r.record_id is not None)
    conflicted = {c.record_id for c in result.conflicts}

    issues: list[IngestionIssue] = []
    for r in rejected:
        issues.append(
            IngestionIssue(
                code=IssueCode.REJECTED_TELEMETRY,
                severity=IssueSeverity.WARNING,
                message=f"telemetry record #{r.index} rejected: {'; '.join(r.errors)}",
                telemetry_ids=[r.record_id] if r.record_id else [],
            )
        )
    for d in result.duplicates:
        issues.append(
            IngestionIssue(
                code=IssueCode.DUPLICATE_TELEMETRY,
                severity=IssueSeverity.INFO,
                message=f"telemetry {d.record_id} delivered again at {d.duplicate_arrival_indexes}",
                telemetry_ids=[d.record_id],
            )
        )
    for c in result.conflicts:
        issues.append(
            IngestionIssue(
                code=IssueCode.CONFLICTING_TELEMETRY,
                severity=IssueSeverity.ERROR,
                message=f"telemetry {c.record_id} delivered with conflicting {c.differing_fields}",
                telemetry_ids=[c.record_id],
            )
        )
    # An id that is valid in one delivery and invalid in another cannot be trusted either.
    for _, sample in result.accepted:
        if sample.telemetry_id in rejected_ids:
            conflicted.add(sample.telemetry_id)
            issues.append(
                IngestionIssue(
                    code=IssueCode.CONFLICTING_TELEMETRY,
                    severity=IssueSeverity.ERROR,
                    message=f"telemetry {sample.telemetry_id} has a valid and a rejected record",
                    telemetry_ids=[sample.telemetry_id],
                )
            )
    for lr in late:
        issues.append(
            IngestionIssue(
                code=IssueCode.OUT_OF_ORDER_TELEMETRY,
                severity=IssueSeverity.INFO,
                message=(
                    f"telemetry {lr.record_id} arrived {lr.lateness_s:.0f}s behind "
                    f"{lr.latest_prior_id}"
                ),
                telemetry_ids=[lr.record_id],
            )
        )
    usable = [s for _, s in result.accepted if s.telemetry_id not in conflicted]
    usable.sort(key=lambda s: (s.timestamp, s.telemetry_id))
    return TelemetryStage(
        samples=usable,
        duplicates=result.duplicates,
        conflicts=result.conflicts,
        late=late,
        rejected_ids=rejected_ids,
        conflicted_ids=frozenset(conflicted),
        issues=issues,
    )


def _none(frame: Frame, reason: LinkReason, **extra) -> TelemetryLink:
    return TelemetryLink(frame_id=frame.frame_id, method=LinkMethod.NONE, reason=reason, **extra)


def link_telemetry(
    frames: Sequence[Frame], stage: TelemetryStage, tolerance_s: int
) -> tuple[list[TelemetryLink], list[IngestionIssue]]:
    by_id = {s.telemetry_id: s for s in stage.samples}
    links: list[TelemetryLink] = []
    issues: list[IngestionIssue] = []
    for frame in frames:
        link = _link_one(frame, stage, by_id, tolerance_s)
        links.append(link)
        if link.method is LinkMethod.NONE:
            issues.append(
                IngestionIssue(
                    code=IssueCode.TELEMETRY_NOT_LINKED,
                    severity=IssueSeverity.WARNING,
                    message=f"frame {frame.frame_id}: no telemetry linked ({link.reason.value})",
                    frame_ids=[frame.frame_id],
                    telemetry_ids=[frame.telemetry_id] if frame.telemetry_id else [],
                )
            )
    return links, issues


def _link_one(
    frame: Frame, stage: TelemetryStage, by_id: dict[str, TelemetrySample], tolerance_s: int
) -> TelemetryLink:
    ref = frame.telemetry_id
    if ref is not None:
        if ref in stage.conflicted_ids:
            return _none(frame, LinkReason.REFERENCE_CONFLICTED)
        sample = by_id.get(ref)
        if sample is not None:
            delta = (sample.timestamp - frame.timestamp).total_seconds()
            if sample.drone_id != frame.drone_id or abs(delta) > tolerance_s:
                return _none(frame, LinkReason.REFERENCE_INCONSISTENT, delta_s=delta)
            return TelemetryLink(
                frame_id=frame.frame_id,
                method=LinkMethod.REFERENCE,
                telemetry_id=ref,
                delta_s=delta,
            )
        if ref in stage.rejected_ids:
            return _none(frame, LinkReason.REFERENCE_REJECTED)
        return _none(frame, LinkReason.REFERENCE_MISSING)

    candidates = sorted(
        (
            (abs((s.timestamp - frame.timestamp).total_seconds()), s.telemetry_id, s)
            for s in stage.samples
            if s.drone_id == frame.drone_id
            and abs((s.timestamp - frame.timestamp).total_seconds()) <= tolerance_s
        ),
        key=lambda c: (c[0], c[1]),
    )
    if not candidates:
        return _none(frame, LinkReason.NO_REFERENCE_NO_CANDIDATE)
    if len(candidates) > 1 and candidates[0][0] == candidates[1][0]:
        tied = [c[1] for c in candidates if c[0] == candidates[0][0]]
        return _none(frame, LinkReason.AMBIGUOUS, candidate_ids=tied)
    best = candidates[0][2]
    return TelemetryLink(
        frame_id=frame.frame_id,
        method=LinkMethod.TIMESTAMP,
        telemetry_id=best.telemetry_id,
        delta_s=(best.timestamp - frame.timestamp).total_seconds(),
    )
