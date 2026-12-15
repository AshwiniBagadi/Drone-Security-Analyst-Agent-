"""Result models of the ingestion stage: what later stages consume.

Everything here is plain, immutable data. Later stages should read ``IngestionReport`` and never
reach into ingestion internals. Arrival positions are kept everywhere for debugging; none of the
original evidence (duplicates, conflicts, late arrivals, rejects) is dropped.
"""

from enum import StrEnum
from typing import Literal, Self

from pydantic import Field, model_validator

from aeris.ingestion.validation import RejectedRecord
from aeris.models.common import AerisModel, Id, UtcDatetime, Zone
from aeris.models.frame import Frame
from aeris.models.gap import MonitoringGap
from aeris.models.telemetry import TelemetrySample

RecordType = Literal["frame", "telemetry"]


class IssueSeverity(StrEnum):
    INFO = "info"
    WARNING = "warning"
    ERROR = "error"


class IssueCode(StrEnum):
    REJECTED_FRAME = "rejected_frame"
    REJECTED_TELEMETRY = "rejected_telemetry"
    DUPLICATE_FRAME = "duplicate_frame"
    CONFLICTING_FRAME = "conflicting_frame"
    DUPLICATE_TELEMETRY = "duplicate_telemetry"
    CONFLICTING_TELEMETRY = "conflicting_telemetry"
    OUT_OF_ORDER_FRAME = "out_of_order_frame"
    OUT_OF_ORDER_TELEMETRY = "out_of_order_telemetry"
    MISSING_SEQUENCE = "missing_sequence"
    SEQUENCE_GAP_UNBOUNDED = "sequence_gap_unbounded"
    SEQUENCE_COLLISION = "sequence_collision"
    SEQUENCE_ORDER_MISMATCH = "sequence_order_mismatch"
    TELEMETRY_NOT_LINKED = "telemetry_not_linked"
    ZONE_NEVER_OBSERVED = "zone_never_observed"


class IngestionIssue(AerisModel):
    """One thing worth a human's attention. The structured sections hold the full evidence."""

    code: IssueCode
    severity: IssueSeverity
    message: str
    frame_ids: list[Id] = Field(default_factory=list)
    telemetry_ids: list[Id] = Field(default_factory=list)


class IngestedFrame(AerisModel):
    """A frame that passed ingestion (unique, non-conflicting), with its arrival evidence."""

    frame: Frame
    arrival_index: int = Field(ge=0)  # position of its first delivery in the input
    out_of_order: bool  # arrived after a frame with a later timestamp


class DuplicateRecord(AerisModel):
    """An id delivered more than once with identical content. Only the first delivery is kept."""

    record_type: RecordType
    record_id: Id
    first_arrival_index: int = Field(ge=0)
    duplicate_arrival_indexes: list[int] = Field(min_length=1)


class ConflictVersion(AerisModel):
    arrival_index: int = Field(ge=0)
    content: dict  # the record as delivered (JSON-mode dump)


class ConflictRecord(AerisModel):
    """An id delivered with different content. Nothing is overwritten and no version is trusted:
    the record is quarantined (kept here, absent from the processed output)."""

    record_type: RecordType
    record_id: Id
    versions: list[ConflictVersion] = Field(min_length=2)
    differing_fields: list[str]


class LateRecord(AerisModel):
    """Arrived after a record with a later timestamp (batch ingestion re-sorts it)."""

    record_type: RecordType
    record_id: Id
    arrival_index: int = Field(ge=0)
    timestamp: UtcDatetime
    latest_prior_id: Id
    latest_prior_timestamp: UtcDatetime
    lateness_s: float  # how much earlier than the latest prior record it is


class LinkMethod(StrEnum):
    REFERENCE = "reference"  # the frame names the telemetry id and it checks out
    TIMESTAMP = "timestamp"  # no reference; one clearly nearest sample within tolerance
    NONE = "none"  # no link made: evidence insufficient (see ``reason``)


