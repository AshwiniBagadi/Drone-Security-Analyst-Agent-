"""MonitoringGap: expected data that was not received."""

from enum import StrEnum
from typing import Self

from pydantic import Field, model_validator

from aeris.models.common import AerisModel, Id, UtcDatetime, Zone


class GapReason(StrEnum):
    NO_FRAMES_IN_INTERVAL = "no_frames_in_interval"  # zone-specific: not seen for too long
    MISSING_SEQUENCE = "missing_sequence"  # drone-wide: counter skipped numbers
    UNKNOWN = "unknown"


def check_gap_scope(reason: GapReason, zone: Zone | None, missing_sequences: list[int]) -> None:
    """Raise ValueError unless reason, zone and missing sequence numbers fit together.

    Two kinds of gap are kept strictly apart:
    - zone-specific (``no_frames_in_interval``): needs a zone, has no sequence numbers;
    - drone-wide (``missing_sequence``): the lost frame's zone is *unknown*, so ``zone`` must be
      ``None``. A zone is never inferred for it without evidence.
    """
    if any(n < 0 for n in missing_sequences):
        raise ValueError("missing_sequences must be non-negative")
    if reason is GapReason.NO_FRAMES_IN_INTERVAL:
        if zone is None:
            raise ValueError("a no_frames_in_interval gap needs a zone")
        if missing_sequences:
            raise ValueError("a no_frames_in_interval gap has no missing sequence numbers")
    elif reason is GapReason.MISSING_SEQUENCE:
        if zone is not None:
            raise ValueError("a missing_sequence gap is drone-wide: its zone is unknown (None)")
        if not missing_sequences:
            raise ValueError("a missing_sequence gap must list the missing sequence numbers")


class MonitoringGap(AerisModel):
    """A period in which monitoring is *unknown* - the opposite of an empty observation.

    ``start_time`` is the last data received before the gap, ``end_time`` the first received
    after it. Nothing may be concluded about the zone inside the interval.
    """

    gap_id: Id
    zone: Zone | None = None
    start_time: UtcDatetime
    end_time: UtcDatetime
    reason: GapReason
    missing_sequences: list[int] = Field(default_factory=list)

    @model_validator(mode="after")
    def _consistent(self) -> Self:
        if self.end_time <= self.start_time:
            raise ValueError("a gap must have end_time later than start_time")
        check_gap_scope(self.reason, self.zone, self.missing_sequences)
        return self
