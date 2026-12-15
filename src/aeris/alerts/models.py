"""Result types of the alert stage.

The existing ``Alert`` model (rule id, severity, timestamp, zone, message, event/gap/entity ids)
is reused unchanged. ``AlertRecord`` wraps it with what the prototype additionally needs for
traceability and lifecycle: status, incident identity, finding reference, evidence ids, reason.
Nothing here is delivered anywhere; records only exist in memory.
"""

from enum import StrEnum
from typing import Self

from pydantic import Field, model_validator

from aeris.models.alert import Alert
from aeris.models.common import AerisModel, Id, UtcDatetime, Zone
from aeris.models.event import Event
from aeris.reasoning.models import CandidateEvent, LoiteringFinding, RestrictedZoneFinding


class AlertStatus(StrEnum):
    NEW = "new"
    ACKNOWLEDGED = "acknowledged"
    RESOLVED = "resolved"


class StatusChange(AerisModel):
    status: AlertStatus
    at: UtcDatetime
    note: str


class AlertRecord(AerisModel):
    alert: Alert
    status: AlertStatus = AlertStatus.NEW
    incident_id: Id
    incident_key: str  # "<rule>|<zone>|<entity>": what makes two findings the same incident
    finding_id: Id  # the reasoning finding that triggered it
    trigger_frame_id: Id
    trigger_observation_id: Id
    first_occurrence: UtcDatetime
    last_occurrence: UtcDatetime  # latest evidence merged into this incident
    occurrence_count: int = Field(ge=1)  # findings merged into it (1 = just the trigger)
    repeat_finding_ids: list[Id] = Field(default_factory=list)  # suppressed duplicates
    observation_ids: list[Id] = Field(min_length=1)
    frame_ids: list[Id] = Field(min_length=1)
    reason: str  # why the rule fired
    new_incident_because: str  # first occurrence / previous incident ended / cooldown elapsed
    severity_rationale: str
    # Event certainty and identity certainty are separate: every alert rests on a confirmed event,
    # but identity may still be unconfirmed (ambiguous association). Then no entity is assigned,
    # the compatible hypotheses are kept unmerged, and manual review is required.
    identity_confirmed: bool = True
    requires_manual_review: bool = False
    review_reason: str | None = None
    compatible_entity_ids: list[Id] = Field(default_factory=list)
    ambiguity_candidate_ids: list[Id] = Field(default_factory=list)  # CAND ids; context only
    evidence_caveats: list[str] = Field(default_factory=list)
    condition_ended_event_id: Id | None = None  # confirmed exit that ended the condition
    condition_ended_at: UtcDatetime | None = None
    history: list[StatusChange] = Field(min_length=1)

    @model_validator(mode="after")
    def _consistent(self) -> Self:
        if self.history[-1].status is not self.status:
            raise ValueError("status must equal the last history entry")
        if self.last_occurrence < self.first_occurrence:
            raise ValueError("last_occurrence precedes first_occurrence")
        if not self.identity_confirmed:
            if not (self.requires_manual_review and self.review_reason):
                raise ValueError("an unconfirmed identity requires manual review and a reason")
            if self.alert.entity_ids:
                raise ValueError("an unconfirmed identity must not carry an entity id")
        elif self.requires_manual_review or self.compatible_entity_ids:
            raise ValueError("a confirmed identity carries no review requirement or ambiguity")
        return self


class SuppressionReason(StrEnum):
    NOT_QUALIFYING = "not_qualifying"  # reasoning marked the finding as not meeting the rule
    BELOW_THRESHOLD = "below_threshold"
    ZONE_NOT_CONFIGURED = "zone_not_configured"
    OBJECT_TYPE_NOT_APPLICABLE = "object_type_not_applicable"
    LOW_CONFIDENCE = "low_confidence"
    MISSING_EVIDENCE = "missing_evidence"
    DUPLICATE_INCIDENT = "duplicate_incident"  # repeated evidence of an ongoing incident


class SuppressedAlert(AerisModel):
    """A finding that did not become an alert, and exactly why. Nothing is dropped silently."""

    finding_id: Id
    rule_id: Id
    zone: Zone
    frame_id: Id
    time: UtcDatetime
    reason: SuppressionReason
    detail: str
    duplicate_of_alert_id: Id | None = None
    incident_id: Id | None = None


class AlertSummary(AerisModel):
    alerts: int
    by_rule: dict[str, int]
    by_severity: dict[str, int]
    review_required: int
    suppressed: int
    suppressed_by_reason: dict[str, int]
    candidate_events_preserved: int  # carried through; none of them can raise an alert


class AlertReport(AerisModel):
    summary: AlertSummary
    alerts: list[AlertRecord]
    suppressed: list[SuppressedAlert]
    confirmed_events: list[Event]
    candidate_events: list[CandidateEvent]
    loitering_findings: list[LoiteringFinding]
    restricted_zone_findings: list[RestrictedZoneFinding]

    @model_validator(mode="after")
    def _alerts_rest_on_confirmed_events_only(self) -> Self:
        confirmed = {e.event_id for e in self.confirmed_events}
        candidates = {c.candidate_id for c in self.candidate_events}
        for a in self.alerts:
            ids = set(a.alert.event_ids)
            if not ids or not ids <= confirmed or ids & candidates:
                raise ValueError(f"{a.alert.alert_id} must reference confirmed events only")
        return self

    def alert(self, alert_id: str) -> AlertRecord:
        return next(a for a in self.alerts if a.alert.alert_id == alert_id)
