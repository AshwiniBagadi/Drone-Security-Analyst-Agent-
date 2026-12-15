"""Shared building blocks for all AERIS data models.

Conventions
- Every timestamp is a timezone-aware ``datetime`` stored in **UTC** (``UtcDatetime``). Naive
  timestamps are rejected; an aware timestamp with another offset (e.g. ``+05:30``) is converted
  to the same instant in UTC. Local time is for display and local-time rules only
  (see ``aeris.timeutil`` and the property timezone in ``aeris.config``).
- ``None`` always means "unknown / not reported". It is never replaced by a guessed value.
- Models are frozen and reject unknown fields, so typos in data files fail loudly.
"""

from datetime import UTC, datetime
from enum import StrEnum
from typing import Annotated

from pydantic import AfterValidator, AwareDatetime, BaseModel, ConfigDict, Field, StringConstraints


def _to_utc(value: datetime) -> datetime:
    return value.astimezone(UTC)


# Aware input only (naive is rejected); the stored value is always the same instant in UTC.
UtcDatetime = Annotated[AwareDatetime, AfterValidator(_to_utc)]

Id = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)]
NonEmptyStr = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)]
Confidence = Annotated[float, Field(ge=0.0, le=1.0)]


class AerisModel(BaseModel):
    """Base class: immutable, strict about unknown fields."""

    model_config = ConfigDict(extra="forbid", frozen=True)


class Zone(StrEnum):
    """The four monitored areas of the simulated property."""

    PARKING_LOT = "parking_lot"
    MAIN_GATE = "main_gate"
    WAREHOUSE = "warehouse"
    GARAGE = "garage"


class ObjectType(StrEnum):
    """Coarse object category.

    ``VEHICLE`` = clearly a vehicle but the kind cannot be told (e.g. partly out of frame).
    ``UNKNOWN`` = something was detected but even its category is undeterminable.
    """

    PERSON = "person"
    CAR = "car"
    SUV = "suv"
    TRUCK = "truck"
    VAN = "van"
    VEHICLE = "vehicle"
    UNKNOWN = "unknown"


class ObjectAction(StrEnum):
    """What the object is doing in one frame. ``None`` on a model means 'not determinable'."""

    ENTERING = "entering"
    EXITING = "exiting"
    MOVING = "moving"
    STATIONARY = "stationary"


class Visibility(StrEnum):
    """How much of the object is visible. ``None`` on a model means 'not stated'."""

    FULL = "full"
    PARTIAL = "partial"


class ObjectAttributes(AerisModel):
    """Descriptive attributes of an object. ``None`` = unknown, never a guess."""

    color: NonEmptyStr | None = None
    make: NonEmptyStr | None = None
    model: NonEmptyStr | None = None
    plate: NonEmptyStr | None = None
