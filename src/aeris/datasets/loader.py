"""Load raw scenario files and ground truth; check that the two are consistent.

This is data access and consistency checking only - no detection, tracking or alert logic.
Invalid records are collected in ``RawScenario.rejected`` instead of aborting the load, because
bad input is an expected condition. Duplicates are preserved exactly as they arrived;
de-duplication belongs to the future ingestion stage.
"""

import json
from collections import Counter
from pathlib import Path
from typing import Literal

from pydantic import ValidationError

from aeris.datasets.annotations import GroundTruth
from aeris.models.common import AerisModel, Id, NonEmptyStr
from aeris.models.event import EventType
from aeris.models.frame import Frame
from aeris.models.observation import ObservationKind
from aeris.models.telemetry import TelemetrySample


class RejectedRecord(AerisModel):
    record_type: Literal["frame", "telemetry"]
    index: int  # position in the source list (arrival order)
    record_id: str | None  # best-effort id read from the raw dict
    errors: list[str]


class _RawFile(AerisModel):
    """On-disk layout. ``extra='forbid'`` guarantees no answer keys sneak into raw inputs."""

    scenario_id: Id
    title: NonEmptyStr
    description: NonEmptyStr
    frames: list[dict]
    telemetry: list[dict]


class RawScenario(AerisModel):
    scenario_id: Id
    title: str
    description: str
    frames: list[Frame]  # arrival order, duplicates preserved
    telemetry: list[TelemetrySample]
    rejected: list[RejectedRecord]


def _parse(items, model, record_type, id_key):
    good, rejected = [], []
    for index, item in enumerate(items):
        try:
            good.append(model.model_validate(item))
        except ValidationError as exc:
            errors = [f"{'.'.join(map(str, e['loc']))}: {e['msg']}" for e in exc.errors()]
            record_id = item.get(id_key) if isinstance(item, dict) else None
            rejected.append(
                RejectedRecord(
                    record_type=record_type, index=index, record_id=record_id, errors=errors
                )
            )
    return good, rejected


def load_raw_scenario(path: Path) -> RawScenario:
    raw = _RawFile.model_validate(json.loads(Path(path).read_text(encoding="utf-8")))
    frames, bad_frames = _parse(raw.frames, Frame, "frame", "frame_id")
    telemetry, bad_telemetry = _parse(raw.telemetry, TelemetrySample, "telemetry", "telemetry_id")
    return RawScenario(
        scenario_id=raw.scenario_id,
        title=raw.title,
        description=raw.description,
        frames=frames,
        telemetry=telemetry,
        rejected=bad_frames + bad_telemetry,
    )


def load_ground_truth(path: Path) -> GroundTruth:
    return GroundTruth.model_validate(json.loads(Path(path).read_text(encoding="utf-8")))


def duplicate_frame_ids(frames: list[Frame]) -> list[str]:
    """Frame IDs that occur more than once, in order of first appearance."""
    counts = Counter(f.frame_id for f in frames)
    seen: list[str] = []
    for f in frames:
        if counts[f.frame_id] > 1 and f.frame_id not in seen:
            seen.append(f.frame_id)
    return seen


