"""Stage 1 - Ingestion and validation.

Turns raw frames and telemetry into an ``IngestionReport``: validated, de-duplicated,
chronologically ordered frames; duplicate / conflict / late / rejected evidence; telemetry
links; and monitoring gaps. It does no perception, tracking, event inference or alerting.

Modules: ``validation`` (raw dict -> models, rejects), ``dedup`` (duplicates & conflicts),
``ordering`` (sort key, lateness), ``frames`` (frame stage), ``telemetry`` (telemetry stage and
linking), ``gaps`` (zone and sequence gaps, coverage), ``models`` (result types), ``pipeline``
(entry points ``ingest`` / ``ingest_raw``).
"""

from aeris.ingestion.models import (
    ConflictRecord,
    DetectedGap,
    DuplicateRecord,
    IngestedFrame,
    IngestionIssue,
    IngestionReport,
    IssueCode,
    LateRecord,
    LinkMethod,
    LinkReason,
    TelemetryLink,
    ZoneCoverage,
)
from aeris.ingestion.pipeline import ingest, ingest_raw
from aeris.ingestion.validation import RejectedRecord

__all__ = [
    "ConflictRecord",
    "DetectedGap",
    "DuplicateRecord",
    "IngestedFrame",
    "IngestionIssue",
    "IngestionReport",
    "IssueCode",
    "LateRecord",
    "LinkMethod",
    "LinkReason",
    "RejectedRecord",
    "TelemetryLink",
    "ZoneCoverage",
    "ingest",
    "ingest_raw",
]
