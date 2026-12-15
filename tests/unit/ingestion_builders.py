"""Small builders for synthetic ingestion inputs (raw dicts, as they would arrive)."""

from datetime import UTC, datetime, timedelta

from aeris.config import PropertyConfig, load_config
from tests.conftest import ROOT

T0 = datetime(2025, 1, 18, 3, 0, 0, tzinfo=UTC)


def config(tolerance: int | None = None) -> PropertyConfig:
    base = load_config(ROOT / "config" / "property.json")
    if tolerance is None:
        return base
    data = base.model_dump(mode="json")
    data["ingestion"]["telemetry_match_tolerance_s"] = tolerance
    return PropertyConfig.model_validate(data)


def ts(seconds: float) -> str:
    return (T0 + timedelta(seconds=seconds)).strftime("%Y-%m-%dT%H:%M:%SZ")


def frame(fid, t, zone="parking_lot", seq=None, desc="Nothing visible.", tel=None, drone="D1"):
    rec = {
        "frame_id": fid,
        "timestamp": ts(t),
        "zone": zone,
        "drone_id": drone,
        "description": desc,
    }
    if seq is not None:
        rec["sequence"] = seq
    if tel is not None:
        rec["telemetry_id"] = tel
    return rec


def tel(tid, t, drone="D1", **extra):
    return {"telemetry_id": tid, "timestamp": ts(t), "drone_id": drone, **extra}
