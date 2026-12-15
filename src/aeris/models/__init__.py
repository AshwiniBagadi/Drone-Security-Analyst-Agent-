"""Core AERIS data models (Pydantic v2). Data definitions and validation only."""

from aeris.models.alert import Alert, AlertSeverity
from aeris.models.common import (
    AerisModel,
    ObjectAction,
    ObjectAttributes,
    ObjectType,
    UtcDatetime,
    Visibility,
    Zone,
)
from aeris.models.entity import Entity
from aeris.models.event import Event, EventTiming, EventType
from aeris.models.frame import Frame
from aeris.models.gap import GapReason, MonitoringGap
from aeris.models.observation import Observation, ObservationKind
from aeris.models.telemetry import TelemetrySample

__all__ = [
    "AerisModel",
    "Alert",
    "AlertSeverity",
    "Entity",
    "Event",
    "EventTiming",
    "EventType",
    "Frame",
    "GapReason",
    "MonitoringGap",
    "ObjectAction",
    "ObjectAttributes",
    "ObjectType",
    "Observation",
    "ObservationKind",
    "TelemetrySample",
    "UtcDatetime",
    "Visibility",
    "Zone",
]
