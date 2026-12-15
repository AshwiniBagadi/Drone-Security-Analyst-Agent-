"""TelemetrySample: one drone state report."""

from typing import Annotated, Self

from pydantic import Field, model_validator

from aeris.models.common import AerisModel, Id, UtcDatetime, Zone

Latitude = Annotated[float, Field(ge=-90.0, le=90.0)]
Longitude = Annotated[float, Field(ge=-180.0, le=180.0)]


class TelemetrySample(AerisModel):
    """Drone telemetry. Out-of-range values are rejected; absent values stay ``None``.

    Reporting nothing (``None``) and reporting an impossible value are different faults:
    the first is a valid sample with missing fields, the second fails validation.
    """

    telemetry_id: Id
    timestamp: UtcDatetime
    drone_id: Id
    latitude: Latitude | None = None
    longitude: Longitude | None = None
    altitude_m: Annotated[float, Field(ge=0.0, le=500.0)] | None = None
    battery_pct: Annotated[float, Field(ge=0.0, le=100.0)] | None = None
    zone: Zone | None = None  # drone's own location label, if it reports one

    @model_validator(mode="after")
    def _position_is_complete(self) -> Self:
        if (self.latitude is None) != (self.longitude is None):
            raise ValueError("latitude and longitude must be given together or not at all")
        return self
