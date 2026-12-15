"""Frame stage: dedup/conflicts, lateness, chronological order, sequence consistency."""

from collections import defaultdict
from collections.abc import Sequence
from dataclasses import dataclass

from aeris.ingestion.dedup import dedupe
from aeris.ingestion.models import (
    ConflictRecord,
    DuplicateRecord,
    IngestedFrame,
    IngestionIssue,
    IssueCode,
    IssueSeverity,
    LateRecord,
)
from aeris.ingestion.ordering import find_late, frame_sort_key
from aeris.ingestion.validation import RejectedRecord
from aeris.models.frame import Frame


@dataclass(frozen=True)
class FrameStage:
    ordered: list[IngestedFrame]  # chronological
    duplicates: list[DuplicateRecord]
    conflicts: list[ConflictRecord]
    late: list[LateRecord]
    issues: list[IngestionIssue]


def process_frames(
    items: Sequence[tuple[int, Frame]], rejected: Sequence[RejectedRecord]
) -> FrameStage:
    result = dedupe(items, lambda f: f.frame_id, "frame")
    late = find_late(result.accepted, lambda f: f.frame_id, lambda f: f.timestamp, "frame")
    late_ids = {lr.record_id for lr in late}

    ordered = sorted(
        (
            IngestedFrame(frame=f, arrival_index=i, out_of_order=f.frame_id in late_ids)
            for i, f in result.accepted
        ),
        key=lambda item: frame_sort_key(item.frame),
    )

    issues: list[IngestionIssue] = []
    for r in rejected:
        issues.append(
            IngestionIssue(
                code=IssueCode.REJECTED_FRAME,
                severity=IssueSeverity.ERROR,
                message=f"frame record #{r.index} rejected: {'; '.join(r.errors)}",
                frame_ids=[r.record_id] if r.record_id else [],
            )
        )
    for d in result.duplicates:
        issues.append(
            IngestionIssue(
                code=IssueCode.DUPLICATE_FRAME,
                severity=IssueSeverity.INFO,
                message=(
                    f"frame {d.record_id} delivered {len(d.duplicate_arrival_indexes) + 1}x with "
                    f"identical content; extra deliveries at positions "
                    f"{d.duplicate_arrival_indexes} ignored"
                ),
                frame_ids=[d.record_id],
            )
        )
    for c in result.conflicts:
        issues.append(
            IngestionIssue(
                code=IssueCode.CONFLICTING_FRAME,
                severity=IssueSeverity.ERROR,
                message=(
                    f"frame {c.record_id} delivered with conflicting {c.differing_fields}; "
                    f"quarantined, no version trusted"
                ),
                frame_ids=[c.record_id],
            )
        )
    for lr in late:
        issues.append(
            IngestionIssue(
                code=IssueCode.OUT_OF_ORDER_FRAME,
                severity=IssueSeverity.WARNING,
                message=(
                    f"frame {lr.record_id} arrived after {lr.latest_prior_id} though captured "
                    f"{lr.lateness_s:.0f}s earlier; re-ordered by timestamp"
                ),
                frame_ids=[lr.record_id],
            )
        )
    issues.extend(_sequence_issues([item.frame for item in ordered]))
    return FrameStage(ordered, result.duplicates, result.conflicts, late, issues)


def _sequence_issues(ordered: list[Frame]) -> list[IngestionIssue]:
    """Different frames sharing a (drone, sequence), or sequence running against time."""
    issues: list[IngestionIssue] = []
    owners: dict[tuple[str, int], list[str]] = defaultdict(list)
    running_max: dict[str, tuple[int, str]] = {}
    for f in ordered:
        if f.sequence is None:
            continue
        owners[(f.drone_id, f.sequence)].append(f.frame_id)
        prev = running_max.get(f.drone_id)
        if prev is not None and f.sequence < prev[0]:
            issues.append(
                IngestionIssue(
                    code=IssueCode.SEQUENCE_ORDER_MISMATCH,
                    severity=IssueSeverity.WARNING,
                    message=(
                        f"frame {f.frame_id} (seq {f.sequence}) is later in time than "
                        f"{prev[1]} (seq {prev[0]}) but has a lower sequence number"
                    ),
                    frame_ids=[prev[1], f.frame_id],
                )
            )
        if prev is None or f.sequence > prev[0]:
            running_max[f.drone_id] = (f.sequence, f.frame_id)
    for (drone, seq), ids in owners.items():
        if len(ids) > 1:
            issues.append(
                IngestionIssue(
                    code=IssueCode.SEQUENCE_COLLISION,
                    severity=IssueSeverity.ERROR,
                    message=f"drone {drone} sequence {seq} is used by different frames {ids}",
                    frame_ids=ids,
                )
            )
    return issues
