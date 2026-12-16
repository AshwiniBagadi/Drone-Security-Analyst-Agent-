"""Repository classes: one per aggregate, each with explicit save/load methods.

They share one connection and never open transactions of their own for multi-record writes:
``AerisDatabase.save_run`` wraps the whole write flow in a single transaction.
"""

import hashlib
import sqlite3
from typing import Literal

from aeris.alerts.models import AlertRecord, AlertReport, SuppressedAlert
from aeris.ingestion.models import DetectedGap, IngestedFrame, IngestionReport, TelemetryLink
from aeris.models.entity import Entity
from aeris.models.event import Event
from aeris.models.observation import Observation
from aeris.models.telemetry import TelemetrySample
from aeris.perception.pipeline import PerceptionReport
from aeris.reasoning.models import (
    CandidateEvent,
    EventEvidence,
    LoiteringFinding,
    ReasoningReport,
    RestrictedZoneFinding,
    ZoneTimeline,
)
from aeris.storage import readers, writers
from aeris.storage.codec import jdump
from aeris.storage.connection import IntegrityViolation, transaction
from aeris.storage.readers import Where
from aeris.storage.schema import SCHEMA_VERSION


def fingerprint(*parts: object) -> str:
    """SHA-256 over canonical JSON of the pipeline outputs: same output -> same fingerprint."""
    payload = [None if p is None else p.model_dump(mode="json") for p in parts]  # type: ignore[attr-defined]
    return hashlib.sha256(jdump(payload).encode("utf-8")).hexdigest()


class RunRepository:
    def __init__(self, conn: sqlite3.Connection) -> None:
        self.conn = conn

    def get(self, run_id: str) -> sqlite3.Row | None:
        return self.conn.execute("SELECT * FROM runs WHERE run_id = ?", (run_id,)).fetchone()

    def list_ids(self) -> list[str]:
        return [r[0] for r in self.conn.execute("SELECT run_id FROM runs ORDER BY run_id")]

    def create(self, run_id: str, label: str | None, content_hash: str) -> None:
        writers.insert(
            self.conn,
            "runs",
            {
                "run_id": run_id,
                "label": label,
                "content_hash": content_hash,
                "schema_version": SCHEMA_VERSION,
            },
        )

    def delete(self, run_id: str) -> None:
        """Remove a run and everything that belongs to it (ON DELETE CASCADE)."""
        self.conn.execute("DELETE FROM runs WHERE run_id = ?", (run_id,))

    def counts(self, run_id: str) -> dict[str, int]:
        tables = ("frames", "telemetry", "observations", "entities", "events", "candidate_events")
        tables += ("monitoring_gaps", "loitering_findings", "restricted_zone_findings", "alerts")
        tables += ("suppressed_alerts",)
        return {
            t: self.conn.execute(
                f"SELECT COUNT(*) FROM {t} WHERE run_id = ?", (run_id,)
            ).fetchone()[0]
            for t in tables
        }


class IngestionRepository:
    def __init__(self, conn: sqlite3.Connection) -> None:
        self.conn = conn

    def save(
        self, run_id: str, report: IngestionReport, perception: PerceptionReport | None
    ) -> None:
        writers.save_ingestion(self.conn, run_id, report, perception)

    def frames(self, run_id: str) -> list[IngestedFrame]:
        w = Where().eq("run_id", run_id)
        return [x.item for x in readers.select_frames(self.conn, w)]

    def telemetry(self, run_id: str) -> list[TelemetrySample]:
        w = Where().eq("run_id", run_id)
        return [x.item for x in readers.select_telemetry(self.conn, w)]

    def telemetry_links(self, run_id: str) -> list[TelemetryLink]:
        """Which sample each frame was linked to at ingestion, or why none was."""
        w = Where().eq("run_id", run_id)
        return [x.item for x in readers.select_telemetry_links(self.conn, w)]

    def gaps(self, run_id: str) -> list[DetectedGap]:
        w = Where().eq("run_id", run_id)
        return [x.item for x in readers.select_gaps(self.conn, w)]


class ReasoningRepository:
    def __init__(self, conn: sqlite3.Connection) -> None:
        self.conn = conn

    def save(self, run_id: str, report: ReasoningReport) -> None:
        writers.save_reasoning(self.conn, run_id, report)

    def _w(self, run_id: str) -> Where:
        return Where().eq("run_id", run_id)

    def entities(self, run_id: str) -> list[Entity]:
        return [x.item for x in readers.select_entities(self.conn, self._w(run_id))]

    def observations(self, run_id: str) -> list[Observation]:
        return [x.item for x in readers.select_observations(self.conn, self._w(run_id))]

    def events(self, run_id: str) -> list[Event]:
        return [x.item for x in readers.select_events(self.conn, self._w(run_id))]

    def event_evidence(self, run_id: str, event_id: str) -> EventEvidence | None:
        return readers.select_event_evidence(self.conn, run_id, event_id)

    def candidate_events(self, run_id: str) -> list[CandidateEvent]:
        return [x.item for x in readers.select_candidates(self.conn, self._w(run_id))]

    def timelines(self, run_id: str) -> list[ZoneTimeline]:
        return [x.item for x in readers.select_timelines(self.conn, self._w(run_id))]

    def loitering_findings(self, run_id: str) -> list[LoiteringFinding]:
        return [x.item for x in readers.select_loitering_findings(self.conn, self._w(run_id))]

    def restricted_zone_findings(self, run_id: str) -> list[RestrictedZoneFinding]:
        return [x.item for x in readers.select_restricted_findings(self.conn, self._w(run_id))]


class AlertRepository:
    def __init__(self, conn: sqlite3.Connection) -> None:
        self.conn = conn

    def save(self, run_id: str, report: AlertReport) -> None:
        writers.save_alerts(self.conn, run_id, report)

    def alerts(self, run_id: str) -> list[AlertRecord]:
        w = Where().eq("run_id", run_id)
        return [x.item for x in readers.select_alerts(self.conn, w)]

    def suppressed(self, run_id: str) -> list[SuppressedAlert]:
        w = Where().eq("run_id", run_id)
        return [x.item for x in readers.select_suppressed(self.conn, w)]

    def update_lifecycle(self, run_id: str, record: AlertRecord) -> None:
        """Persist an acknowledge/resolve result (the record returned by ``aeris.alerts``)."""
        with transaction(self.conn):
            writers.update_alert_lifecycle(self.conn, run_id, record)


def check_consistency(reasoning: ReasoningReport, alerts: AlertReport) -> None:
    """The alert report must have been produced from this reasoning report."""
    same_events = [e.event_id for e in alerts.confirmed_events] == [
        e.event_id for e in reasoning.events
    ]
    same_cands = [c.candidate_id for c in alerts.candidate_events] == [
        c.candidate_id for c in reasoning.candidate_events
    ]
    if not (same_events and same_cands):
        raise IntegrityViolation("the alert report does not belong to this reasoning report")


SaveStatus = Literal["created", "unchanged", "replaced"]
