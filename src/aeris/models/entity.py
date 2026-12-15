"""Entity: a tracked object hypothesis built from several observations."""

from typing import Self

from pydantic import Field, model_validator

from aeris.models.common import AerisModel, Id, ObjectAttributes, ObjectType, UtcDatetime, Zone


class Entity(AerisModel):
    """A *hypothesis* that several detections belong to the same object.

    It is a working label for reasoning ("the blue SUV"), not a guarantee about the real world:
    two similar vehicles can be merged wrongly, or one vehicle split in two.
    """

    entity_id: Id
    object_type: ObjectType
    attributes: ObjectAttributes = Field(default_factory=ObjectAttributes)
    first_seen: UtcDatetime
    last_seen: UtcDatetime
    last_zone: Zone
    observation_ids: list[Id] = Field(min_length=1)  # supporting detections

    @model_validator(mode="after")
    def _seen_order(self) -> Self:
        if self.last_seen < self.first_seen:
            raise ValueError("last_seen must not be earlier than first_seen")
        return self