def check_references(raw: RawScenario, truth: GroundTruth) -> list[str]:
    """Return a list of problems linking ground truth to raw input (empty list = consistent)."""
    problems: list[str] = []
    if truth.scenario_id != raw.scenario_id:
        problems.append(f"scenario_id mismatch: {truth.scenario_id} != {raw.scenario_id}")

    ts = {}
    zone = {}
    for f in raw.frames:  # first arrival wins for duplicates
        ts.setdefault(f.frame_id, f.timestamp)
        zone.setdefault(f.frame_id, f.zone)

    def need_frame(fid: str, where: str) -> bool:
        if fid not in ts:
            problems.append(f"{where}: unknown frame_id {fid}")
            return False
        return True

    # Observations: every received frame is accounted for; empty frames carry nothing else.
    per_frame: dict[str, list] = {}
    for o in truth.expected_observations:
        if need_frame(o.frame_id, "expected_observations"):
            per_frame.setdefault(o.frame_id, []).append(o)
    for fid in ts:
        obs = per_frame.get(fid)
        if not obs:
            problems.append(f"frame {fid} has no expected observation")
        elif any(o.kind is ObservationKind.EMPTY for o in obs) and len(obs) > 1:
            problems.append(f"frame {fid} mixes an empty observation with other observations")

    # Entities.
    labels = {e.label for e in truth.expected_entities}
    if len(labels) != len(truth.expected_entities):
        problems.append("duplicate entity labels")
    by_label: dict[str, set[str]] = {}
    for fid, obs in per_frame.items():
        for o in obs:
            if o.object_label:
                by_label.setdefault(o.object_label, set()).add(fid)
    for label in set(by_label) - labels:
        problems.append(f"observation label {label} has no expected entity")
    for e in truth.expected_entities:
        for fid in e.frame_ids:
            need_frame(fid, f"entity {e.label}")
        if set(e.frame_ids) != by_label.get(e.label, set()):
            problems.append(f"entity {e.label}: frame_ids differ from observations using the label")
        for other in e.possible_same_as:
            if other not in labels:
                problems.append(f"entity {e.label}: possible_same_as unknown label {other}")

    # Events.
    refs = [ev.event_ref for ev in truth.expected_events]
    if len(set(refs)) != len(refs):
        problems.append("duplicate event_ref")
    for ev in truth.expected_events:
        where = f"event {ev.event_ref}"
        frames_ok = [need_frame(fid, where) for fid in ev.evidence_frame_ids]
        if all(frames_ok):
            times = [ts[fid] for fid in ev.evidence_frame_ids]
            if ev.start_time != min(times) or ev.end_time != max(times):
                problems.append(f"{where}: start/end do not match evidence frame times")
            if any(zone[fid] != ev.zone for fid in ev.evidence_frame_ids):
                problems.append(f"{where}: evidence frame in a different zone")
            if ev.type is EventType.ZONE_EMPTY_PERIOD and any(
                o.kind is not ObservationKind.EMPTY
                for fid in ev.evidence_frame_ids
                for o in per_frame.get(fid, [])
            ):
                problems.append(f"{where}: empty period backed by a non-empty observation")
        for label in ev.entity_labels:
            if label not in labels:
                problems.append(f"{where}: unknown entity label {label}")

    # Gaps.
    for g in truth.expected_gaps:
        where = f"gap {g.gap_ref}"
        if need_frame(g.after_frame_id, where) and ts[g.after_frame_id] != g.start_time:
            problems.append(f"{where}: start_time != after_frame time")
        if need_frame(g.before_frame_id, where) and ts[g.before_frame_id] != g.end_time:
            problems.append(f"{where}: end_time != before_frame time")
        if g.zone and g.after_frame_id in zone and zone[g.after_frame_id] != g.zone:
            problems.append(f"{where}: after_frame is in a different zone")

    # Alerts and non-alerts.
    ev_refs = set(refs)
    for a in truth.expected_alerts:
        need_frame(a.trigger_frame_id, f"alert {a.alert_ref}")
        for r in a.event_refs:
            if r not in ev_refs:
                problems.append(f"alert {a.alert_ref}: unknown event_ref {r}")
        for label in a.entity_labels:
            if label not in labels:
                problems.append(f"alert {a.alert_ref}: unknown entity label {label}")
    for n in truth.expected_non_alerts:
        for fid in n.frame_ids:
            need_frame(fid, f"non-alert {n.rule_id}")

    # Planted input problems must exist in the raw file.
    issues = truth.ingestion_issues
    for fid in (
        *issues.duplicate_frame_ids,
        *issues.out_of_order_frame_ids,
        *issues.frames_without_telemetry_ref,
        *issues.frames_with_unusable_telemetry_ref,
    ):
        need_frame(fid, "ingestion_issues")
    rejected_ids = sorted(r.record_id or "" for r in raw.rejected if r.record_type == "telemetry")
    if sorted(issues.rejected_telemetry_ids) != rejected_ids:
        problems.append("rejected_telemetry_ids differ from telemetry rejected at load time")
    return problems
