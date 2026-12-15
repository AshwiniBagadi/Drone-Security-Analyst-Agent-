"""Builders for reasoning tests: synthetic frames -> ingestion -> perception -> reasoning."""

from datetime import timedelta

from aeris.ingestion import ingest_raw
from aeris.models.common import ObjectAttributes, ObjectType
from aeris.models.observation import Observation, ObservationKind
from aeris.perception import MockPerceiver, perceive_report
from aeris.reasoning import reason
from tests.unit.ingestion_builders import T0, config, frame

EMPTY = "The area is clear: no vehicles and no people visible."
PERSON = "A person is standing near the gate."
SUV = "A blue SUV is parked here."


def run(frames, tolerance=None):
    cfg = config(tolerance)
    ing = ingest_raw(frames, [], cfg)
    per = perceive_report(ing, MockPerceiver())
    return ing, per, reason(ing, per, cfg)


def f(fid, t, zone, desc, seq=None):
    return frame(fid, t, zone=zone, desc=desc, seq=seq)


def det(oid, t, zone="main_gate", otype=ObjectType.PERSON, frame_id=None, conf=None, **attrs):
    return Observation(
        observation_id=oid,
        frame_id=frame_id or f"F-{oid}",
        timestamp=T0 + timedelta(seconds=t),
        zone=zone,
        kind=ObservationKind.DETECTION,
        object_type=otype,
        attributes=ObjectAttributes(**attrs),
        confidence=conf,
    )


def empty(oid, t, zone="main_gate", frame_id=None):
    return Observation(
        observation_id=oid,
        frame_id=frame_id or f"F-{oid}",
        timestamp=T0 + timedelta(seconds=t),
        zone=zone,
        kind=ObservationKind.EMPTY,
    )


def events_of(rr, type_=None):
    return [e for e in rr.events if type_ is None or e.type.value == type_]
