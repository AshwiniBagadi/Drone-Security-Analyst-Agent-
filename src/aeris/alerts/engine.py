"""Alert generation from reasoning findings, with de-duplication and incident identity.

Input is a ``ReasoningReport``; the engine never looks at raw frames, never infers events and never
reads candidate events. Per finding: eligibility (``eligibility.py``) -> incident decision ->
alert or suppression record.

Incident identity: ``(rule, zone, entity)``. For a finding whose key already has an incident:
- ONGOING / REPEATED EVIDENCE: no confirmed exit of that entity since the incident began and the
  finding is at most ``alerts.cooldown_s`` after the incident's latest evidence -> suppressed as a
  duplicate; the incident's ``last_occurrence`` and ``occurrence_count`` advance.
- RESOLVED / ENDED: a confirmed zone-exit event of that entity in that zone starts at or after the
  incident's trigger and ends no later than the finding -> a genuinely new incident.
- COOLDOWN ELAPSED: no confirmed end, but more than ``cooldown_s`` of silence since the latest
  evidence -> a new incident (the reason says the end was not confirmed).
Different entities or zones never merge, however similar the objects are. An alert whose entity
is ambiguous (confirmed ZONE_PRESENCE, identity unconfirmed) has no entity id, forms its own
incident family per (rule, zone, object type), is medium severity and requires manual review; with
no entity no exit can end it, so only the cooldown separates incidents.
"""

from collections import Counter
from dataclasses import dataclass, field
from datetime import datetime

from aeris.alerts.eligibility import check_loitering, check_restricted
from aeris.alerts.models import (
    AlertRecord,
    AlertReport,
    AlertStatus,
    AlertSummary,
    StatusChange,
    SuppressedAlert,
    SuppressionReason,
)
from aeris.alerts.severity import classify
from aeris.config import PropertyConfig
from aeris.models.alert import Alert
from aeris.models.common import Zone
from aeris.models.event import Event, EventType
from aeris.reasoning.models import LoiteringFinding, ReasoningReport, RestrictedZoneFinding
from aeris.timeutil import to_local

LOITERING = "loitering"
RESTRICTED = "restricted_zone_entry"
PRESENCE = "restricted_zone_presence"
_RECOMMENDATION = "Review the referenced frames; verify the area on site if warranted."


@dataclass
class _Candidate:
    """A finding that passed eligibility, normalised so both rules share one code path."""

    rule_id: str
    finding_id: str
    zone: Zone
    entity_id: str | None  # None = identity unconfirmed (never a made-up id)
    time: datetime
    frame_id: str
    observation_id: str
    observation_ids: list[str]
    event_ids: list[str]
    message: str
    reason: str
    caveat_event_id: str
    object_type: str = ""
    compatible_entity_ids: list[str] = field(default_factory=list)
    ambiguity_reason: str | None = None
    ambiguity_candidate_ids: list[str] = field(default_factory=list)

    @property
    def identity_confirmed(self) -> bool:
        return self.entity_id is not None


@dataclass
class _Incident:
    incident_id: str
    key: tuple[str, str, str]
    alert_id: str
    first: datetime
    last: datetime
    count: int = 1
    repeats: list[str] = field(default_factory=list)


