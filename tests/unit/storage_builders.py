"""Builders for storage tests: synthetic frames or a scenario -> full pipeline -> database."""

from pathlib import Path
from typing import NamedTuple

from aeris.alerts import AlertReport, generate_alerts
from aeris.config import load_config
from aeris.datasets.loader import load_raw_scenario
from aeris.ingestion import IngestionReport, ingest
from aeris.perception import MockPerceiver, PerceptionReport, perceive_report
from aeris.reasoning import ReasoningReport, reason
from aeris.storage import AerisDatabase, HistoryQueries
from tests.unit.ingestion_builders import config
from tests.unit.reasoning_builders import EMPTY, f, run

ROOT = Path(__file__).resolve().parents[2]
CFG = config()
REAL_CFG = load_config(ROOT / "config" / "property.json")
BLUE = "A blue SUV is parked here."
WALK = "A person is walking inside."
MAYBE = "Something that may be a person is visible inside."
__all__ = ["BLUE", "EMPTY", "MAYBE", "WALK", "f", "pipeline", "scenario", "saved"]


class Pipeline(NamedTuple):
    ingestion: IngestionReport
    perception: PerceptionReport
    reasoning: ReasoningReport
    alerts: AlertReport


def pipeline(frames) -> Pipeline:
    ing, per, rr = run(frames)
    return Pipeline(ing, per, rr, generate_alerts(rr, CFG))


def scenario(name: str) -> Pipeline:
    raw = load_raw_scenario(ROOT / "data" / "raw" / f"{name}.json")
    ing = ingest(raw.frames, raw.telemetry, REAL_CFG, raw.rejected)
    per = perceive_report(ing, MockPerceiver())
    rr = reason(ing, per, REAL_CFG)
    return Pipeline(ing, per, rr, generate_alerts(rr, REAL_CFG))


def saved(frames, run_id="r1", path=":memory:"):
    """Run the pipeline on synthetic frames and persist it; returns (db, queries, pipeline)."""
    p = pipeline(frames)
    db = AerisDatabase(path)
    db.save_run(run_id, p.ingestion, p.reasoning, p.alerts, p.perception)
    return db, HistoryQueries(db.conn), p


def entry_frames():
    """Warehouse seen empty, then a person inside: an established entry (high, identified)."""
    return [f("E0", 0, "warehouse", EMPTY), f("W1", 60, "warehouse", WALK)]


def presence_frames():
    """A lone first sighting in the warehouse: presence only."""
    return [f("W1", 0, "warehouse", WALK)]


def ambiguous_frames():
    """Two known blue SUVs, then a third blue SUV in the warehouse: identity ambiguous."""
    return [
        f("F1", 0, "main_gate", BLUE),
        f("F2", 0, "garage", BLUE),
        f("E0", 30, "warehouse", EMPTY),
        f("F3", 60, "warehouse", BLUE),
    ]
