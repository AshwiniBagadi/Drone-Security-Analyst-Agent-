"""Stage 4 - Persistent storage (SQLite + FTS5) and historical queries.

``AerisDatabase`` saves a pipeline run (ingestion + reasoning + alerts) atomically and
idempotently; ``HistoryQueries`` answers time/zone/object/entity/alert/full-text questions.
SQLite is the source of truth for history; nothing here runs reasoning or alert rules, and no
LLM is involved.
"""

from aeris.storage.codec import InRun
from aeris.storage.connection import (
    Fts5UnavailableError,
    IntegrityViolation,
    RunConflictError,
    SchemaVersionError,
    StorageError,
    fts5_available,
    open_database,
    transaction,
)
from aeris.storage.database import AerisDatabase, SaveResult
from aeris.storage.queries import HistoryQueries
from aeris.storage.schema import SCHEMA_VERSION

__all__ = [
    "SCHEMA_VERSION",
    "AerisDatabase",
    "Fts5UnavailableError",
    "HistoryQueries",
    "InRun",
    "IntegrityViolation",
    "RunConflictError",
    "SaveResult",
    "SchemaVersionError",
    "StorageError",
    "fts5_available",
    "open_database",
    "transaction",
]