class LinkReason(StrEnum):
    NO_REFERENCE_NO_CANDIDATE = "no_reference_no_candidate"
    AMBIGUOUS = "ambiguous"  # two equally near candidates
    REFERENCE_MISSING = "reference_missing"  # id not present in the telemetry input
    REFERENCE_REJECTED = "reference_rejected"  # id exists but the record failed validation
    REFERENCE_CONFLICTED = "reference_conflicted"  # id delivered with conflicting content
    REFERENCE_INCONSISTENT = "reference_inconsistent"  # other drone, or outside the tolerance


class TelemetryLink(AerisModel):
    frame_id: Id
    method: LinkMethod
    telemetry_id: Id | None = None
    delta_s: float | None = None  # telemetry time minus frame time, when a sample was considered
    reason: LinkReason | None = None  # set exactly when no link was made
    candidate_ids: list[Id] = Field(default_factory=list)  # for AMBIGUOUS

    @model_validator(mode="after")
    def _consistent(self) -> Self:
        linked = self.method is not LinkMethod.NONE
        if linked and (self.telemetry_id is None or self.reason is not None):
            raise ValueError("a link needs a telemetry_id and no failure reason")
        if not linked and (self.telemetry_id is not None or self.reason is None):
            raise ValueError("an unlinked frame needs a reason and no telemetry_id")
        return self


class DetectedGap(AerisModel):
    """A monitoring gap plus the evidence that bounds it."""

    gap: MonitoringGap
    after_frame_id: Id  # last trusted frame before the gap
    before_frame_id: Id  # first trusted frame after the gap
    after_sequence: int | None = None
    before_sequence: int | None = None


class ZoneCoverage(AerisModel):
    """What was actually received for a zone. Says nothing about time outside [first, last]."""

    zone: Zone
    frame_count: int = Field(ge=0)
    first_frame_id: Id | None = None
    first_time: UtcDatetime | None = None
    last_frame_id: Id | None = None
    last_time: UtcDatetime | None = None


class IngestionParameters(AerisModel):
    """The settings the run used, recorded so a report can be understood on its own."""

    expected_frame_interval_s: int
    gap_grace_period_s: int
    gap_limit_s: int
    telemetry_match_tolerance_s: int


class IngestionSummary(AerisModel):
    frames_received: int  # valid deliveries, duplicates included
    frames_rejected: int
    frames_accepted: int  # unique, non-conflicting
    frame_duplicates: int  # extra deliveries beyond the first
    frame_conflicts: int  # ids quarantined
    frames_out_of_order: int
    telemetry_received: int
    telemetry_rejected: int
    telemetry_accepted: int
    telemetry_links: int
    telemetry_unlinked: int
    zone_gaps: int
    sequence_gaps: int
    issues: int


class IngestionReport(AerisModel):
    parameters: IngestionParameters
    summary: IngestionSummary
    ordered_frames: list[IngestedFrame]  # chronological; deterministic
    duplicates: list[DuplicateRecord]  # frames and telemetry
    conflicts: list[ConflictRecord]  # frames and telemetry
    late_records: list[LateRecord]  # frames and telemetry
    rejected_frames: list[RejectedRecord]
    rejected_telemetry: list[RejectedRecord]
    telemetry: list[TelemetrySample]  # accepted, chronological
    telemetry_links: list[TelemetryLink]  # one per ordered frame, same order
    gaps: list[DetectedGap]  # zone-specific and drone-wide, ordered by start time
    zone_coverage: list[ZoneCoverage]  # one per zone
    issues: list[IngestionIssue]

    def frame_ids(self) -> list[str]:
        return [i.frame.frame_id for i in self.ordered_frames]

    def link_for(self, frame_id: str) -> TelemetryLink | None:
        return next((link for link in self.telemetry_links if link.frame_id == frame_id), None)
