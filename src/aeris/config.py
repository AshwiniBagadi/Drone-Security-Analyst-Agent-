"""Property and monitoring configuration (data only; no rule evaluation lives here).

One place for every tunable number the future rules will read. The annotation files record the
same block as the parameters their expected alerts/gaps assume, and a test keeps the two equal.
"""

import json
from pathlib import Path
from typing import Self
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from pydantic import Field, field_validator, model_validator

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


class PropertyConfig(AerisModel):
    property_id: Id
    name: NonEmptyStr
    timezone: NonEmptyStr  # IANA name, e.g. "Asia/Kolkata"; for display/local rules only
    monitoring: MonitoringRules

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
