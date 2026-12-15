"""Unit tests for the core data models (validation behaviour only)."""

from datetime import UTC, datetime, timedelta

import pytest
from pydantic import ValidationError

from aeris.models import (
    Alert,
    AlertSeverity,
    Entity,
    Event,
    EventTiming,
    EventType,
    Frame,
    GapReason,
    MonitoringGap,
    ObjectAction,
    ObjectAttributes,
    ObjectType,
    Observation,
    ObservationKind,
    TelemetrySample,
    Visibility,
    Zone,
)

T0 = "2025-01-15T14:00:00Z"
T1 = "2025-01-15T14:10:00Z"


def frame(**over):
    base = dict(
        frame_id="F1", timestamp=T0, zone="parking_lot", drone_id="D1", description="Lot is clear."
    )
    return Frame(**{**base, **over})


def obs(**over):
    base = dict(
        observation_id="O1", frame_id="F1", timestamp=T0, zone="main_gate", kind="detection",
        object_type="suv",
    )  # fmt: skip
    return Observation(**{**base, **over})


# ---- Frame -------------------------------------------------------------------------------
def test_frame_valid_and_timezone_aware():
    f = frame(sequence=3, telemetry_id="T1")
    assert f.zone is Zone.PARKING_LOT
    assert f.timestamp.tzinfo is not None
    assert f.timestamp == datetime.fromisoformat("2025-01-15T14:00:00+00:00")


@pytest.mark.parametrize("missing", ["frame_id", "timestamp", "zone", "drone_id", "description"])
def test_frame_missing_required_field(missing):
    data = dict(
        frame_id="F1", timestamp=T0, zone="garage", drone_id="D1", description="Garage empty."
    )
    del data[missing]
    with pytest.raises(ValidationError):
        Frame(**data)


@pytest.mark.parametrize(
    "bad",
    [
        {"timestamp": "2025-01-15T14:00:00"},  # naive: no timezone
        {"timestamp": "not-a-time"},
        {"zone": "roof"},
        {"description": "   "},
        {"frame_id": ""},
        {"sequence": -1},
        {"objects": []},  # unknown field: raw frames carry no extracted objects
    ],
)
def test_frame_invalid_values(bad):
    with pytest.raises(ValidationError):
        frame(**bad)


def test_timestamps_are_normalised_to_utc():
    local = frame(timestamp="2025-01-16T23:45:00+05:30")
    utc = frame(timestamp="2025-01-16T18:15:00Z")
    assert local.timestamp == utc.timestamp  # same instant
    assert local.timestamp.utcoffset() == timedelta(0)  # stored in UTC, not +05:30
    assert local.timestamp.tzinfo is UTC
    for model_ts in (obs(timestamp="2025-01-16T23:45:00+05:30").timestamp,):
        assert model_ts.utcoffset() == timedelta(0)


def test_frame_is_immutable():
    with pytest.raises(ValidationError):
        frame().zone = Zone.GARAGE


# ---- TelemetrySample ---------------------------------------------------------------------
def test_telemetry_valid_and_partial():
    full = TelemetrySample(
        telemetry_id="T1", timestamp=T0, drone_id="D1", latitude=12.97, longitude=77.59,
        altitude_m=30, battery_pct=88,
    )  # fmt: skip
    assert full.battery_pct == 88
    sparse = TelemetrySample(telemetry_id="T2", timestamp=T0, drone_id="D1")
    assert sparse.latitude is None and sparse.battery_pct is None  # missing stays missing


@pytest.mark.parametrize(
    "bad",
    [
        {"latitude": 123.4, "longitude": 77.0},
        {"longitude": 181.0, "latitude": 1.0},
        {"battery_pct": 140},
        {"battery_pct": -1},
        {"altitude_m": -5},
        {"latitude": 12.0},  # longitude missing
        {"timestamp": "2025-01-15T14:00:00"},
    ],
)
def test_telemetry_invalid_values(bad):
    data = dict(telemetry_id="T1", timestamp=T0, drone_id="D1") | bad
    with pytest.raises(ValidationError):
        TelemetrySample(**data)


# ---- Observation: empty vs detection -----------------------------------------------------
def test_empty_observation_valid():
    o = Observation(
        observation_id="O1", frame_id="F1", timestamp=T0, zone="warehouse", kind="empty"
    )
    assert o.kind is ObservationKind.EMPTY
    assert o.object_type is None