def generate_alerts(report: ReasoningReport, config: PropertyConfig) -> AlertReport:
    obs = {o.observation_id: o for o in report.observations}
    suppressed: list[SuppressedAlert] = []
    eligible: list[_Candidate] = []

    def refuse(rule, f, frame_id, time, failure, zone):
        reason, detail = failure
        suppressed.append(
            SuppressedAlert(
                finding_id=f.finding_id, rule_id=rule, zone=zone, frame_id=frame_id, time=time,
                reason=reason, detail=detail,
            )
        )  # fmt: skip

    for lf in report.loitering_findings:
        failure = check_loitering(lf, report, config)
        if failure:
            refuse(LOITERING, lf, lf.trigger_frame_id, lf.trigger_time, failure, lf.zone)
        else:
            eligible.append(_loitering_candidate(lf, config))
    for rf in report.restricted_zone_findings:
        failure = check_restricted(rf, report, config)
        if failure:
            refuse(RESTRICTED, rf, rf.frame_id, rf.time, failure, rf.zone)
        else:
            eligible.append(_restricted_candidate(rf, config, report))

    eligible.sort(key=lambda c: (c.time, c.rule_id, c.finding_id))
    exits = [e for e in report.events if e.type is EventType.ZONE_EXIT]
    cooldown = config.alerts.cooldown_s
    records: dict[str, AlertRecord] = {}
    incidents: dict[tuple[str, str, str], _Incident] = {}  # latest incident per key
    every: dict[str, _Incident] = {}
    for c in eligible:
        # unresolved identities form their own incident family, per object type (never merged
        # with an identified entity's incident)
        key = (c.rule_id, c.zone.value, c.entity_id or f"unresolved:{c.object_type}")
        prior = incidents.get(key)
        why = "first occurrence of this incident key"
        if prior is not None:
            ended = _ended_by(prior, exits, c)
            if ended is None and (c.time - prior.last).total_seconds() <= cooldown:
                prior.last, prior.count = c.time, prior.count + 1
                prior.repeats.append(c.finding_id)
                suppressed.append(
                    SuppressedAlert(
                        finding_id=c.finding_id, rule_id=c.rule_id, zone=c.zone,
                        frame_id=c.frame_id, time=c.time,
                        reason=SuppressionReason.DUPLICATE_INCIDENT,
                        detail=f"repeated evidence of ongoing incident {prior.incident_id} "
                        f"(within the {cooldown}s cooldown, no confirmed end)",
                        duplicate_of_alert_id=prior.alert_id, incident_id=prior.incident_id,
                    )
                )  # fmt: skip
                continue
            why = (
                f"previous incident {prior.incident_id} ended: confirmed exit {ended.event_id}"
                if ended is not None
                else f"previous incident {prior.incident_id} had no evidence for more than "
                f"{cooldown}s (cooldown elapsed); its end was not confirmed"
            )
        n = len(records) + 1
        inc = _Incident(f"INC-{n:03d}", key, f"ALR-{n:03d}", c.time, c.time)
        incidents[key] = every[inc.incident_id] = inc
        records[inc.incident_id] = _build(c, inc, why, report, obs, config)

    final = []
    for inc_id, rec in records.items():
        inc = every[inc_id]
        ended_ev = _ended_by(inc, exits, None)
        final.append(
            rec.model_copy(
                update={
                    "last_occurrence": inc.last,
                    "occurrence_count": inc.count,
                    "repeat_finding_ids": inc.repeats,
                    "condition_ended_event_id": ended_ev.event_id if ended_ev else None,
                    "condition_ended_at": ended_ev.end_time if ended_ev else None,
                }
            )
        )
    suppressed.sort(key=lambda s: (s.time, s.rule_id, s.finding_id))
    return AlertReport(
        summary=_summary(final, suppressed, report),
        alerts=final,
        suppressed=suppressed,
        confirmed_events=report.events,
        candidate_events=report.candidate_events,
        loitering_findings=report.loitering_findings,
        restricted_zone_findings=report.restricted_zone_findings,
    )


def _ended_by(inc: _Incident, exits: list[Event], c: _Candidate | None) -> Event | None:
    """Earliest confirmed exit of the incident's entity from its zone after the incident began
    (and, when a later finding ``c`` is given, no later than that finding)."""
    rule, zone, entity = inc.key
    if entity.startswith("unresolved:"):
        return None  # no entity, so no exit can be attributed: only the cooldown ends it
    hits = [
        e
        for e in exits
        if e.zone.value == zone
        and entity in e.entity_ids
        and e.start_time >= inc.first
        and (c is None or e.end_time <= c.time)
    ]
    return min(hits, key=lambda e: (e.end_time, e.event_id)) if hits else None


def _local(t: datetime, config: PropertyConfig) -> str:
    return to_local(t, config.timezone).strftime("%Y-%m-%d %H:%M local")


def _loitering_candidate(f: LoiteringFinding, config: PropertyConfig) -> _Candidate:
    rule = config.monitoring.loitering
    return _Candidate(
        LOITERING, f.finding_id, f.zone, f.entity_id, f.trigger_time, f.trigger_frame_id,
        f.trigger_observation_id, list(f.observation_ids), [f.dwell_event_id],
        f"Loitering in {f.zone.value}: a {f.object_type.value} (entity hypothesis "
        f"{f.entity_id}) was seen continuously for {f.duration_s:.0f}s (threshold "
        f"{rule.threshold_s}s); condition first met at {f.trigger_frame_id}, "
        f"{_local(f.trigger_time, config)}.",
        f"continuous presence of {f.duration_s:.0f}s >= {rule.threshold_s}s with sightings at "
        f"most {rule.max_sighting_spacing_s}s apart (dwell event {f.dwell_event_id})",
        f.dwell_event_id,
    )  # fmt: skip


