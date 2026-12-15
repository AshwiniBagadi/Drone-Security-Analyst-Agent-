"""Alert: a rule-triggered notification."""

from enum import StrEnum
from typing import Self

from pydantic import Field, model_validator

from aeris.models.common import AerisModel, Id, NonEmptyStr, UtcDatetime, Zone


class AlertSeverity(StrEnum):
    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"


class Alert(AerisModel):
    """Raised by a configured rule. Always traceable to events and/or monitoring gaps."""

    alert_id: Id
    rule_id: Id
    severity: AlertSeverity
    timestamp: UtcDatetime  # when the rule condition was first satisfied
    zone: Zone | None = None  # None for alerts not tied to one zone
    message: NonEmptyStr
    recommendation: NonEmptyStr | None = None
    event_ids: list[Id] = Field(default_factory=list)
    gap_ids: list[Id] = Field(default_factory=list)
    entity_ids: list[Id] = Field(default_factory=list)

    @model_validator(mode="after")
    def _has_evidence(self) -> Self:
        if not self.event_ids and not self.gap_ids:
            raise ValueError("an alert must reference at least one event or monitoring gap")
        return self
