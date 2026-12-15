"""Property and monitoring configuration (data only; no rule evaluation lives here).

One place for every tunable number the future rules will read. The annotation files record the
same block as the parameters their expected alerts/gaps assume, and a test keeps the two equal.
"""

import json
from pathlib import Path
from typing import Self
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from pydantic import Field, field_validator, model_validator

from aeris.models.alert import AlertSeverity
from aeris.models.common import AerisModel, Confidence, Id, NonEmptyStr, ObjectType, Zone


class LoiteringRule(AerisModel):
    """Loitering = continuous presence of an applicable object in a zone for a long enough time.

    Duration is measured first sighting -> last sighting of one *continuous run* (never
    extrapolated beyond the samples). Consecutive sightings further apart than
    ``max_sighting_spacing_s`` do not prove continuous presence: they start a new run.
    Duration >= ``threshold_s`` (inclusive) triggers; one alert per run.
    """

    zones: list[Zone]
    object_types: list[ObjectType]
    threshold_s: int = Field(gt=0)
    max_sighting_spacing_s: int = Field(gt=0)

    @model_validator(mode="after")
    def _spacing_below_threshold(self) -> Self:
        if self.max_sighting_spacing_s >= self.threshold_s:
            raise ValueError("max_sighting_spacing_s must be smaller than threshold_s")
        return self


class RestrictedZoneRule(AerisModel):
    """Any applicable object entering a restricted zone raises an alert.

    Demonstration rule: restricted zone = warehouse; applicable = people and vehicles (not
    ``unknown``); detections scored below ``min_confidence`` do not raise a definitive alert; an
    unscored detection (confidence ``None``) is not treated as uncertain. No exceptions are
    configured (no allow-lists, schedules or authorised-entity lists).
    """

    zones: list[Zone]
    object_types: list[ObjectType]
    min_confidence: Confidence


class MonitoringRules(AerisModel):
    """Rule parameters read by the gap detector and alert rules."""

    # A zone is expected to be seen at least this often ...
    expected_frame_interval_s: int = Field(gt=0)
    # ... plus this much tolerance, so small delays are not reported as outages.
    gap_grace_period_s: int = Field(ge=0)
    uncertain_confidence_below: Confidence
    loitering: LoiteringRule
    restricted_zone: RestrictedZoneRule

    @property
    def gap_limit_s(self) -> int:
        """Silence strictly longer than this in one zone is a monitoring gap."""
        return self.expected_frame_interval_s + self.gap_grace_period_s


class IngestionSettings(AerisModel):
    """Tunables of the ingestion stage (see ``aeris.ingestion``)."""

    # A telemetry sample may be linked to a frame only if their timestamps differ by at most this
    # many seconds (inclusive). 0 = exact timestamp match only.
    telemetry_match_tolerance_s: int = Field(default=5, ge=0)


class ReasoningSettings(AerisModel):
    """Tunables of the reasoning stage (see ``aeris.reasoning``)."""

    # Two sightings further apart than this are never associated, whatever their attributes.
    max_association_gap_s: int = Field(default=1800, gt=0)
    # Sightings with NO shared attribute evidence (e.g. two attribute-less people) are associated
    # only if they are in the same zone and at most this far apart, with no empty frame between.
    continuity_gap_s: int = Field(default=180, gt=0)

    @model_validator(mode="after")
    def _ordered(self) -> Self:
        if self.continuity_gap_s > self.max_association_gap_s:
            raise ValueError("continuity_gap_s must not exceed max_association_gap_s")
        return self


ALERT_RULE_IDS = ("loitering", "restricted_zone_entry", "restricted_zone_presence")


class AlertSettings(AerisModel):
    """Tunables of the alert engine (see ``aeris.alerts``). Thresholds are NOT repeated here:
    loitering and restricted-zone parameters stay in ``monitoring``."""

    # Initial, deliberately simple policy: one configured severity per rule. Not a risk score.
    severity: dict[str, AlertSeverity] = Field(
        default_factory=lambda: {
            "loitering": AlertSeverity.MEDIUM,
            "restricted_zone_entry": AlertSeverity.HIGH,
            "restricted_zone_presence": AlertSeverity.HIGH,
        }
    )
    # A repeated finding for the same incident (same rule, zone and entity) within this many
    # seconds of the incident's last evidence, with no confirmed end in between, is a duplicate.
    cooldown_s: int = Field(default=1800, gt=0)
    # Restricted-zone presence that is certain but whose entity association is ambiguous: still a
    # definitive, manual-review-required alert, one notch below an identified entity.
    ambiguous_identity_severity: AlertSeverity = AlertSeverity.MEDIUM

    @model_validator(mode="after")
    def _every_rule_has_a_severity(self) -> Self:
        if set(self.severity) != set(ALERT_RULE_IDS):
            raise ValueError(f"severity must define exactly the rules {list(ALERT_RULE_IDS)}")
        return self


class PropertyConfig(AerisModel):
    property_id: Id
    name: NonEmptyStr
    timezone: NonEmptyStr  # IANA name, e.g. "Asia/Kolkata"; for display/local rules only
    monitoring: MonitoringRules
    ingestion: IngestionSettings = Field(default_factory=IngestionSettings)
    reasoning: ReasoningSettings = Field(default_factory=ReasoningSettings)
    alerts: AlertSettings = Field(default_factory=AlertSettings)

    @field_validator("timezone")
    @classmethod
    def _known_timezone(cls, value: str) -> str:
        try:
            ZoneInfo(value)
        except (ZoneInfoNotFoundError, ValueError) as exc:
            raise ValueError(f"unknown IANA timezone: {value}") from exc
        return value


def load_config(path: Path) -> PropertyConfig:
    return PropertyConfig.model_validate(json.loads(Path(path).read_text(encoding="utf-8")))
