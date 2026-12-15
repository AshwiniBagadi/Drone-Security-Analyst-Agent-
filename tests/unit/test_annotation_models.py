"""Unit tests for the ground-truth annotation schema."""

import pytest
from pydantic import ValidationError

from aeris.config import load_config
from aeris.datasets.annotations import (
    ExpectedEvent,
    ExpectedGap,
    ExpectedObservation,
    GroundTruth,
)
from tests.conftest import ROOT


def test_empty_expected_observation_is_minimal():
    assert ExpectedObservation(frame_id="F1", kind="empty").object_label is None


def test_expected_empty_cannot_describe_object():
    with pytest.raises(ValidationError):
        ExpectedObservation(frame_id="F1", kind="empty", object_type="suv")


def test_expected_detection_needs_label_and_type():
    with pytest.raises(ValidationError):
        ExpectedObservation(frame_id="F1", kind="detection", object_type="suv")


def test_unknown_attribute_must_not_have_a_value():
    ok = ExpectedObservation(
        frame_id="F1", kind="detection", object_label="x", object_type="vehicle",
        unknown_attributes=["color"],
    )  # fmt: skip
    assert ok.attributes.color is None
    with pytest.raises(ValidationError):
        ExpectedObservation(
            frame_id="F1", kind="detection", object_label="x", object_type="suv",
            attributes={"color": "blue"}, unknown_attributes=["color"],
        )  # fmt: skip
    with pytest.raises(ValidationError):
        ExpectedObservation(
            frame_id="F1", kind="detection", object_label="x", object_type="suv",
            unknown_attributes=["speed"],
        )  # fmt: skip


RULES = load_config(ROOT / "config" / "property.json").monitoring
T0, T1 = "2025-01-15T08:30:00Z", "2025-01-15T08:40:00Z"


def test_ground_truth_requires_disclaimer():
    with pytest.raises(ValidationError):
        GroundTruth(scenario_id="s", disclaimer="", assumptions=RULES, expected_observations=[])


def test_expected_event_timing_must_fit_type():
    ok = ExpectedEvent(
        event_ref="E", type="zone_exit", zone="garage", start_time=T0, end_time=T1,
        timing="within_window", entity_labels=["x"], evidence_frame_ids=["F1"],
    )  # fmt: skip
    assert ok.timing == "within_window"
    with pytest.raises(ValidationError):
        ExpectedEvent(
            event_ref="E", type="zone_exit", zone="garage", start_time=T0, end_time=T1,
            timing="sampled_span", entity_labels=["x"], evidence_frame_ids=["F1"],
        )  # fmt: skip


def test_expected_sequence_gap_has_no_zone():
    ExpectedGap(
        gap_ref="G", start_time=T0, end_time=T1, reason="missing_sequence",
        after_frame_id="A", before_frame_id="B", missing_sequences=[6],
    )  # fmt: skip
    with pytest.raises(ValidationError):
        ExpectedGap(
            gap_ref="G", zone="garage", start_time=T0, end_time=T1, reason="missing_sequence",
            after_frame_id="A", before_frame_id="B", missing_sequences=[6],
        )  # fmt: skip
