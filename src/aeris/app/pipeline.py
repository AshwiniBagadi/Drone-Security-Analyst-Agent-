"""The production composition of the existing stages: ingest -> perceive -> reason -> alert."""

from collections.abc import Sequence
from typing import NamedTuple

from aeris.alerts import AlertReport, generate_alerts
from aeris.config import PropertyConfig
from aeris.ingestion import IngestionReport, ingest
from aeris.ingestion.validation import RejectedRecord
from aeris.models.frame import Frame
from aeris.models.telemetry import TelemetrySample
from aeris.perception import MockPerceiver, Perceiver, PerceptionReport, perceive_report
from aeris.reasoning import ReasoningReport, reason


class PipelineResult(NamedTuple):
    ingestion: IngestionReport
    perception: PerceptionReport
    reasoning: ReasoningReport
    alerts: AlertReport


def run_pipeline(
    frames: Sequence[Frame],
    telemetry: Sequence[TelemetrySample],
    config: PropertyConfig,
    rejected: Sequence[RejectedRecord] = (),
    perceiver: Perceiver | None = None,
) -> PipelineResult:
    """Run one batch through the existing stages. The default perceiver is the offline mock."""
    ingestion = ingest(frames, telemetry, config, rejected)
    perception = perceive_report(ingestion, perceiver or MockPerceiver())
    reasoning = reason(ingestion, perception, config)
    return PipelineResult(ingestion, perception, reasoning, generate_alerts(reasoning, config))