@pytest.mark.parametrize(
    "extra",
    [
        {"object_type": "suv"},
        {"action": "moving"},
        {"visibility": "full"},
        {"entity_id": "E1"},
        {"attributes": {"color": "blue"}},
    ],
)
def test_empty_observation_cannot_describe_an_object(extra):
    with pytest.raises(ValidationError):
        Observation(
            observation_id="O1", frame_id="F1", timestamp=T0, zone="warehouse", kind="empty",
            **extra,
        )  # fmt: skip


def test_detection_requires_object_type():
    with pytest.raises(ValidationError):
        Observation(
            observation_id="O1", frame_id="F1", timestamp=T0, zone="main_gate", kind="detection"
        )


def test_unknown_attributes_stay_unknown():
    o = obs(object_type="vehicle", visibility="partial")
    assert o.attributes == ObjectAttributes()
    assert o.attributes.color is None and o.attributes.plate is None
    assert o.action is None and o.confidence is None  # not guessed
    assert o.visibility is Visibility.PARTIAL
    with pytest.raises(ValidationError):
        ObjectAttributes(color="  ")  # blank is not a value; use None for unknown


def test_unknown_object_type_is_explicit():
    assert obs(object_type="unknown").object_type is ObjectType.UNKNOWN


@pytest.mark.parametrize("bad", [-0.1, 1.1])
def test_confidence_range(bad):
    with pytest.raises(ValidationError):
        obs(confidence=bad)


def test_association_confidence_requires_entity():
    with pytest.raises(ValidationError):
        obs(association_confidence=0.7)
    assert obs(entity_id="E1", association_confidence=0.7).entity_id == "E1"


def test_several_objects_share_one_frame():
    a, b = obs(observation_id="O1", object_type="person"), obs(observation_id="O2")
    assert a.frame_id == b.frame_id and a.observation_id != b.observation_id


def test_action_enum_value():
    assert obs(action="entering").action is ObjectAction.ENTERING


# ---- Empty observation vs monitoring gap -------------------------------------------------
def test_gap_and_empty_observation_are_distinct_types():
    gap = MonitoringGap(
        gap_id="G1", zone="warehouse", start_time=T0, end_time=T1, reason="no_frames_in_interval"
    )
    assert not hasattr(gap, "kind") and not hasattr(gap, "frame_id")  # a gap has no frame
    with pytest.raises(ValidationError):  # an observation cannot be disguised as a gap
        MonitoringGap(gap_id="G1", start_time=T0, end_time=T1, reason="unknown", kind="empty")
    with pytest.raises(ValidationError):  # nor a gap as an observation
        Observation(
            observation_id="O1", frame_id="F1", timestamp=T0, zone="warehouse", kind="empty",
            reason="unknown",
        )  # fmt: skip
    with pytest.raises(ValidationError):  # an observation needs a received frame
        Observation(observation_id="O1", timestamp=T0, zone="warehouse", kind="empty")


def test_gap_scope_zone_specific_vs_drone_wide():
    zone_gap = MonitoringGap(
        gap_id="G", zone="warehouse", start_time=T0, end_time=T1, reason="no_frames_in_interval"
    )
    assert zone_gap.zone is Zone.WAREHOUSE and zone_gap.missing_sequences == []
    seq_gap = MonitoringGap(
        gap_id="G", start_time=T0, end_time=T1, reason="missing_sequence", missing_sequences=[6]
    )
    assert seq_gap.zone is None  # drone-wide: the affected zone is unknown
    bad = [
        dict(reason="no_frames_in_interval"),  # zone-specific gap needs a zone
        dict(reason="no_frames_in_interval", zone="garage", missing_sequences=[3]),
        dict(reason="missing_sequence", missing_sequences=[6], zone="garage"),  # zone not inferred
        dict(reason="missing_sequence"),  # must list what is missing
    ]
    for over in bad:
        with pytest.raises(ValidationError):
            MonitoringGap(gap_id="G", start_time=T0, end_time=T1, **over)


