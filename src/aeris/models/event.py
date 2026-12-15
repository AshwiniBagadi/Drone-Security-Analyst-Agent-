"""Event: a meaningful activity inferred from observations."""

from datetime import datetime
from enum import StrEnum
from typing import Self

from pydantic import Field, model_validator

from aeris.models.common import AerisModel, Confidence, Id, NonEmptyStr, UtcDatetime, Zone


class EventType(StrEnum):
    ZONE_ENTRY = "zone_entry"  # object first observed in a zone
    ZONE_EXIT = "zone_exit"  # object no longer observed in a zone
    DWELL = "dwell"  # object observed in a zone across >= 2 observations
    ZONE_EMPTY_PERIOD = "zone_empty_period"  # consecutive EMPTY observations in one zone
    # A certain detection whose entity association is ambiguous: the object is certainly there
    # (that is established by the observation), but which entity it is - and therefore whether it
    # is a new arrival - is not. Carries no entity; never an entry, exit or dwell.
    ZONE_PRESENCE = "zone_presence"


class EventTiming(StrEnum):
    """What ``[start_time, end_time]`` means. Evidence timestamps are kept; no exact real-world
    boundary is claimed that sampled observations cannot support.

    - ``FIRST_SEEN``: start == end == first sighting. The real entry was *no later than* this.
    - ``WITHIN_WINDOW``: the transition happened *somewhere inside* the window (exit: last
      sighting .. first frame confirming absence).
    - ``SAMPLED_SPAN``: first..last sample; the state held at every sample and samples were close
      enough (within the configured tolerance) to treat it as continuous between them.
    - ``ESTIMATED_SPAN``: same span, but samples were too far apart to show continuity. It is an
      estimate and must not by itself support a definitive alert.
    """

    FIRST_SEEN = "first_seen"
    WITHIN_WINDOW = "within_window"
    SAMPLED_SPAN = "sampled_span"
    ESTIMATED_SPAN = "estimated_span"


# Which timing meanings are legal for each event type (shared with the annotation schema).
ALLOWED_TIMING: dict[EventType, frozenset[EventTiming]] = {
    EventType.ZONE_ENTRY: frozenset({EventTiming.FIRST_SEEN}),
    EventType.ZONE_EXIT: frozenset({EventTiming.WITHIN_WINDOW}),
    EventType.DWELL: frozenset({EventTiming.SAMPLED_SPAN, EventTiming.ESTIMATED_SPAN}),
    # Emptiness is only claimed between samples no further apart than the gap limit, so an
    # empty period can never be an estimate across a monitoring gap.
    EventType.ZONE_EMPTY_PERIOD: frozenset({EventTiming.SAMPLED_SPAN}),
    EventType.ZONE_PRESENCE: frozenset({EventTiming.SAMPLED_SPAN}),  # one sample, start == end
}


def check_event_shape(
    type_: EventType, timing: EventTiming, start: datetime, end: datetime, has_entities: bool
) -> None:
    """Raise ValueError if the combination of type, timing, times and entities is illegal."""
    if end < start:
        raise ValueError("end_time must not be earlier than start_time")
    if timing not in ALLOWED_TIMING[type_]:
        raise ValueError(f"timing '{timing.value}' is not valid for {type_.value}")
    if type_ is EventType.ZONE_ENTRY and start != end:
        raise ValueError("a zone_entry is a single first-seen instant (start_time == end_time)")
    if type_ is EventType.ZONE_PRESENCE:
        if start != end:
            raise ValueError("a zone_presence is a single sample (start_time == end_time)")
        if has_entities:
            raise ValueError("a zone_presence has an unresolved identity: it carries no entity")
    elif type_ is EventType.ZONE_EMPTY_PERIOD:
        if has_entities:
            raise ValueError("an empty period involves no entities")
    elif not has_entities:
        raise ValueError(f"{type_.value} requires at least one entity")


class Event(AerisModel):
    """An inferred interval backed by observations. Evidence timestamps are preserved.

    Events are behaviour-neutral facts ("a person dwelled at the gate"); whether they matter is
    decided by alert rules, which live in configuration (``aeris.config``), not here. ``timing``
    says how far ``start_time``/``end_time`` can be trusted (see ``EventTiming``). An empty period
    must never bridge a monitoring gap, because missing data is not evidence of emptiness.
    """

    event_id: Id
    type: EventType
    zone: Zone
    start_time: UtcDatetime
    end_time: UtcDatetime
    timing: EventTiming
    entity_ids: list[Id] = Field(default_factory=list)
    observation_ids: list[Id] = Field(min_length=1)  # evidence; every event is traceable
    confidence: Confidence | None = None
    summary: NonEmptyStr | None = None

    @model_validator(mode="after")
    def _consistent(self) -> Self:
        check_event_shape(
            self.type, self.timing, self.start_time, self.end_time, bool(self.entity_ids)
        )
        return self
