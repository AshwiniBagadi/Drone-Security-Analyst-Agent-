"""Conservative entity association: "might these observations be the same object?"

The result is a HYPOTHESIS, never an identity. Rules, in order, for each certain detection:

1. Uncertain (confidence below the configured line) or unknown-type observations are NOT
   associable: they get no ``entity_id`` and never create or extend an entity.
2. A candidate entity must have the same object type, no conflicting attribute value
   (color / make / model / plate: known on both sides and different), a last sighting strictly
   earlier (so two objects in one frame can never be merged) and not more than
   ``max_association_gap_s`` ago.
3. It must also have positive evidence, one of:
   - ATTRIBUTE_MATCH : at least one attribute known on both sides and equal;
   - CONTINUITY_MATCH: no shared attribute, but same zone, at most ``continuity_gap_s`` apart and
     no explicit empty frame of that zone in between (an empty frame means it had gone).
   No evidence -> the candidate is rejected (e.g. two attribute-less people in different zones).
4. No compatible candidate -> a new entity. Exactly one -> link. Several (or several observations
   of one frame competing for one candidate) -> AMBIGUOUS: ``entity_id`` stays unset.
Every decision records the compatible and rejected candidates and the sightings it rests on.
``association_confidence`` values are ordinal labels (0.8 attribute, 0.5 continuity), not
calibrated probabilities. No appearance-based identification of real people or vehicles.
"""

from collections import Counter, defaultdict
from dataclasses import dataclass, field
from datetime import datetime

from aeris.config import PropertyConfig
from aeris.models.common import ObjectAttributes, ObjectType, Zone
from aeris.models.entity import Entity
from aeris.models.observation import Observation, ObservationKind
from aeris.reasoning.models import AssociationDecision, AssociationOutcome, RejectedCandidate

ATTRIBUTE_MATCH_CONFIDENCE = 0.8  # ordinal label, not a probability
CONTINUITY_MATCH_CONFIDENCE = 0.5
_ATTRS = ("color", "make", "model", "plate")


@dataclass
class _Track:
    entity_id: str
    object_type: ObjectType
    attrs: dict[str, str | None]
    first_seen: datetime
    last_seen: datetime
    last_zone: Zone
    observation_ids: list[str] = field(default_factory=list)


@dataclass(frozen=True)
class AssociationResult:
    entities: list[Entity]
    observations: list[Observation]  # input order; entity_id set where associated
    decisions: list[AssociationDecision]


def is_associable(obs: Observation, uncertain_below: float) -> bool:
    if obs.kind is not ObservationKind.DETECTION or obs.object_type is ObjectType.UNKNOWN:
        return False
    return obs.confidence is None or obs.confidence >= uncertain_below


