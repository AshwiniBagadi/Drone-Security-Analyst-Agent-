"""Start-up preparation for a deployment:  python -m aeris.app.prepare

Creates the database and seeds the simulated scenarios once, before the web server starts, so
visitors do not race to do it. Existing runs are never replaced. Exit code 1 means the app would
not work (bad configuration, unusable database or unreadable scenario files).
"""

import sqlite3
import sys
from collections.abc import Mapping
from pathlib import Path

from aeris.app.seeding import seed_scenarios
from aeris.app.session import database_session
from aeris.app.settings import AppSettings
from aeris.config import load_config
from aeris.storage import StorageError


def main(env: Mapping[str, str] | None = None, base_dir: Path | None = None) -> int:
    settings = AppSettings.from_env(env, base_dir=base_dir)
    try:
        config = load_config(settings.config_path)
        with database_session(settings, seeding=True) as db:
            results = seed_scenarios(db, settings, config)
    except (OSError, ValueError, StorageError, sqlite3.Error) as exc:
        print(f"AERIS preparation failed ({type(exc).__name__}).", file=sys.stderr)
        return 1
    for r in results:
        print(f"{r.run_id}: {r.status}" + (f" - {r.message}" if r.message else ""))
    print(f"Demo mode: {'on (read-only, mock only)' if settings.demo_mode else 'off'}")
    return 1 if any(r.status == "error" for r in results) else 0


if __name__ == "__main__":
    raise SystemExit(main())
