"""Result types of the reasoning stage. One type per concept; none is merged into another.

- ``AssociationDecision``  : why an observation was (not) linked to an entity hypothesis.
- ``ZoneSample/Interval/Timeline`` : what the system can establish about a zone over time.
- ``Visit``                : one entity's continuous stay in one zone (input to events).
- ``EventEvidence``        : the audit trail of an ``Event`` (frames, times, caveats).
- ``LoiteringFinding`` / ``RestrictedZoneFinding`` : rule conditions met by events. They are NOT
  alerts; the alert stage (later) turns findings into alerts.
Domain models (``Entity``, ``Event``, ``Observation``, ``MonitoringGap``) are reused unchanged.
"""

from datetime import datetime
from enum import StrEnum

from pydantic import Field

from aeris.models.common import AerisModel, Confidence, Id, ObjectType, UtcDatetime, Zone
from aeris.models.entity import Entity
from aeris.models.event import Event, EventTiming, EventType
from aeris.models.observation import Observation

# ----------------------------------------------------------------------------- association


class AssociationOutcome(StrEnum):
    NEW_ENTITY = "new_entity"  # no compatible candidate: a new hypothesis starts
    ATTRIBUTE_MATCH = "attribute_match"  # type + shared, non-conflicting attribute value(s)
    CONTINUITY_MATCH = "continuity_match"  # no shared attributes, but same zone, close in time
    AMBIGUOUS = "ambiguous"  # several candidates: entity left unset (never forced)
    NOT_ASSOCIABLE = "not_associable"  # uncertain or unknown-type observation: never associated


class RejectedCandidate(AerisModel):
    entity_id: Id
    reason: str


class AssociationDecision(AerisModel):
    observation_id: Id
    frame_id: Id
    outcome: AssociationOutcome
    entity_id: Id | None = None  # set unless AMBIGUOUS / NOT_ASSOCIABLE
    compatible_entity_ids: list[Id] = Field(default_factory=list)  # more than 1 => AMBIGUOUS
    rejected: list[RejectedCandidate] = Field(default_factory=list)
    supporting_observation_ids: list[Id] = Field(default_factory=list)  # earlier sightings linked
    reason: str


# ----------------------------------------------------------------------------- zone state


class SampleState(StrEnum):
    OBJECTS_OBSERVED = "objects_observed"  # >= 1 certain detection (says nothing about absence)
    OBSERVED_EMPTY = "observed_empty"  # explicit empty observation
    UNCERTAIN = "uncertain"  # only uncertain detections: neither empty nor confirmed present
    INCONCLUSIVE = "inconclusive"  # frame received but perception concluded nothing


class IntervalKind(StrEnum):
    EMPTY_SPAN = "empty_span"  # both ends observed empty, close enough, no unobserved gap
    MONITORING_GAP = "monitoring_gap"  # silence longer than the gap limit: nothing is known
    UNRESOLVED = "unresolved"  # between two samples: no claim is made


class ZoneStateKind(StrEnum):
    NEVER_OBSERVED = "never_observed"
    OBJECTS_OBSERVED = "objects_observed"
    OBSERVED_EMPTY = "observed_empty"  # at a sampled instant
    EMPTY_BETWEEN_SAMPLES = "empty_between_samples"  # inside an EMPTY_SPAN
    UNCERTAIN = "uncertain"
    INCONCLUSIVE = "inconclusive"
    MONITORING_GAP = "monitoring_gap"
    UNKNOWN = "unknown"  # unresolved interval, or before the first / after the last frame


class ZoneSample(AerisModel):
    zone: Zone
    frame_id: Id
    timestamp: UtcDatetime
    state: SampleState
    observation_ids: list[Id] = Field(default_factory=list)


class ZoneInterval(AerisModel):
    zone: Zone
    start_time: UtcDatetime
    end_time: UtcDatetime
    start_frame_id: Id
    end_frame_id: Id
    kind: IntervalKind
    gap_id: Id | None = None  # the zone gap, for MONITORING_GAP
    drone_gap_ids: list[Id] = Field(default_factory=list)  # overlapping drone-wide gaps


class ZoneStateAt(AerisModel):
    zone: Zone
    at: UtcDatetime
    kind: ZoneStateKind
    frame_ids: list[Id] = Field(default_factory=list)  # the frames the answer rests on


