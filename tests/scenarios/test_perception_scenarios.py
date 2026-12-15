"""Run ingestion -> perception on the scenarios and compare with the ground-truth annotations."""

import pytest

from aeris.config import load_config
from aeris.datasets.loader import load_ground_truth, load_raw_scenario
from aeris.ingestion import ingest
from aeris.models.observation import ObservationKind
from aeris.perception import MockPerceiver, PerceptionStatus, perceive_report
from aeris.perception.evaluation import evaluate_perception
from tests.conftest import ROOT, SCENARIOS

CONFIG = load_config(ROOT / "config" / "property.json")
THRESHOLD = CONFIG.monitoring.uncertain_confidence_below


def _run(name, data_dir):
    raw = load_raw_scenario(data_dir / "raw" / f"{name}.json")
    truth = load_ground_truth(data_dir / "annotations" / f"{name}.json")
    ingestion = ingest(raw.frames, raw.telemetry, CONFIG, raw.rejected)
    report = perceive_report(ingestion, MockPerceiver())
    return ingestion, truth, report


@pytest.mark.parametrize("name", SCENARIOS)
def test_detection_precision_recall_f1_are_perfect_on_these_scenarios(name, data_dir):
    _, truth, report = _run(name, data_dir)
    ev = evaluate_perception(truth, report, THRESHOLD)
    d = ev.detections
    assert (d.false_positives, d.false_negatives) == (0, 0)
    assert (d.precision, d.recall, d.f1) == (1.0, 1.0, 1.0)
    assert ev.expected_frames_not_perceived == []


@pytest.mark.parametrize("name", SCENARIOS)
def test_every_frame_status_and_every_empty_frame_is_correct(name, data_dir):
    _, truth, report = _run(name, data_dir)
    ev = evaluate_perception(truth, report, THRESHOLD)
    assert ev.frames_status_correct == ev.frames_expected == len(report.frames)
    assert ev.expected_empty_frames_correct == ev.expected_empty_frames
    assert (ev.false_empty_frames, ev.inconclusive_frames) == (0, 0)


@pytest.mark.parametrize("name", SCENARIOS)
def test_no_attribute_is_ever_invented(name, data_dir):
    _, truth, report = _run(name, data_dir)
    assert evaluate_perception(truth, report, THRESHOLD).invented_attributes == 0


def test_no_disagreements_after_the_c_f004_annotation_correction(data_dir):
    """The annotation used to call the truck in C-F004 'stationary' although the text only says
    the PERSON is standing. The annotation was corrected (action unstated); the mock never guessed,
    and the evaluator is unchanged. All fields now agree in every scenario."""
    for name in SCENARIOS:
        _, truth, report = _run(name, data_dir)
        ev = evaluate_perception(truth, report, THRESHOLD)
        assert ev.mismatches == []
        assert all(n == ev.matched_pairs for n in ev.field_correct.values())


def test_c_f004_truck_action_is_unstated_in_ground_truth_and_in_output(data_dir):
    _, truth, report = _run("scenario_c_edge_cases", data_dir)
    truck = next(e for e in truth.expected_observations if e.object_label == "truck_1")
    assert truck.action is None and truck.attributes.make == "Ford"
    person = next(e for e in truth.expected_observations if e.object_label == "person_1")
    assert person.action is not None  # the stated action is kept
    out = next(f for f in report.frames if f.frame_id == "C-F004").observations
    assert [o.action for o in out if o.object_type.value == "truck"] == [None]


def test_scenario_c_specifics(data_dir):
    ingestion, _, report = _run("scenario_c_edge_cases", data_dir)
    by = {f.frame_id: f for f in report.frames}
    # duplicate C-F005 became one frame -> one observation, not two
    assert len(by["C-F005"].observations) == 1
    partial = by["C-F005"].observations[0]
    assert partial.visibility.value == "partial" and partial.attributes.color is None
    uncertain = by["C-F007"].observations[0]
    assert uncertain.confidence is not None and uncertain.confidence < THRESHOLD
    assert len(by["C-F004"].observations) == 2
    # "the pickup truck and the person are no longer visible" is an empty frame, not two objects
    assert by["C-F009"].status is PerceptionStatus.EMPTY
    # the frame that never arrived (C-F006) has no result at all: not an empty observation
    assert "C-F006" not in by
    assert [f.frame_id for f in report.frames] == ingestion.frame_ids()


@pytest.mark.parametrize("name", SCENARIOS)
def test_provenance_matches_ingested_frames_and_ids_are_unique(name, data_dir):
    ingestion, _, report = _run(name, data_dir)
    frames = {i.frame.frame_id: i.frame for i in ingestion.ordered_frames}
    for o in report.observations:
        assert o.timestamp == frames[o.frame_id].timestamp and o.zone == frames[o.frame_id].zone
        assert o.entity_id is None  # tracking is a later stage
    ids = [o.observation_id for o in report.observations]
    assert len(ids) == len(set(ids))
    s = report.summary
    assert s.frames_processed == len(frames) and s.frames_inconclusive == 0
    assert s.detections + s.empty_observations == s.observations


@pytest.mark.parametrize("name", SCENARIOS)
def test_perception_is_deterministic(name, data_dir):
    _, _, first = _run(name, data_dir)
    _, _, second = _run(name, data_dir)
    assert first == second


def test_scenario_a_has_expected_counts(data_dir):
    _, _, report = _run("scenario_a_normal", data_dir)
    s = report.summary
    assert (s.frames_empty, s.frames_with_detections, s.detections) == (14, 6, 6)
    colored = [o for o in report.observations if o.attributes.color]
    assert len(colored) == 6 and all(o.kind is ObservationKind.DETECTION for o in colored)