def _restricted_candidate(
    f: RestrictedZoneFinding, config: PropertyConfig, report: ReasoningReport
) -> _Candidate:
    """Entry claim only when the finding establishes a transition; otherwise presence only."""
    entry = f.entry_established
    rule = RESTRICTED if entry else PRESENCE
    when = _local(f.time, config)
    kind = f.object_type.value
    conf = "not scored" if f.confidence is None else f.confidence
    if entry:
        where = (
            f"A {kind} entered restricted zone {f.zone.value}: {f.entry_basis} "
            f"(observed at {f.frame_id}, {when})."
        )
    else:
        where = (
            f"A {kind} was observed inside restricted zone {f.zone.value} at {f.frame_id}, "
            f"{when}. Entry into the zone is not established: nothing observed shows the zone "
            "empty or the object elsewhere beforehand."
        )
    basis_ids = list(f.entry_basis_observation_ids) if entry else []
    if f.identity_ambiguous:
        assert f.presence_event_id is not None  # guaranteed by eligibility
        cands = [
            c.candidate_id for c in report.candidate_events if f.observation_id in c.observation_ids
        ]
        head = "Restricted-zone entry detected." if entry else "Restricted-zone presence detected."
        return _Candidate(
            rule, f.finding_id, f.zone, None, f.time, f.frame_id, f.observation_id,
            [*basis_ids, f.observation_id], [f.presence_event_id],
            f"{head} {where} Its identity could not be confidently associated with a known "
            f"entity (compatible hypotheses {f.compatible_entity_ids} were not merged). Identity "
            "is unconfirmed and manual review is required.",
            f"a {kind} was confirmed present in restricted zone {f.zone.value} (presence event "
            f"{f.presence_event_id}, confidence {conf}); "
            + (f"entry basis: {f.entry_basis}; " if entry else "entry is not established; ")
            + "which entity it is cannot be decided",
            f.presence_event_id, kind, list(f.compatible_entity_ids), f.ambiguity_reason, cands,
        )  # fmt: skip
    assert f.entity_id is not None and f.entry_event_id is not None  # guaranteed by eligibility
    head = "Restricted-zone entry" if entry else "Restricted-zone presence"
    return _Candidate(
        rule, f.finding_id, f.zone, f.entity_id, f.time, f.frame_id, f.observation_id,
        [*basis_ids, f.observation_id], [f.entry_event_id],
        f"{head}: {where} Entity hypothesis {f.entity_id}.",
        f"a {kind} with confidence {conf} "
        + ("entered" if entry else "was observed inside")
        + f" restricted zone {f.zone.value} (first-seen event {f.entry_event_id})"
        + (f"; entry basis: {f.entry_basis}" if entry else "; entry not established"),
        f.entry_event_id, kind,
    )  # fmt: skip


def _build(
    c: _Candidate, inc: _Incident, why: str, report: ReasoningReport, obs: dict, config
) -> AlertRecord:
    severity, rationale = classify(c.rule_id, config, c.identity_confirmed)
    frames: dict[str, datetime] = {}
    for oid in c.observation_ids:
        frames.setdefault(obs[oid].frame_id, obs[oid].timestamp)
    frame_ids = [f for f, _ in sorted(frames.items(), key=lambda kv: (kv[1], kv[0]))]
    evidence = next(e for e in report.evidence if e.event_id == c.caveat_event_id)
    caveats = list(evidence.caveats)
    alert = Alert(
        alert_id=inc.alert_id,
        rule_id=c.rule_id,
        severity=severity,
        timestamp=c.time,
        zone=c.zone,
        message=c.message,
        recommendation=_RECOMMENDATION,
        event_ids=c.event_ids,
        gap_ids=evidence.overlapping_gap_ids,
        entity_ids=[c.entity_id] if c.entity_id else [],
    )
    return AlertRecord(
        alert=alert,
        incident_id=inc.incident_id,
        incident_key="|".join(inc.key),
        finding_id=c.finding_id,
        trigger_frame_id=c.frame_id,
        trigger_observation_id=c.observation_id,
        first_occurrence=c.time,
        last_occurrence=c.time,
        occurrence_count=1,
        observation_ids=c.observation_ids,
        frame_ids=frame_ids,
        reason=c.reason,
        new_incident_because=why,
        severity_rationale=rationale,
        identity_confirmed=c.identity_confirmed,
        requires_manual_review=not c.identity_confirmed,
        review_reason=None if c.identity_confirmed else _review_reason(c),
        compatible_entity_ids=c.compatible_entity_ids,
        ambiguity_candidate_ids=c.ambiguity_candidate_ids,
        evidence_caveats=caveats,
        history=[StatusChange(status=AlertStatus.NEW, at=c.time, note="created by rule")],
    )


def _review_reason(c: _Candidate) -> str:
    return (
        "identity unconfirmed: entity association is ambiguous"
        + (f" ({c.ambiguity_reason})" if c.ambiguity_reason else "")
        + "; the presence itself is a confirmed event, but a person must decide who or what it is"
    )


def _summary(
    alerts: list[AlertRecord], suppressed: list[SuppressedAlert], report: ReasoningReport
) -> AlertSummary:
    return AlertSummary(
        alerts=len(alerts),
        by_rule=dict(Counter(a.alert.rule_id for a in alerts)),
        by_severity=dict(Counter(a.alert.severity.value for a in alerts)),
        review_required=sum(1 for a in alerts if a.requires_manual_review),
        suppressed=len(suppressed),
        suppressed_by_reason=dict(Counter(s.reason.value for s in suppressed)),
        candidate_events_preserved=len(report.candidate_events),
    )
