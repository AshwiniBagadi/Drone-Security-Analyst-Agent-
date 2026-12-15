"""Stage 3 - Context and temporal reasoning.

``reason(ingestion_report, perception_report, config)`` returns a ``ReasoningReport``:
entity hypotheses (with traceable association decisions), per-zone state timelines, visits,
inferred (confirmed) events with evidence trails, separate *candidate* events for uncertain
evidence, and loitering / restricted-zone *findings*. It never
generates alerts, persists data or calls an LLM.
"""

from aeris.reasoning.models import (
    AssociationDecision,
    AssociationOutcome,
    CandidateEvent,
    CandidateType,
    EventEvidence,
    LoiteringFinding,
    ReasoningReport,
    RestrictedZoneFinding,
    UncertaintyReason,
    Visit,
    ZoneStateKind,
    ZoneTimeline,
)
from aeris.reasoning.pipeline import reason

__all__ = [
    "AssociationDecision",
    "AssociationOutcome",
    "CandidateEvent",
    "CandidateType",
    "EventEvidence",
    "LoiteringFinding",
    "ReasoningReport",
    "RestrictedZoneFinding",
    "UncertaintyReason",
    "Visit",
    "ZoneStateKind",
    "ZoneTimeline",
    "reason",
]
