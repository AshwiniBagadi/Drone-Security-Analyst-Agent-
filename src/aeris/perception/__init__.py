"""Stage 2 - Perception: frame text -> structured observations.

``MockPerceiver`` is the deterministic, offline implementation. ``Perceiver`` is the interface a
future LLM-backed implementation must satisfy. No tracking, event inference or alerting here.
"""

from aeris.perception.base import (
    FramePerception,
    Perceiver,
    PerceptionStatus,
    PerceptionWarning,
    WarningCode,
)
from aeris.perception.mock import MockPerceiver
from aeris.perception.pipeline import PerceptionReport, PerceptionSummary, perceive_report

__all__ = [
    "FramePerception",
    "MockPerceiver",
    "PerceptionReport",
    "PerceptionStatus",
    "PerceptionSummary",
    "PerceptionWarning",
    "Perceiver",
    "WarningCode",
    "perceive_report",
]
