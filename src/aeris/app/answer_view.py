"""Turn what the analyst's tools actually returned into structured records for display.

Nothing here interprets the question or the model's wording. Records come only from successful
tool outputs; sample rows come only from frames and observations those outputs cited, read back
through the same scenario- and time-limited view the tools used.
"""

from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

from aeris.agent.models import EvidenceRef
from aeris.app.scoped_history import ScopedHistory
from aeris.llm.intents import Intent
from aeris.models.observation import Observation

MAX_SAMPLES = 20


@dataclass(frozen=True)
class Incident:
    run_id: str
    alert_id: str
    rule_id: str
    zone: str | None
    object_type: str | None
    at: datetime
    severity: str
    status: str
    identity_confirmed: bool
    manual_review: bool
    recommendation: str | None


@dataclass(frozen=True)
class Sample:
    run_id: str
    frame_id: str
    at: datetime
    zone: str
    description: str
    observations: list[Observation]


@dataclass(frozen=True)
class Records:
    incidents: list[Incident] = field(default_factory=list)  # newest first
    events: list[dict[str, Any]] = field(default_factory=list)  # confirmed only
    candidates: list[dict[str, Any]] = field(default_factory=list)  # never mixed with events
    vehicles: list[dict[str, Any]] = field(default_factory=list)
    gaps: list[dict[str, Any]] = field(default_factory=list)
    locations: list[dict[str, Any]] = field(default_factory=list)
    samples: list[Sample] = field(default_factory=list)  # oldest first, capped
    sample_total: int = 0
    empty_observations: int = 0
    detections: int = 0
    observations: list[dict[str, Any]] = field(default_factory=list)  # oldest first
    intent: Intent | None = None  # what the question asked for, as understood by the rules
    run_ids: tuple[str, ...] = ()  # the scenarios that were searchable
    refused: bool = False  # the question was turned away before anything was searched
    enforced: bool = False  # a model's look-ups were held to the filters in the question
    ran: tuple[tuple[str, dict], ...] = ()  # for a model: the look-ups as they actually ran

    @property
    def nothing(self) -> bool:
        return not (
            self.incidents
            or self.events
            or self.candidates
            or self.vehicles
            or self.gaps
            or self.locations
            or self.sample_total
            or self.observations
        )