def test_gap_validation():
    assert MonitoringGap(gap_id="G", start_time=T0, end_time=T1, reason="unknown").zone is None
    with pytest.raises(ValidationError):
        MonitoringGap(gap_id="G", start_time=T1, end_time=T0, reason="unknown")
    with pytest.raises(ValidationError):
        MonitoringGap(gap_id="G", start_time=T0, end_time=T0, reason="unknown")
    with pytest.raises(ValidationError):
        MonitoringGap(
            gap_id="G", start_time=T0, end_time=T1, reason="unknown", missing_sequences=[-2]
        )
    assert GapReason("missing_sequence") is GapReason.MISSING_SEQUENCE


# ---- Entity ------------------------------------------------------------------------------
def test_entity_validation():
    e = Entity(
        entity_id="E1", object_type="suv", first_seen=T0, last_seen=T1, last_zone="garage",
        observation_ids=["O1"],
    )  # fmt: skip
    assert e.attributes == ObjectAttributes()
    with pytest.raises(ValidationError):
        Entity(
            entity_id="E1", object_type="suv", first_seen=T1, last_seen=T0, last_zone="garage",
            observation_ids=["O1"],
        )  # fmt: skip
    with pytest.raises(ValidationError):  # must be backed by detections
        Entity(
            entity_id="E1", object_type="suv", first_seen=T0, last_seen=T1, last_zone="garage",
            observation_ids=[],
        )  # fmt: skip


# ---- Event -------------------------------------------------------------------------------
def event(**over):
    base = dict(
        event_id="EV1", type="dwell", zone="main_gate", start_time=T0, end_time=T1,
        timing="sampled_span", entity_ids=["E1"], observation_ids=["O1", "O2"],
    )  # fmt: skip
    return Event(**{**base, **over})


def test_event_valid():
    assert event().type is EventType.DWELL
    assert event().timing is EventTiming.SAMPLED_SPAN


def test_event_rules():
    with pytest.raises(ValidationError):
        event(start_time=T1, end_time=T0)
    with pytest.raises(ValidationError):
        event(observation_ids=[])  # no evidence
    with pytest.raises(ValidationError):
        event(entity_ids=[])  # dwell needs an entity
    with pytest.raises(ValidationError):
        event(type="zone_empty_period", entity_ids=["E1"])  # nobody is "in" an empty period
    ok = event(type="zone_empty_period", entity_ids=[], confidence=None)
    assert ok.entity_ids == [] and ok.confidence is None


def test_event_timing_must_fit_type():
    entry = dict(type="zone_entry", start_time=T0, end_time=T0, timing="first_seen")
    assert event(**entry).timing is EventTiming.FIRST_SEEN
    exit_ = dict(type="zone_exit", timing="within_window")  # window T0..T1
    assert event(**exit_).timing is EventTiming.WITHIN_WINDOW
    assert event(timing="estimated_span").timing is EventTiming.ESTIMATED_SPAN
    bad = [
        dict(type="zone_entry", start_time=T0, end_time=T0, timing="within_window"),
        dict(type="zone_entry", start_time=T0, end_time=T1, timing="first_seen"),  # not an instant
        dict(type="zone_exit", timing="first_seen"),
        dict(type="dwell", timing="within_window"),
        dict(type="zone_empty_period", entity_ids=[], timing="estimated_span"),  # never a guess
    ]
    for over in bad:
        with pytest.raises(ValidationError):
            event(**over)


# ---- Alert -------------------------------------------------------------------------------
def test_alert_validation():
    a = Alert(
        alert_id="AL1", rule_id="loitering", severity="medium", timestamp=T0, zone="main_gate",
        message="Person loitering at main gate", event_ids=["EV1"],
    )  # fmt: skip
    assert a.severity is AlertSeverity.MEDIUM
    with pytest.raises(ValidationError):  # untraceable alert
        Alert(alert_id="AL1", rule_id="r", severity="low", timestamp=T0, message="x")
    with pytest.raises(ValidationError):
        Alert(
            alert_id="AL1", rule_id="r", severity="urgent", timestamp=T0, message="x",
            event_ids=["EV1"],
        )  # fmt: skip
    gap_alert = Alert(
        alert_id="AL2", rule_id="gap", severity="low", timestamp=T0, message="Gap", gap_ids=["G1"]
    )
    assert gap_alert.gap_ids == ["G1"]
