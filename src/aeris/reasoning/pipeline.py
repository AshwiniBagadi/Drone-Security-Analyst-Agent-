"""Reasoning entry point: ``IngestionReport`` + ``PerceptionReport`` -> ``ReasoningReport``.

Pure and deterministic (no clock, randomness or I/O). Order: association -> zone timelines ->
visits -> events (+ evidence) -> candidates (uncertain, kept separate) -> rule findings.
Quarantined, rejected and missing frames never reach this stage, so they cannot become
sightings or empty samples.
"""

from collections import Counter

from aeris.config import PropertyConfig
from aeris.ingestion.models import IngestionReport
from aeris.perception.pipeline import PerceptionReport
from aeris.reasoning.association import associate
from aeris.reasoning.candidates import infer_candidates
from aeris.reasoning.events import infer_events
from aeris.reasoning.models import AssociationOutcome, ReasoningReport, ReasoningSummary
from aeris.reasoning.rules import loitering_findings, restricted_zone_findings
from aeris.reasoning.visits import build_visits
from aeris.reasoning.zone_state import build_timelines


def reason(
    ingestion: IngestionReport, perception: PerceptionReport, config: PropertyConfig
) -> ReasoningReport:
    below = config.monitoring.uncertain_confidence_below
    assoc = associate(list(perception.observations), config)
    timelines = build_timelines(ingestion, perception, below)
    visits = build_visits(
        assoc.entities,
        assoc.observations,
        timelines,
        config.monitoring.loitering.max_sighting_spacing_s,
    )
    ev = infer_events(visits, timelines, assoc.observations, assoc.decisions, ingestion, config)
    loitering = loitering_findings(
        visits, assoc.entities, assoc.observations, ev.dwell_event_by_visit, config
    )
    restricted = restricted_zone_findings(
        ev.events,
        ev.entry_event_by_visit,
        assoc.observations,
        config,
        ev.presence_event_by_obs,
        assoc.decisions,
        timelines,
    )
    candidates = infer_candidates(assoc.observations, assoc.decisions, timelines, ingestion, config)
    outcomes = Counter(d.outcome for d in assoc.decisions)
    summary = ReasoningSummary(
        entities=len(assoc.entities),
        associated_observations=sum(1 for o in assoc.observations if o.entity_id),
        ambiguous_observations=outcomes[AssociationOutcome.AMBIGUOUS],
        not_associable_observations=outcomes[AssociationOutcome.NOT_ASSOCIABLE],
        visits=len(visits),
        events=dict(Counter(e.type.value for e in ev.events)),
        monitoring_gaps_seen=len(ingestion.gaps),
        loitering_findings=len(loitering),
        restricted_zone_findings=len(restricted),
        restricted_zone_qualifying=sum(1 for f in restricted if f.qualifies),
        candidate_events=len(candidates),
    )
    return ReasoningReport(
        summary=summary,
        entities=assoc.entities,
        observations=assoc.observations,
        decisions=assoc.decisions,
        timelines=timelines,
        visits=visits,
        events=ev.events,
        evidence=ev.evidence,
        loitering_findings=loitering,
        restricted_zone_findings=restricted,
        candidate_events=candidates,
    )
