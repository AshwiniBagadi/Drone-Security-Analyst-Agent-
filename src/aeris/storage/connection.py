"""Database connection, FTS5 detection, transactions and schema versioning.

Nothing here knows about AERIS records; repositories build on top of it.
"""

import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

from aeris.storage.schema import MIGRATIONS, SCHEMA_VERSION


class StorageError(Exception):
    """Base class of every error raised by the storage layer."""


class Fts5UnavailableError(StorageError):
    """The SQLite runtime was built without FTS5, so full-text search cannot work."""


class SchemaVersionError(StorageError):
    """The database was written by a newer schema than this code understands."""


class RunConflictError(StorageError):
    """A run id already exists with different content; nothing was overwritten."""


class IntegrityViolation(StorageError):
    """A record references something that does not exist, or contradicts another record."""


def fts5_available(conn: sqlite3.Connection) -> bool:
    """True if this SQLite runtime can create an FTS5 table (checked, never assumed)."""
    try:
        conn.execute("CREATE VIRTUAL TABLE temp._fts5_probe USING fts5(x)")
        conn.execute("DROP TABLE temp._fts5_probe")
    except sqlite3.OperationalError:
        return False
    return True


def require_fts5(conn: sqlite3.Connection) -> None:
    if not fts5_available(conn):
        raise Fts5UnavailableError(
            f"SQLite {sqlite3.sqlite_version} was built without FTS5; AERIS full-text search "
            "needs it. Use a Python/SQLite build that includes the FTS5 extension."
        )


def open_database(path: str | Path = ":memory:") -> sqlite3.Connection:
    """Open (and create if needed) a database, enforce foreign keys, and bring the schema up to
    date. ``isolation_level=None``: transactions are explicit (see ``transaction``)."""
    conn = sqlite3.connect(str(path), isolation_level=None)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")  # per connection; SQLite defaults to OFF
    try:
        require_fts5(conn)
        initialize(conn)
    except Exception:
        conn.close()
        raise
    return conn


def schema_version(conn: sqlite3.Connection) -> int:
    return int(conn.execute("PRAGMA user_version").fetchone()[0])


def initialize(conn: sqlite3.Connection) -> int:
    """Apply pending migrations in order (each in its own transaction); return the version.

    The version lives in SQLite's ``user_version``. A database from a *newer* schema is refused
    rather than guessed at.
    """
    current = schema_version(conn)
    if current > SCHEMA_VERSION:
        raise SchemaVersionError(
            f"database schema v{current} is newer than this code (v{SCHEMA_VERSION})"
        )
    for version in sorted(v for v in MIGRATIONS if v > current):
        with transaction(conn):
            for statement in _split(MIGRATIONS[version]):
                conn.execute(statement)
            conn.execute(f"PRAGMA user_version = {int(version)}")
    return schema_version(conn)


def _split(script: str) -> Iterator[str]:
    """Split a script into complete statements (sqlite3.complete_statement handles triggers)."""
    buffer = ""
    for line in script.splitlines(keepends=True):
        buffer += line
        if sqlite3.complete_statement(buffer):
            if buffer.strip():
                yield buffer.strip()
            buffer = ""
    if buffer.strip():
        yield buffer.strip()


@contextmanager
def transaction(conn: sqlite3.Connection) -> Iterator[sqlite3.Connection]:
    """All-or-nothing block. Nested use becomes a savepoint, so a failing inner block rolls back
    only itself while the outer one decides whether to continue."""
    if conn.in_transaction:
        name = f"sp_{id(object())}"
        conn.execute(f"SAVEPOINT {name}")
        try:
            yield conn
        except BaseException:
            conn.execute(f"ROLLBACK TO {name}")
            conn.execute(f"RELEASE {name}")
            raise
        conn.execute(f"RELEASE {name}")
        return
    conn.execute("BEGIN IMMEDIATE")
    try:
        yield conn
        violations = conn.execute("PRAGMA foreign_key_check").fetchall()
        if violations:
            raise IntegrityViolation(f"{len(violations)} foreign-key violation(s) at commit")
    except BaseException:
        conn.execute("ROLLBACK")
        raise
    conn.execute("COMMIT")
