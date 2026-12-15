"""Scenario datasets: loading raw inputs and ground-truth annotations (no pipeline logic)."""

from aeris.datasets.annotations import GroundTruth
from aeris.datasets.loader import (
    RawScenario,
    check_references,
    duplicate_frame_ids,
    load_ground_truth,
    load_raw_scenario,
)

__all__ = [
    "GroundTruth",
    "RawScenario",
    "check_references",
    "duplicate_frame_ids",
    "load_ground_truth",
    "load_raw_scenario",
]
