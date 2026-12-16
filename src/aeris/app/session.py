"""One database connection per unit of work.

SQLite connections cannot cross threads and Streamlit reruns may use different threads, so the
dashboard opens a session, reads or writes, and closes it. Never cache the object.

In demo mode the connection is made read-only by SQLite itself (``PRAGMA query_only``), so no
code path reached from the UI can write, whatever widget or session state asked for it. Only
start-up seeding asks for a writable session.
"""

from collections.abc import Iterator
from contextlib import contextmanager

from aeris.app.settings import AppSettings
from aeris.storage import AerisDatabase


@contextmanager
def database_session(settings: AppSettings, *, seeding: bool = False) -> Iterator[AerisDatabase]:
    settings.db_path.parent.mkdir(parents=True, exist_ok=True)
    db = AerisDatabase(settings.db_path)
    try:
        if settings.demo_mode and not seeding:
            db.conn.execute("PRAGMA query_only = ON")  # after any schema migration
        yield db
    finally:
        db.close()


def is_read_only(db: AerisDatabase) -> bool:
    return bool(db.conn.execute("PRAGMA query_only").fetchone()[0])
