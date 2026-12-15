"""Perception interface and result types (stage 2).

A ``Perceiver`` turns ONE received frame into observations. The mock implementation is rule-based;
a future LLM-backed perceiver must implement the same protocol and return the same types, with its
output validated against these models. Perception never tracks entities, infers events or alerts.

Per-frame outcome (``PerceptionStatus``) keeps three situations apart:
- ``EMPTY``        - the text explicitly says nothing relevant is there (positive evidence).
- ``DETECTIONS``   - one or more objects were described.
- ``INCONCLUSIVE`` - the text neither describes an object nor states emptiness. This is NOT an
                     empty observation: nothing is concluded and no ``Observation`` is produced.
"""

from enum import StrEnum
from typing import Protocol

from pydantic import Field

from aeris.models.common import AerisModel, Id
from aeris.models.frame import Frame
from aeris.models.observation import Observation


class PerceptionStatus(StrEnum):
    EMPTY = "empty"
    DETECTIONS = "detections"
    INCONCLUSIVE = "inconclusive"


class WarningCode(StrEnum):
    HEDGED = "hedged"  # wording expresses doubt; confidence lowered
    COUNT_UNKNOWN = "count_unknown"  # plural without a number; one observation emitted
    UNSUPPORTED_OBJECT = "unsupported_object"  # recognised as an object, type not in ObjectType
    UNIDENTIFIED_OBJECT = "unidentified_object"  # "something" with no usable type
    AMBIGUOUS_ACTION = "ambiguous_action"  # conflicting action cues; action left unknown
    NEGATED_ACTION = "negated_action"  # action cue is negated ("not moving"); left unknown
    NO_CONCLUSION = "no_conclusion"  # nothing recognised; frame is inconclusive


class PerceptionWarning(AerisModel):
    code: WarningCode
    message: str


class FramePerception(AerisModel):
    frame_id: Id
    status: PerceptionStatus
    observations: list[Observation] = Field(default_factory=list)
    warnings: list[PerceptionWarning] = Field(default_factory=list)


class Perceiver(Protocol):
    """One implementation per backend (mock now; LLM-backed later)."""

    name: str

    def perceive(self, frame: Frame) -> FramePerception: ...