def associate(observations: list[Observation], config: PropertyConfig) -> AssociationResult:
    s = config.reasoning
    below = config.monitoring.uncertain_confidence_below
    empties: dict[Zone, list[datetime]] = defaultdict(list)
    for o in observations:
        if o.kind is ObservationKind.EMPTY:
            empties[o.zone].append(o.timestamp)

    tracks: list[_Track] = []
    decisions: dict[str, AssociationDecision] = {}
    links: dict[str, tuple[str | None, float | None]] = {}

    groups: dict[str, list[Observation]] = {}
    for o in observations:
        groups.setdefault(o.frame_id, []).append(o)

    for frame_obs in groups.values():
        evaluated: dict[str, tuple[list[tuple[_Track, str]], list[RejectedCandidate]]] = {}
        for obs in frame_obs:
            if obs.kind is not ObservationKind.DETECTION:
                continue
            if not is_associable(obs, below):
                why = (
                    "unknown object type"
                    if obs.object_type is ObjectType.UNKNOWN
                    else "uncertain observation (confidence below the configured line)"
                )
                decisions[obs.observation_id] = AssociationDecision(
                    observation_id=obs.observation_id,
                    frame_id=obs.frame_id,
                    outcome=AssociationOutcome.NOT_ASSOCIABLE,
                    reason=f"not associated: {why}",
                )
                links[obs.observation_id] = (None, None)
                continue
            compatible: list[tuple[_Track, str]] = []
            rejected: list[RejectedCandidate] = []
            for t in tracks:
                kind, reason = _evaluate(
                    t, obs, s.max_association_gap_s, s.continuity_gap_s, empties
                )
                if kind:
                    compatible.append((t, kind))
                else:
                    rejected.append(RejectedCandidate(entity_id=t.entity_id, reason=reason))
            evaluated[obs.observation_id] = (compatible, rejected)

        claims = Counter(t.entity_id for comp, _ in evaluated.values() for t, _ in comp)
        new_tracks: list[tuple[Observation, _Track]] = []
        for obs in frame_obs:
            if obs.observation_id not in evaluated:
                continue
            compatible, rejected = evaluated[obs.observation_id]
            ids = [t.entity_id for t, _ in compatible]
            if not compatible:
                track = _Track(
                    entity_id=f"ENT-{len(tracks) + len(new_tracks) + 1:03d}",
                    object_type=obs.object_type,
                    attrs={n: getattr(obs.attributes, n) for n in _ATTRS},
                    first_seen=obs.timestamp,
                    last_seen=obs.timestamp,
                    last_zone=obs.zone,
                    observation_ids=[obs.observation_id],
                )
                new_tracks.append((obs, track))
                decisions[obs.observation_id] = AssociationDecision(
                    observation_id=obs.observation_id,
                    frame_id=obs.frame_id,
                    outcome=AssociationOutcome.NEW_ENTITY,
                    entity_id=track.entity_id,
                    rejected=rejected,
                    reason="no compatible earlier entity; new hypothesis",
                )
                links[obs.observation_id] = (track.entity_id, None)
            elif len(compatible) > 1 or claims[ids[0]] > 1:
                why = (
                    f"{len(compatible)} compatible candidates {ids}"
                    if len(compatible) > 1
                    else f"candidate {ids[0]} also fits another observation in the same frame"
                )
                decisions[obs.observation_id] = AssociationDecision(
                    observation_id=obs.observation_id,
                    frame_id=obs.frame_id,
                    outcome=AssociationOutcome.AMBIGUOUS,
                    compatible_entity_ids=ids,
                    rejected=rejected,
                    reason=f"ambiguous, left unassociated: {why}",
                )
                links[obs.observation_id] = (None, None)
            else:
                track, kind = compatible[0]
                outcome = (
                    AssociationOutcome.ATTRIBUTE_MATCH
                    if kind == "attribute"
                    else AssociationOutcome.CONTINUITY_MATCH
                )
                decisions[obs.observation_id] = AssociationDecision(
                    observation_id=obs.observation_id,
                    frame_id=obs.frame_id,
                    outcome=outcome,
                    entity_id=track.entity_id,
                    compatible_entity_ids=ids,
                    rejected=rejected,
                    supporting_observation_ids=list(track.observation_ids),
                    reason=(
                        "same type and shared attribute value(s), no conflicts"
                        if kind == "attribute"
                        else "same zone, close in time, no empty frame between; "
                        "no attribute evidence"
                    ),
                )
                conf = (
                    ATTRIBUTE_MATCH_CONFIDENCE
                    if kind == "attribute"
                    else CONTINUITY_MATCH_CONFIDENCE
                )
                links[obs.observation_id] = (track.entity_id, conf)
                track.observation_ids.append(obs.observation_id)
                track.last_seen, track.last_zone = obs.timestamp, obs.zone
                for n in _ATTRS:
                    if track.attrs[n] is None:
                        track.attrs[n] = getattr(obs.attributes, n)
        tracks.extend(t for _, t in new_tracks)

    out_obs: list[Observation] = []
    for o in observations:
        entity_id, conf = links.get(o.observation_id, (None, None))
        if entity_id is None:
            out_obs.append(o)
        else:
            out_obs.append(
                Observation.model_validate(
                    {**o.model_dump(), "entity_id": entity_id, "association_confidence": conf}
                )
            )
    entities = [
        Entity(
            entity_id=t.entity_id,
            object_type=t.object_type,
            attributes=ObjectAttributes(**t.attrs),
            first_seen=t.first_seen,
            last_seen=t.last_seen,
            last_zone=t.last_zone,
            observation_ids=t.observation_ids,
        )
        for t in tracks
    ]
    ordered = [decisions[o.observation_id] for o in observations if o.observation_id in decisions]
    return AssociationResult(entities=entities, observations=out_obs, decisions=ordered)


def _evaluate(
    t: _Track,
    obs: Observation,
    max_gap_s: int,
    continuity_s: int,
    empties: dict[Zone, list[datetime]],
) -> tuple[str | None, str]:
    """('attribute' | 'continuity' | None, reason-if-rejected)."""
    if t.object_type is not obs.object_type:
        return None, f"object type differs ({t.object_type.value} vs {obs.object_type.value})"
    shared = 0
    for n in _ATTRS:
        a, b = t.attrs[n], getattr(obs.attributes, n)
        if a is not None and b is not None:
            if a.lower() != b.lower():
                return None, f"conflicting {n}: {a} vs {b}"
            shared += 1
    dt = (obs.timestamp - t.last_seen).total_seconds()
    if dt <= 0:
        return None, "last sighting is not earlier (same frame or same instant)"
    if dt > max_gap_s:
        return None, f"last sighting {dt:.0f}s ago exceeds the {max_gap_s}s association limit"
    if shared:
        return "attribute", ""
    if obs.zone is not t.last_zone:
        return None, "no shared attribute evidence and different zone"
    if dt > continuity_s:
        return None, f"no shared attribute evidence and {dt:.0f}s exceeds the {continuity_s}s limit"
    if any(t.last_seen < e < obs.timestamp for e in empties[obs.zone]):
        return None, "zone was observed empty after the last sighting"
    return "continuity", ""
