"""Frame: one received video observation, described as text."""

from pydantic import Field

from aeris.models.common import AerisModel, Id, NonEmptyStr, UtcDatetime, Zone


class Frame(AerisModel):
    """A frame that was *received*. It is raw input: it carries no extracted objects.

    Whether the frame turns out to be empty or to contain objects is decided later by
    perception and recorded as ``Observation``s. A frame that was never received does not
    exist as a ``Frame`` at all - that situation is a ``MonitoringGap``.
    """

    frame_id: Id
    timestamp: UtcDatetime  # capture time (not arrival time); may arrive out of order
    zone: Zone
    drone_id: Id
    # Drone-side capture counter; lets ingestion notice missing/duplicate frames.
    sequence: int | None = Field(default=None, ge=0)
    description: NonEmptyStr  # simulated video content as text
    # Reference only; the sample may be absent or rejected, so it is not embedded.
    telemetry_id: Id | None = None
