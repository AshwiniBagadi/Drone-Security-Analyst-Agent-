"""Eligibility: may a reasoning finding become a definitive alert?

The engine re-checks every finding against the configuration and the evidence instead of trusting
the finding's own flag, so a hand-built or corrupted finding still cannot slip through. Checks
return ``(SuppressionReason, detail)`` for the first failure, or ``None`` when eligible. Order:
configured zone -> applicable object type -> evidence certainty (not uncertain / low confidence)
-> rule condition (threshold, single entity) -> evidence resolves to real confirmed records.
Candidate events are not an input here at all.
"""

from aeris.alerts.models import SuppressionReason as SR
from aeris.config import PropertyConfig
from aeris.models.common import ObjectType
from aeris.models.event import EventType
from aeris.models.observation import Observation
from aeris.reasoning.models import LoiteringFinding, ReasoningReport, RestrictedZoneFinding

Failure = tuple[SR, str]


def _certain(o: Observation, below: float) -> bool:
    return o.confidence is None or o.confidence >= below


def check_loitering(
    f: LoiteringFinding, report: ReasoningReport, config: PropertyConfig
) -> Failure | None:
    rule = config.monitoring.loitering
    below = config.monitoring.uncertain_confidence_below
    if f.zone not in rule.zones:
        return SR.ZONE_NOT_CONFIGURED, f"{f.zone.value} is not a configured loitering zone"
    if f.object_type is ObjectType.UNKNOWN or f.object_type not in rule.object_types:
        return SR.OBJECT_TYPE_NOT_APPLICABLE, f"{f.object_type.value} is not a loitering object"
    obs = {o.observation_id: o for o in report.observations}
    missing = [i for i in f.observation_ids if i not in obs]
    if missing or f.trigger_observation_id not in obs:
        return (
            SR.MISSING_EVIDENCE,
            f"observations not found: {missing or [f.trigger_observation_id]}",
        )
    low = [i for i in f.observation_ids if not _certain(obs[i], below)]
    if low:
        return SR.LOW_CONFIDENCE, f"uncertain supporting observations: {low}"
    if f.duration_s < rule.threshold_s:
        return SR.BELOW_THRESHOLD, f"{f.duration_s:.0f}s is below the {rule.threshold_s}s threshold"
    dwell = next((e for e in report.events if e.event_id == f.dwell_event_id), None)
    if dwell is None or dwell.type is not EventType.DWELL or f.entity_id not in dwell.entity_ids:
        return SR.MISSING_EVIDENCE, f"confirmed dwell event {f.dwell_event_id} not found"
    return None


def check_restricted(
    f: RestrictedZoneFinding, report: ReasoningReport, config: PropertyConfig
) -> Failure | None:
    rule = config.monitoring.restricted_zone
    below = config.monitoring.uncertain_confidence_below
    if f.zone not in rule.zones:
        return SR.ZONE_NOT_CONFIGURED, f"{f.zone.value} is not a restricted zone"
    if f.object_type is ObjectType.UNKNOWN or f.object_type not in rule.object_types:
        return SR.OBJECT_TYPE_NOT_APPLICABLE, f"{f.object_type.value} is not an applicable object"
    if f.confidence is not None and (f.confidence < rule.min_confidence or f.confidence < below):
        return SR.LOW_CONFIDENCE, f"confidence {f.confidence} is below the configured minimum"
    if not f.qualifies:
        return SR.NOT_QUALIFYING, f"reasoning marked the finding as not qualifying: {f.reason}"
    obs_ids = {o.observation_id for o in report.observations}
    if f.entry_established:
        # an entry claim needs its evidence: the observation(s) that show the transition
        if not f.entry_basis_observation_ids or not set(f.entry_basis_observation_ids) <= obs_ids:
            return SR.MISSING_EVIDENCE, "entry claimed but its basis observations are missing"
    if f.identity_ambiguous:
        # certain presence, unresolved identity: needs a confirmed ZONE_PRESENCE event, no entity
        presence = next((e for e in report.events if e.event_id == f.presence_event_id), None)
        if (
            presence is None
            or presence.type is not EventType.ZONE_PRESENCE
            or presence.zone is not f.zone
            or f.observation_id not in presence.observation_ids
            or f.observation_id not in obs_ids
            or f.entity_id is not None
            or not f.compatible_entity_ids
        ):
            return SR.MISSING_EVIDENCE, f"confirmed presence event {f.presence_event_id} not found"
        return None
    if f.entry_event_id is None or f.entity_id is None:
        return SR.MISSING_EVIDENCE, "no confirmed entry event or entity for this finding"
    entry = next((e for e in report.events if e.event_id == f.entry_event_id), None)
    if (
        entry is None
        or entry.type is not EventType.ZONE_ENTRY
        or entry.zone is not f.zone
        or f.observation_id not in obs_ids
    ):
        return SR.MISSING_EVIDENCE, f"confirmed entry event {f.entry_event_id} not found"
    return None
