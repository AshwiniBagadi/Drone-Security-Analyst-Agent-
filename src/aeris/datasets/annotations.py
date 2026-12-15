"""Ground-truth annotation schema for simulated evaluation scenarios.

Annotations are the answer key written by hand for a *simulated* scenario; they are not
real-world facts. They live apart from the raw inputs so a system can never read its own answers.

Event conventions (same as ``aeris.models.event``): an event's ``start_time``/``end_time`` equal the
earliest/latest timestamps of its evidence frames, and ``timing`` says how far those can be
trusted. All timestamps are UTC. ``object_label`` / entity ``label`` are annotation-local names,
not system entity IDs.
"""

from typing import Self

from pydantic import Field, model_validator

from aeris.config import MonitoringRules
from aeris.models.alert import AlertSeverity
from aeris.models.common import (
    AerisModel,
    Id,
    NonEmptyStr,
    ObjectAction,
    ObjectAttributes,
    ObjectType,
    UtcDatetime,
    Visibility,
    Zone,
)
from aeris.models.event import EventTiming, EventType, check_event_shape
from aeris.models.gap import GapReason, check_gap_scope
from aeris.models.observation import ObservationKind

_ATTRIBUTE_NAMES = frozenset(ObjectAttributes.model_fields)


class ExpectedObservation(AerisModel):
    frame_id: Id
    kind: ObservationKind
    object_label: Id | None = None  # links to ExpectedEntity.label
    object_type: ObjectType | None = None
    attributes: ObjectAttributes = Field(default_factory=ObjectAttributes)
    action: ObjectAction | None = None
    visibility: Visibility | None = None
    # Attributes that must stay unknown even though a careless system might guess them.
    unknown_attributes: list[str] = Field(default_factory=list)
    uncertain: bool = False
    note: NonEmptyStr | None = None

    @model_validator(mode="after")
    def _consistent(self) -> Self:
        if self.kind is ObservationKind.EMPTY:
            if (
                self.object_label
                or self.object_type
                or self.action
                or self.visibility
                or self.uncertain
                or self.attributes != ObjectAttributes()
            ):
                raise ValueError("an expected empty observation must not describe an object")
        elif self.object_label is None or self.object_type is None:
            raise ValueError("an expected detection needs object_label and object_type")
        for name in self.unknown_attributes:
            if name not in _ATTRIBUTE_NAMES:
                raise ValueError(f"unknown attribute name: {name}")
            if getattr(self.attributes, name) is not None:
                raise ValueError(f"attribute '{name}' is listed as unknown but has a value")
        return self


class ExpectedEntity(AerisModel):
    label: Id
    object_type: ObjectType
    attributes: ObjectAttributes = Field(default_factory=ObjectAttributes)
    frame_ids: list[Id] = Field(min_length=1)
    # Association is a hypothesis: labels that *might* be the same real object, not asserted.
    possible_same_as: list[Id] = Field(default_factory=list)
    note: NonEmptyStr | None = None


class ExpectedEvent(AerisModel):
    event_ref: Id
    type: EventType
    zone: Zone
    start_time: UtcDatetime
    end_time: UtcDatetime
    timing: EventTiming
    entity_labels: list[Id] = Field(default_factory=list)
    evidence_frame_ids: list[Id] = Field(min_length=1)
    uncertain: bool = False
    note: NonEmptyStr | None = None

    @model_validator(mode="after")
    def _consistent(self) -> Self:
        check_event_shape(
            self.type, self.timing, self.start_time, self.end_time, bool(self.entity_labels)
        )
        return self


class ExpectedGap(AerisModel):
    gap_ref: Id
    zone: Zone | None = None  # None = not attributable to one zone
    start_time: UtcDatetime
    end_time: UtcDatetime
    reason: GapReason
    after_frame_id: Id  # last frame received before the gap
    before_frame_id: Id  # first frame received after the gap
    missing_sequences: list[int] = Field(default_factory=list)
    note: NonEmptyStr | None = None

    @model_validator(mode="after")
    def _consistent(self) -> Self:
        if self.end_time <= self.start_time:
            raise ValueError("a gap must have end_time later than start_time")
        check_gap_scope(self.reason, self.zone, self.missing_sequences)
        return self


class ExpectedAlert(AerisModel):
    alert_ref: Id
    rule_id: Id
    severity: AlertSeverity
    zone: Zone
    trigger_frame_id: Id  # earliest frame at which the rule condition is satisfied
    event_refs: list[Id] = Field(min_length=1)
    entity_labels: list[Id] = Field(default_factory=list)
    note: NonEmptyStr | None = None


class ExpectedNonAlert(AerisModel):
    """Something that must NOT trigger the named rule (false-positive / duplicate guard)."""

    rule_id: Id
    zone: Zone | None = None
    frame_ids: list[Id] = Field(min_length=1)
    reason: NonEmptyStr


class ExpectedIngestionIssues(AerisModel):
    """Input-quality problems deliberately planted in the raw file."""

    duplicate_frame_ids: list[Id] = Field(default_factory=list)
    out_of_order_frame_ids: list[Id] = Field(default_factory=list)  # arrived after a later frame
    missing_sequence_numbers: list[int] = Field(default_factory=list)
    rejected_telemetry_ids: list[Id] = Field(default_factory=list)  # fail validation
    frames_without_telemetry_ref: list[Id] = Field(default_factory=list)
    frames_with_unusable_telemetry_ref: list[Id] = Field(default_factory=list)  # absent/rejected


class GroundTruth(AerisModel):
    scenario_id: Id
    disclaimer: NonEmptyStr  # states that this is simulated, hand-authored evaluation data
    # Parameters the expected answers assume; a test keeps this equal to config/property.json.
    assumptions: MonitoringRules
    expected_observations: list[ExpectedObservation]
    expected_entities: list[ExpectedEntity] = Field(default_factory=list)
    expected_events: list[ExpectedEvent] = Field(default_factory=list)
    expected_gaps: list[ExpectedGap] = Field(default_factory=list)
    expected_alerts: list[ExpectedAlert] = Field(default_factory=list)
    expected_non_alerts: list[ExpectedNonAlert] = Field(default_factory=list)
    ingestion_issues: ExpectedIngestionIssues = Field(default_factory=ExpectedIngestionIssues)
    notes: list[NonEmptyStr] = Field(default_factory=list)
