"""Put the simulated scenarios into the database, idempotently and without ever replacing."""

import logging
import sqlite3
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Literal

from aeris.app.pipeline import run_pipeline
from aeris.app.scenarios import SCENARIOS, Scenario
from aeris.app.settings import AppSettings
from aeris.config import PropertyConfig
from aeris.datasets.loader import load_raw_scenario
from aeris.storage import AerisDatabase, RunConflictError, StorageError

log = logging.getLogger(__name__)


@dataclass(frozen=True)
class SeedResult:
    run_id: str
    status: Literal["created", "unchanged", "conflict", "error"]
    message: str = ""

    @property
    def ok(self) -> bool:
        return self.status in ("created", "unchanged")


def seed_scenarios(
    db: AerisDatabase,
    settings: AppSettings,
    config: PropertyConfig,
    scenarios: Sequence[Scenario] = SCENARIOS,
) -> list[SeedResult]:
    """Run each scenario through the pipeline and save it under its own run id.

    ``replace`` is never passed: an existing run with different content is reported as a
    conflict and left exactly as it is, including its alert history.
    """
    results = []
    for s in scenarios:
        try:
            raw = load_raw_scenario(settings.data_dir / f"{s.run_id}.json")
            p = run_pipeline(raw.frames, raw.telemetry, config, raw.rejected)
            saved = db.save_run(
                s.run_id, p.ingestion, p.reasoning, p.alerts, p.perception, label=s.title
            )
            results.append(SeedResult(s.run_id, saved.status))  # never "replaced"
        except RunConflictError:
            results.append(
                SeedResult(
                    s.run_id,
                    "conflict",
                    "The stored run differs from what the current code and data produce. It was "
                    "kept unchanged, including alert history. To rebuild, point AERIS_DB_PATH "
                    "at a new database file.",
                )
            )
        except (OSError, ValueError, StorageError, sqlite3.Error) as exc:
            log.warning("seeding %s failed: %s", s.run_id, type(exc).__name__)
            results.append(
                SeedResult(
                    s.run_id, "error", f"Could not load this scenario ({type(exc).__name__})."
                )
            )
    return results