class ZoneTimeline(AerisModel):
    zone: Zone
    never_observed: bool
    samples: list[ZoneSample] = Field(default_factory=list)  # chronological
    intervals: list[ZoneInterval] = Field(default_factory=list)  # between consecutive samples

    def state_at(self, moment: datetime) -> ZoneStateAt:
        """What can be established at ``moment``. Never answers 'empty' without evidence."""

        def answer(kind: ZoneStateKind, *frame_ids: str) -> ZoneStateAt:
            return ZoneStateAt(zone=self.zone, at=moment, kind=kind, frame_ids=list(frame_ids))

        if self.never_observed:
            return answer(ZoneStateKind.NEVER_OBSERVED)
        for s in self.samples:
            if s.timestamp == moment:
                kind = {
                    SampleState.OBJECTS_OBSERVED: ZoneStateKind.OBJECTS_OBSERVED,
                    SampleState.OBSERVED_EMPTY: ZoneStateKind.OBSERVED_EMPTY,
                    SampleState.UNCERTAIN: ZoneStateKind.UNCERTAIN,
                    SampleState.INCONCLUSIVE: ZoneStateKind.INCONCLUSIVE,
                }[s.state]
                return answer(kind, s.frame_id)
        for iv in self.intervals:
            if iv.start_time < moment < iv.end_time:
                ends = (iv.start_frame_id, iv.end_frame_id)
                if iv.kind is IntervalKind.EMPTY_SPAN:
                    return answer(ZoneStateKind.EMPTY_BETWEEN_SAMPLES, *ends)
                if iv.kind is IntervalKind.MONITORING_GAP:
                    return answer(ZoneStateKind.MONITORING_GAP, *ends)
                return answer(ZoneStateKind.UNKNOWN, *ends)
        return answer(ZoneStateKind.UNKNOWN)  # before the first or after the last frame


# ----------------------------------------------------------------------------- visits


class ExitStatus(StrEnum):
    CONFIRMED = "confirmed"  # first following empty frame found: exit within a window
    NO_CONFIRMING_FRAME = "no_confirming_frame"  # no later empty frame in the zone
    GAP_BEFORE_CONFIRMATION = "gap_before_confirmation"  # a monitoring gap came first: unknown
    RESIGHTED = "resighted"  # entity seen again before any confirming frame


class Visit(AerisModel):
    """An entity's stay in one zone, built only from its own sightings."""

    visit_id: Id
    entity_id: Id
    zone: Zone
    observation_ids: list[Id] = Field(min_length=1)
    frame_ids: list[Id] = Field(min_length=1)
    first_seen: UtcDatetime
    last_seen: UtcDatetime
    dwell_timing: EventTiming | None = None  # None for a single sighting
    exit_status: ExitStatus
    exit_frame_id: Id | None = None
    exit_observation_id: Id | None = None


# ----------------------------------------------------------------------------- evidence


class EventEvidence(AerisModel):
    event_id: Id
    rule: str  # which inference produced it
    frame_ids: list[Id]  # chronological
    frame_timestamps: list[UtcDatetime]  # same order (UTC)
    observation_ids: list[Id]
    local_start: str  # property-local wall clock (display only)
    local_end: str
    spans_local_midnight: bool
    timing_note: str  # what start/end mean for this event
    caveats: list[str] = Field(default_factory=list)  # uncertainty / gaps that affect it
    overlapping_gap_ids: list[Id] = Field(default_factory=list)


# ----------------------------------------------------------------------------- candidates


class CandidateType(StrEnum):
    """What the uncertain evidence *might* mean. None of these is a confirmed event."""

    POSSIBLE_ZONE_ENTRY = "possible_zone_entry"
    POSSIBLE_ZONE_EXIT = "possible_zone_exit"
    POSSIBLE_DWELL = "possible_dwell"
    POSSIBLE_PRESENCE = "possible_presence"  # a single sighting whose identity is unresolved

    @property
    def event_type(self) -> EventType | None:
        """The confirmed ``EventType`` this candidate would be if it were confirmed."""
        return {
            CandidateType.POSSIBLE_ZONE_ENTRY: EventType.ZONE_ENTRY,
            CandidateType.POSSIBLE_ZONE_EXIT: EventType.ZONE_EXIT,
            CandidateType.POSSIBLE_DWELL: EventType.DWELL,
        }.get(self)


class UncertaintyReason(StrEnum):
    LOW_CONFIDENCE = "low_confidence"  # perception confidence below the uncertainty threshold
    AMBIGUOUS_ASSOCIATION = "ambiguous_association"  # several entity hypotheses fit equally


