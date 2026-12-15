"""Observation: what perception concluded about one frame."""

from enum import StrEnum
from typing import Self

from pydantic import Field, model_validator

from aeris.models.common import (
    AerisModel,
    Confidence,
    Id,
    ObjectAction,
    ObjectAttributes,
    ObjectType,
    UtcDatetime,
    Visibility,
    Zone,
)


class ObservationKind(StrEnum):
    EMPTY = "empty"  # frame received and processed; no relevant object present
    DETECTION = "detection"  # one object was observed in the frame


class Observation(AerisModel):
    """One conclusion about one received frame.

    - ``EMPTY``: positive evidence that the zone looked empty at ``timestamp``. It exists only
      because a frame arrived. Missing frames never produce observations (see MonitoringGap).
    - ``DETECTION``: exactly one object. A frame with several objects yields several
      observations sharing ``frame_id``.

    ``entity_id`` is a tracking *hypothesis* ("probably the same object as before"), not a
    claim of real-world identity; ``association_confidence`` says how strong the hypothesis is.
    A low ``confidence`` marks an uncertain detection.
    """

    observation_id: Id
    frame_id: Id
    timestamp: UtcDatetime
    zone: Zone
    kind: ObservationKind
    object_type: ObjectType | None = None
    attributes: ObjectAttributes = Field(default_factory=ObjectAttributes)
    action: ObjectAction | None = None
    visibility: Visibility | None = None
    confidence: Confidence | None = None  # None = not scored
    entity_id: Id | None = None
    association_confidence: Confidence | None = None

    @model_validator(mode="after")
    def _kind_matches_fields(self) -> Self:
        if self.kind is ObservationKind.EMPTY:
            populated = (
                self.object_type,
                self.action,
                self.visibility,
                self.entity_id,
                self.association_confidence,
            )
            if any(v is not None for v in populated) or self.attributes != ObjectAttributes():
                raise ValueError("an empty observation must not describe any object")
        elif self.object_type is None:
            raise ValueError("a detection requires object_type (use 'unknown' if undeterminable)")
        if self.association_confidence is not None and self.entity_id is None:
            raise ValueError("association_confidence requires entity_id")
        return self
