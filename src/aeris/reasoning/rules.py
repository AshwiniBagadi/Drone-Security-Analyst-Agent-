"""Rule FINDINGS read from configuration: conditions met by events. These are not alerts.

Loitering (``config.monitoring.loitering``): per visit of an applicable entity in an applicable
zone, sightings form a run while consecutive spacing <= ``max_sighting_spacing_s`` (sparser
sightings start a new run, they cannot prove continuous presence). Duration is first sighting of
the run -> current sighting (never extrapolated). The first sighting with duration >=
``threshold_s`` (inclusive) is the trigger; one finding per run, so repeated sightings never
duplicate it.

Restricted zone (``config.monitoring.restricted_zone``): every ``zone_entry`` event in a
restricted zone is evaluated: applicable object type and (confidence unscored or >= min_confidence)
qualifies. Detections in a restricted zone that have no entry event (uncertain, unknown type,
ambiguous association) are listed as NOT qualifying with the reason, so nothing is silently lost
and nothing unsupported is promoted. Unknown object types never qualify.

Exception (Phase 7.1): a certain, applicable detection whose entity association is AMBIGUOUS
qualifies on a confirmed ZONE_PRESENCE event, with ``identity_ambiguous=True`` and no entity
assigned. Identity uncertainty never hides a confirmed security-relevant presence.
"""

from aeris.config import PropertyConfig
from aeris.models.entity import Entity
from aeris.models.event import Event, EventType
from aeris.models.observation import Observation, ObservationKind
from aeris.reasoning.models import (
    AssociationDecision,
    IntervalKind,
    LoiteringFinding,
    RestrictedZoneFinding,
    SampleState,
    Visit,
    ZoneTimeline,
)


def loitering_findings(
    visits: list[Visit],
    entities: list[Entity],
    observations: list[Observation],
    dwell_event_by_visit: dict[str, str],
    config: PropertyConfig,
) -> list[LoiteringFinding]:
    rule = config.monitoring.loitering
    by_id = {o.observation_id: o for o in observations}
    etype = {e.entity_id: e.object_type for e in entities}
    found: list[LoiteringFinding] = []
    for v in visits:
        if v.zone not in rule.zones or etype[v.entity_id] not in rule.object_types:
            continue
        sightings = sorted(
            (by_id[i] for i in v.observation_ids), key=lambda o: (o.timestamp, o.observation_id)
        )
        run: list[Observation] = []
        fired = False
        for o in sightings:
            if (
                run
                and (o.timestamp - run[-1].timestamp).total_seconds() > rule.max_sighting_spacing_s
            ):
                run, fired = [], False
            run.append(o)
            duration = (o.timestamp - run[0].timestamp).total_seconds()
            if not fired and duration >= rule.threshold_s:
                fired = True
                found.append(
                    LoiteringFinding(
                        finding_id="pending",
                        entity_id=v.entity_id,
                        zone=v.zone,
                        object_type=etype[v.entity_id],
                        dwell_event_id=dwell_event_by_visit[v.visit_id],
                        trigger_observation_id=o.observation_id,
                        trigger_frame_id=o.frame_id,
                        trigger_time=o.timestamp,
                        run_start_time=run[0].timestamp,
                        duration_s=duration,
                        threshold_s=rule.threshold_s,
                        observation_ids=[r.observation_id for r in run],
                    )
                )
    found.sort(key=lambda f: (f.trigger_time, f.entity_id))
    return [f.model_copy(update={"finding_id": f"LOI-{n:03d}"}) for n, f in enumerate(found, 1)]