def build_records(
    outputs: Sequence[dict[str, Any]],
    evidence: Sequence[EvidenceRef],
    history: ScopedHistory,
    types: dict[tuple[str, str], str],
    *,
    intent: Intent | None = None,
    focus: bool = False,
    run_ids: tuple[str, ...] = (),
) -> Records:
    """``types``: stored object type per ``(run_id, observation_id)``, for alert wording.
    ``focus``: show only the one alert or event the question named (offline mock only; a
    model's own look-ups are never filtered)."""
    found: dict[str, dict[tuple, dict[str, Any]]] = {}

    def keep(group: str, key: tuple, record: dict[str, Any]) -> None:
        found.setdefault(group, {}).setdefault(key, record)

    for out in outputs:
        if not out.get("ok"):
            continue
        for rec in [*out.get("records", []), *out.get("unassociated", [])]:
            kind, run = rec.get("record_class"), rec.get("run_id")
            if kind == "alert":
                keep("alert", (run, rec["alert"]["alert_id"]), rec)
            elif kind == "alert_evidence":
                keep("alert", (run, rec["alert"]["alert"]["alert_id"]), rec["alert"])
            elif kind == "confirmed_event":
                seen = (types.get((run, i)) for i in rec.get("observation_ids", []))
                keep(
                    "event",
                    (run, rec["event_id"]),
                    {**rec, "object_type": next((t for t in seen if t), None)},
                )
            elif kind == "observation":
                keep("observation", (run, rec["observation_id"]), rec)
            elif kind == "candidate_event":
                keep("candidate", (run, rec["candidate_id"]), rec)
            elif kind == "vehicle_track":
                key = (run, rec["entity"]["entity_id"])
                earlier = found.get("vehicle", {}).get(key)
                if earlier:  # several look-ups (colours, places) may each hold some sightings
                    seen_by_id = {
                        o["observation_id"]: o
                        for o in [*earlier["observations"], *rec["observations"]]
                    }
                    earlier["observations"] = sorted(
                        seen_by_id.values(), key=lambda o: o["timestamp"]
                    )
                else:
                    keep("vehicle", key, {**rec, "observations": list(rec["observations"])})
            elif kind == "unassociated_sighting":
                keep("vehicle", (run, rec["observation"]["observation_id"]), rec)
            elif kind == "monitoring_gap":
                keep("gap", (run, rec["gap_id"]), rec)
            elif kind == "location_status":
                keep("location", (run,), {**rec, "zone": out.get("zone")})

    incidents = []
    for (run, alert_id), rec in found.get("alert", {}).items():
        alert = rec["alert"]
        incidents.append(
            Incident(
                run_id=run,
                alert_id=alert_id,
                rule_id=alert["rule_id"],
                zone=alert.get("zone"),
                object_type=types.get((run, rec.get("trigger_observation_id"))),
                at=datetime.fromisoformat(alert["timestamp"]),
                severity=alert["severity"],
                status=rec["status"],
                identity_confirmed=rec.get("identity_confirmed", True),
                manual_review=rec.get("requires_manual_review", False),
                recommendation=alert.get("recommendation"),
            )
        )
    incidents.sort(key=lambda i: (i.at, i.run_id, i.alert_id), reverse=True)

    if focus and intent and (intent.alert_id or intent.event_id):
        if intent.event_id:
            found["event"] = {
                k: v for k, v in found.get("event", {}).items() if k[1] == intent.event_id
            }
            named = list(found["event"].values())
            incidents = []
        else:
            incidents = [i for i in incidents if i.alert_id == intent.alert_id]
            named = [r for k, r in found.get("alert", {}).items() if k[1] == intent.alert_id]
        keys = {(r["run_id"], i) for r in named for i in r.get("observation_ids", [])}
        keys |= {(r["run_id"], i) for r in named for i in r.get("frame_ids", [])}
        evidence = [e for e in evidence if (e.run_id, e.record_id) in keys]

    samples, empties, detections = _samples(evidence, history)

    def newest(group: str, key: str) -> list[dict[str, Any]]:
        return sorted(found.get(group, {}).values(), key=lambda r: r[key], reverse=True)

    return Records(
        incidents=incidents,
        events=newest("event", "end_time"),
        candidates=newest("candidate", "end_time"),
        vehicles=list(found.get("vehicle", {}).values()),
        gaps=newest("gap", "start_time"),
        locations=list(found.get("location", {}).values()),
        samples=samples[:MAX_SAMPLES],
        sample_total=len(samples),
        empty_observations=empties,
        detections=detections,
        observations=sorted(
            found.get("observation", {}).values(), key=lambda r: (r["timestamp"], r["run_id"])
        ),
        intent=intent,
        run_ids=tuple(run_ids),
    )


def _samples(
    evidence: Sequence[EvidenceRef], history: ScopedHistory
) -> tuple[list[Sample], int, int]:
    """The frames cited directly, or through a cited observation."""
    runs = {e.run_id for e in evidence if e.run_id and e.kind in ("frame", "observation")}
    samples: list[Sample] = []
    empties = detections = 0
    for run in sorted(runs):
        frame_ids = {e.record_id for e in evidence if e.run_id == run and e.kind == "frame"}
        cited = {e.record_id for e in evidence if e.run_id == run and e.kind == "observation"}
        seen: dict[str, list[Observation]] = {}
        for row in history.search_observations(run_id=run):
            o = row.item
            seen.setdefault(o.frame_id, []).append(o)
            if o.observation_id in cited:
                frame_ids.add(o.frame_id)
                empties += o.kind.value == "empty"
                detections += o.kind.value == "detection"
        for row in history.search_frames(run_id=run):
            frame = row.item.frame
            if frame.frame_id in frame_ids:
                samples.append(
                    Sample(
                        run,
                        frame.frame_id,
                        frame.timestamp,
                        frame.zone,
                        frame.description,
                        seen.get(frame.frame_id, []),
                    )
                )
    samples.sort(key=lambda s: (s.at, s.run_id, s.frame_id))
    return samples, empties, detections