class CandidateEvent(AerisModel):
    """A possible interpretation supported by some evidence - deliberately NOT an ``Event``.

    It lives in its own collection, has its own id space (``CAND-nnn``), and nothing in the
    alert stage reads it. ``min_observation_confidence`` is the lowest ordinal confidence label
    that perception attached to the supporting observations; it is not a calibrated probability.
    """

    candidate_id: Id
    candidate_type: CandidateType
    zone: Zone
    object_type: ObjectType | None = None
    entity_hypothesis_ids: list[Id] = Field(default_factory=list)  # compatible entities, if any
    observation_ids: list[Id] = Field(min_length=1)
    frame_ids: list[Id] = Field(min_length=1)
    frame_timestamps: list[UtcDatetime] = Field(min_length=1)
    start_time: UtcDatetime
    end_time: UtcDatetime
    timing: EventTiming
    local_start: str
    local_end: str
    uncertainty_reasons: list[UncertaintyReason] = Field(min_length=1)
    uncertainty_detail: str  # why the evidence is uncertain
    not_confirmed_because: str  # why this was not turned into a confirmed event
    min_observation_confidence: Confidence | None = None  # ordinal indicator, not a probability
    caveats: list[str] = Field(default_factory=list)  # gap / grouping caveats
    overlapping_gap_ids: list[Id] = Field(default_factory=list)
    summary: str


# ----------------------------------------------------------------------------- rule findings


class LoiteringFinding(AerisModel):
    finding_id: Id
    entity_id: Id
    zone: Zone
    object_type: ObjectType
    dwell_event_id: Id
    trigger_observation_id: Id
    trigger_frame_id: Id
    trigger_time: UtcDatetime
    run_start_time: UtcDatetime
    duration_s: float  # first sighting of the run -> trigger sighting (never extrapolated)
    threshold_s: int
    observation_ids: list[Id]


class RestrictedZoneFinding(AerisModel):
    finding_id: Id
    zone: Zone
    observation_id: Id
    frame_id: Id
    time: UtcDatetime
    object_type: ObjectType
    confidence: Confidence | None = None
    entity_id: Id | None = None
    entry_event_id: Id | None = None
    qualifies: bool
    reason: str
    # Identity ambiguity (certain detection, several equally good entity hypotheses): the finding
    # is supported by a confirmed ZONE_PRESENCE event instead of an entry event, entity_id stays
    # unset, and the compatible hypotheses are preserved here, never merged.
    identity_ambiguous: bool = False
    presence_event_id: Id | None = None
    compatible_entity_ids: list[Id] = Field(default_factory=list)
    ambiguity_reason: str | None = None
    # Entry vs presence. ``entry_established`` is True only if the evidence shows a transition INTO
    # the zone: the zone's previous sample was an explicit empty frame (no monitoring gap between),
    # or the associated entity was last seen in another zone. Otherwise the finding establishes
    # presence at this observation only; when or whether the object crossed in is unknown.
    entry_established: bool = False
    entry_basis: str | None = None
    entry_basis_observation_ids: list[Id] = Field(default_factory=list)


# ----------------------------------------------------------------------------- report


class ReasoningSummary(AerisModel):
    entities: int
    associated_observations: int  # observations that carry an entity_id
    ambiguous_observations: int
    not_associable_observations: int
    visits: int
    events: dict[str, int]  # per EventType value
    monitoring_gaps_seen: int
    loitering_findings: int
    restricted_zone_findings: int
    restricted_zone_qualifying: int
    candidate_events: int = 0


class ReasoningReport(AerisModel):
    summary: ReasoningSummary
    entities: list[Entity]
    observations: list[Observation]  # perception output with entity_id where associated
    decisions: list[AssociationDecision]
    timelines: list[ZoneTimeline]  # one per zone
    visits: list[Visit]
    events: list[Event]  # chronological, ids EV-001...
    evidence: list[EventEvidence]  # one per event
    loitering_findings: list[LoiteringFinding]
    restricted_zone_findings: list[RestrictedZoneFinding]
    candidate_events: list[CandidateEvent] = Field(default_factory=list)  # NOT confirmed events

    def evidence_for(self, event_id: str) -> EventEvidence:
        return next(e for e in self.evidence if e.event_id == event_id)

    def timeline(self, zone: Zone) -> ZoneTimeline:
        return next(t for t in self.timelines if t.zone is zone)