def restricted_zone_findings(
    events: list[Event],
    entry_event_by_visit: dict[str, str],
    observations: list[Observation],
    config: PropertyConfig,
    presence_event_by_obs: dict[str, str] | None = None,
    decisions: list[AssociationDecision] | None = None,
    timelines: list[ZoneTimeline] | None = None,
) -> list[RestrictedZoneFinding]:
    presence = presence_event_by_obs or {}
    tls = {t.zone: t for t in timelines or []}
    by_entity: dict[str, list[Observation]] = {}
    for ob in sorted(observations, key=lambda x: (x.timestamp, x.observation_id)):
        if ob.entity_id:
            by_entity.setdefault(ob.entity_id, []).append(ob)
    compatible = {d.observation_id: d for d in decisions or []}
    rule = config.monitoring.restricted_zone
    entry_events = {e.event_id: e for e in events if e.type is EventType.ZONE_ENTRY}
    entry_obs = {entry_events[eid].observation_ids[0]: eid for eid in entry_event_by_visit.values()}
    items: list[RestrictedZoneFinding] = []
    for o in observations:
        if o.kind is not ObservationKind.DETECTION or o.zone not in rule.zones:
            continue
        event_id = entry_obs.get(o.observation_id)
        if event_id is None and o.entity_id is not None:
            continue  # a later sighting of an entity whose entry is already evaluated
        applicable = o.object_type in rule.object_types
        confident = o.confidence is None or o.confidence >= rule.min_confidence
        presence_id = presence.get(o.observation_id)
        decision = compatible.get(o.observation_id)
        ambiguous = presence_id is not None and event_id is None
        if event_id is not None and applicable and confident:
            qualifies, reason = True, "applicable object entered a restricted zone"
        elif ambiguous and applicable and confident:
            qualifies, reason = (
                True,
                (
                    "applicable object present in a restricted zone; entity association is "
                    "ambiguous, so identity is unconfirmed"
                ),
            )
        elif not applicable:
            qualifies, reason = False, f"object type '{o.object_type.value}' is not applicable"
        elif not confident:
            qualifies, reason = (
                False,
                (f"confidence {o.confidence} is below min_confidence {rule.min_confidence}"),
            )
        else:
            qualifies, reason = (
                False,
                (
                    "no entry event: association with an entity is ambiguous, so entry cannot be "
                    "established"
                ),
            )
        established, basis, basis_ids = False, None, []
        if qualifies:
            established, basis, basis_ids = _entry_basis(o, tls.get(o.zone), by_entity)
        items.append(
            RestrictedZoneFinding(
                finding_id="pending",
                zone=o.zone,
                observation_id=o.observation_id,
                frame_id=o.frame_id,
                time=o.timestamp,
                object_type=o.object_type,
                confidence=o.confidence,
                entity_id=o.entity_id,
                entry_event_id=event_id,
                qualifies=qualifies,
                reason=reason,
                identity_ambiguous=ambiguous,
                presence_event_id=presence_id,
                compatible_entity_ids=list(decision.compatible_entity_ids) if ambiguous else [],
                ambiguity_reason=decision.reason if ambiguous and decision else None,
                entry_established=established,
                entry_basis=basis,
                entry_basis_observation_ids=basis_ids,
            )
        )
    items.sort(key=lambda f: (f.time, f.observation_id))
    return [f.model_copy(update={"finding_id": f"RZ-{n:03d}"}) for n, f in enumerate(items, 1)]


def _entry_basis(
    o: Observation, tl: ZoneTimeline | None, by_entity: dict[str, list[Observation]]
) -> tuple[bool, str | None, list[str]]:
    """Does the evidence show a transition INTO the zone (entry), or only presence?

    Entry is established when (a) the zone's previous sample was an explicit empty frame and no
    monitoring gap lies between it and this sighting (the object appeared after that frame), or
    (b) the associated entity's latest earlier sighting was in a different zone (it moved in).
    A first-ever frame of the zone, a gap before the sighting, or an unassociated object seen
    elsewhere establish presence only. Entity-less (ambiguous) objects use (a) only: no link to
    another sighting is ever assumed.
    """
    if tl is not None:
        i = next((k for k, s in enumerate(tl.samples) if s.frame_id == o.frame_id), None)
        if i is not None and i > 0:
            prev, iv = tl.samples[i - 1], tl.intervals[i - 1]
            if (
                prev.state is SampleState.OBSERVED_EMPTY
                and iv.kind is not IntervalKind.MONITORING_GAP
            ):
                return (
                    True,
                    (
                        f"zone observed empty at {prev.frame_id}, object present at "
                        f"{o.frame_id}: it appeared in between"
                    ),
                    list(prev.observation_ids),
                )
    if o.entity_id:
        earlier = [x for x in by_entity.get(o.entity_id, []) if x.timestamp < o.timestamp]
        if earlier and earlier[-1].zone is not o.zone:
            last = earlier[-1]
            return (
                True,
                (f"same entity hypothesis last seen in {last.zone.value} at {last.frame_id}"),
                [last.observation_id],
            )
    return False, None, []
