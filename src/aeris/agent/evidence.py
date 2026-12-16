"""Evidence handling: collect references from tool results, compute limitations in code, and
check that an answer cites only records that were actually retrieved.

The model writes the narrative; the *evidence list and the limitations are produced here*, from
the structured results, so they cannot be omitted or invented by the model.
"""

import re
from typing import Any

from aeris.agent.models import EvidenceKind, EvidenceRef

_SCALAR_KEYS: dict[str, EvidenceKind] = {
    "frame_id": "frame",
    "trigger_frame_id": "frame",
    "start_frame_id": "frame",
    "end_frame_id": "frame",
    "after_frame_id": "frame",
    "before_frame_id": "frame",
    "observation_id": "observation",
    "trigger_observation_id": "observation",
    "event_id": "event",
    "dwell_event_id": "event",
    "entry_event_id": "event",
    "presence_event_id": "event",
    "condition_ended_event_id": "event",
    "alert_id": "alert",
    "candidate_id": "candidate_event",
    "gap_id": "gap",
    "entity_id": "entity",
    "finding_id": "finding",
}
_LIST_KEYS: dict[str, EvidenceKind] = {
    "frame_ids": "frame",
    "observation_ids": "observation",
    "entry_basis_observation_ids": "observation",
    "event_ids": "event",
    "gap_ids": "gap",
    "overlapping_gap_ids": "gap",
    "entity_ids": "entity",
    "compatible_entity_ids": "entity",
    "entity_hypothesis_ids": "entity",
    "ambiguity_candidate_ids": "candidate_event",
}
_NOTES = {"entity": "entity HYPOTHESIS, not a confirmed identity"}
# ids we can recognise inside free text: prefixed record ids and scenario-style frame ids
_ID_IN_TEXT = re.compile(
    r"\b(?:OBS|EV|ALR|CAND|ENT|GAP|LOI|RZ)-[A-Za-z0-9]+(?:[-_][A-Za-z0-9]+)*|\b[A-Z]-F\d+\b"
)


def collect_evidence(outputs: list[dict[str, Any]]) -> list[EvidenceRef]:
    """Every record id appearing in successful tool outputs, once each, in first-seen order."""
    seen: dict[tuple[str, str | None, str], EvidenceRef] = {}

    def add(kind: EvidenceKind, rid: Any, run: str | None) -> None:
        if isinstance(rid, str) and rid:
            seen.setdefault((kind, run, rid), EvidenceRef(
                kind=kind, record_id=rid, run_id=run, note=_NOTES.get(kind)
            ))  # fmt: skip

    def walk(node: Any, run: str | None) -> None:
        if isinstance(node, dict):
            run = node.get("run_id", run) if isinstance(node.get("run_id"), str) else run
            for key, value in node.items():
                if key in _SCALAR_KEYS:
                    add(_SCALAR_KEYS[key], value, run)
                elif key in _LIST_KEYS and isinstance(value, list):
                    for item in value:
                        add(_LIST_KEYS[key], item, run)
                walk(value, run)
        elif isinstance(node, list):
            for item in node:
                walk(item, run)

    for out in outputs:
        walk(out, None)
    return list(seen.values())


def retrieved_ids(refs: list[EvidenceRef]) -> set[str]:
    return {r.record_id for r in refs}


def ungrounded_ids(text: str, refs: list[EvidenceRef]) -> list[str]:
    """Record ids mentioned in ``text`` that no tool returned (best-effort recogniser)."""
    known = retrieved_ids(refs)
    found: list[str] = []
    for token in _ID_IN_TEXT.findall(text):
        if token not in known and token not in found:
            found.append(token)
    return found


def _walk_records(outputs: list[dict[str, Any]]):
    for out in outputs:
        for rec in out.get("records", []):
            yield out["tool"], rec
        for rec in out.get("unassociated", []):
            yield out["tool"], rec


def compute_limitations(outputs: list[dict[str, Any]], executed_ok: int) -> list[str]:
    """Plain-language caveats derived from what was (not) retrieved. Deterministic order."""
    notes: list[str] = []
    if executed_ok == 0:
        return ["No stored records were retrieved: this answer is not based on stored evidence."]
    if any(not o.get("ok") for o in outputs):
        notes.append("Some look-ups failed: this result may be incomplete.")
    outputs = [o for o in outputs if o.get("ok")]
    if all(not o.get("found", False) for o in outputs):
        notes.append("No matching records were found; absence of a record is not proof of absence.")
    classes: set[str] = set()
    for _, rec in _walk_records(outputs):
        classes.add(rec.get("record_class", ""))
        if rec.get("record_class") == "alert":
            _alert_notes(rec, notes)
        if rec.get("record_class") == "alert_evidence":
            _alert_notes(rec["alert"], notes)
        if rec.get("record_class") == "location_status" and not rec.get("confirmed_empty"):
            notes.append(
                "A zone is reported empty only with explicit empty evidence; otherwise its state "
                "is unknown."
            )
        if rec.get("record_class") == "unassociated_sighting":
            notes.append("Some sightings could not be tied to one entity; none were merged.")
    if "candidate_event" in classes:
        notes.append("Candidate events are possible interpretations, NOT confirmed events.")
    if "monitoring_gap" in classes:
        notes.append("Monitoring gaps are periods with no data: the zone state there is unknown.")
    if classes & {"frame", "observation", "vehicle_track", "confirmed_event"}:
        notes.append(
            "Data are sampled frames, not continuous monitoring: gaps between them are unknown."
        )  # noqa: E501
    if "vehicle_track" in classes:
        notes.append(
            "Vehicle tracks group sightings by entity hypothesis; this is not proof of identity."
        )  # noqa: E501
    if "text_hit" in classes:
        notes.append("Keyword matches are leads, not proof of identity or of an event.")
    if any(o.get("truncated") for o in outputs):
        notes.append("Some results were truncated for size; more matching records exist.")
    return list(dict.fromkeys(notes))


def _alert_notes(rec: dict[str, Any], notes: list[str]) -> None:
    rule = rec.get("rule_id") or rec.get("alert", {}).get("rule_id")
    if rule == "restricted_zone_presence":
        notes.append(
            "Restricted-zone PRESENCE means the object was observed inside; entry into the zone "
            "is not established."
        )
    if rec.get("identity_confirmed") is False:
        notes.append(
            "Identity is unconfirmed for at least one alert: manual review is required and no "
            "entity was assigned."
        )
