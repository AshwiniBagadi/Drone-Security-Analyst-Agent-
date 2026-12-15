"""``AerisDatabase``: the single entry point for saving pipeline runs and reading them back."""

import sqlite3
from pathlib import Path
from typing import NamedTuple

from aeris.alerts.models import AlertRecord, AlertReport
from aeris.ingestion.models import IngestionReport
from aeris.perception.pipeline import PerceptionReport
from aeris.reasoning.models import ReasoningReport
from aeris.storage.connection import RunConflictError, open_database, transaction
from aeris.storage.repositories import (
    AlertRepository,
    IngestionRepository,
    ReasoningRepository,
    RunRepository,
    SaveStatus,
    check_consistency,
    fingerprint,
)


class SaveResult(NamedTuple):
    run_id: str
    status: SaveStatus
    counts: dict[str, int]


class AerisDatabase:
    """Owns the connection and the repositories. Use ``queries.HistoryQueries(db.conn)`` to read."""

    def __init__(self, path: str | Path = ":memory:") -> None:
        self.conn: sqlite3.Connection = open_database(path)
        self.runs = RunRepository(self.conn)
        self.ingestion = IngestionRepository(self.conn)
        self.reasoning = ReasoningRepository(self.conn)
        self.alerts = AlertRepository(self.conn)

    def close(self) -> None:
        self.conn.close()

    def __enter__(self) -> "AerisDatabase":
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()

    def save_run(
        self,
        run_id: str,
        ingestion: IngestionReport,
        reasoning: ReasoningReport,
        alerts: AlertReport,
        perception: PerceptionReport | None = None,
        *,
        label: str | None = None,
        replace: bool = False,
    ) -> SaveResult:
        """Persist one pipeline result atomically.

        - First save: everything is written in ONE transaction (any failure rolls all back).
        - Same ``run_id`` and identical content: nothing is written (idempotent), so alert
          lifecycle changes made since are never overwritten by re-persisting the fresh output.
        - Same ``run_id`` and different content: ``RunConflictError`` unless ``replace=True``,
          which deletes the old run (including its alert history) and writes the new one.
        """
        if not run_id.strip():
            raise ValueError("run_id must not be empty")
        check_consistency(reasoning, alerts)
        digest = fingerprint(ingestion, reasoning, alerts, perception)
        with transaction(self.conn):
            existing = self.runs.get(run_id)
            status: SaveStatus = "created"
            if existing is not None:
                if existing["content_hash"] == digest:
                    return SaveResult(run_id, "unchanged", self.runs.counts(run_id))
                if not replace:
                    raise RunConflictError(
                        f"run '{run_id}' already exists with different content; "
                        "pass replace=True to overwrite it explicitly"
                    )
                self.runs.delete(run_id)
                status = "replaced"
            self.runs.create(run_id, label, digest)
            self.ingestion.save(run_id, ingestion, perception)
            self.reasoning.save(run_id, reasoning)
            self.alerts.save(run_id, alerts)
            return SaveResult(run_id, status, self.runs.counts(run_id))

    def update_alert(self, run_id: str, record: AlertRecord) -> None:
        self.alerts.update_lifecycle(run_id, record)

    def delete_run(self, run_id: str) -> None:
        with transaction(self.conn):
            self.runs.delete(run_id)
