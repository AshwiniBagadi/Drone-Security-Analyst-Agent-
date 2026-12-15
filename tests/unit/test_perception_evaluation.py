"""The evaluator itself, on tiny hand-made cases with known answers."""

from aeris.config import load_config
from aeris.datasets.annotations import ExpectedObservation, GroundTruth
from aeris.models.common import ObjectAttributes, ObjectType
from aeris.models.observation import ObservationKind
from aeris.perception.base import FramePerception, PerceptionStatus
from aeris.perception.evaluation import evaluate_perception
from aeris.perception.pipeline import PerceptionReport, PerceptionSummary
from tests.conftest import ROOT
from tests.unit.ingestion_builders import T0

RULES = load_config(ROOT / "config" / "property.json").monitoring


def truth(*expected):
    return GroundTruth(
        scenario_id="X", disclaimer="simulated", assumptions=RULES, expected_observations=expected
    )


def exp_det(fid, label, otype, **kw):
    return ExpectedObservation(
        frame_id=fid, kind=ObservationKind.DETECTION, object_label=label, object_type=otype, **kw
    )


def exp_empty(fid):
    return ExpectedObservation(frame_id=fid, kind=ObservationKind.EMPTY)


def obs(fid, otype, **kw):
    from aeris.models.observation import Observation

    return Observation(
        observation_id=f"O-{fid}-{otype}",
        frame_id=fid,
        timestamp=T0,
        zone="garage",
        kind=ObservationKind.DETECTION,
        object_type=otype,
        **kw,
    )


def empty_obs(fid):
    from aeris.models.observation import Observation

    return Observation(
        observation_id=f"O-{fid}", frame_id=fid, timestamp=T0, zone="garage", kind="empty"
    )


def report(*frames):
    return PerceptionReport(
        summary=PerceptionSummary(
            perceiver="t",
            frames_processed=len(frames),
            frames_empty=0,
            frames_with_detections=0,
            frames_inconclusive=0,
            observations=0,
            detections=0,
            empty_observations=0,
            warnings=0,
        ),
        frames=list(frames),
        observations=[o for f in frames for o in f.observations],
        inconclusive_frame_ids=[],
    )


def fp(fid, status, *observations):
    return FramePerception(frame_id=fid, status=status, observations=list(observations))


D, E, INC = PerceptionStatus.DETECTIONS, PerceptionStatus.EMPTY, PerceptionStatus.INCONCLUSIVE


def test_known_precision_recall_f1():
    # expected: 3 detections. predicted: 2 correct, 1 wrong type (FP), 1 missed (FN).
    t = truth(
        exp_det("F1", "a", ObjectType.CAR),
        exp_det("F2", "b", ObjectType.PERSON),
        exp_det("F3", "c", ObjectType.VAN),
    )
    r = report(
        fp("F1", D, obs("F1", ObjectType.CAR)),
        fp("F2", D, obs("F2", ObjectType.PERSON)),
        fp("F3", D, obs("F3", ObjectType.TRUCK)),
    )
    d = evaluate_perception(t, r, 0.6).detections
    assert (d.true_positives, d.false_positives, d.false_negatives) == (2, 1, 1)
    assert round(d.precision, 4) == round(d.recall, 4) == round(2 / 3, 4)
    assert round(d.f1, 4) == round(2 / 3, 4)


def test_empty_when_object_expected_is_a_false_empty_and_inconclusive_is_wrong():
    t = truth(exp_det("F1", "a", ObjectType.CAR), exp_empty("F2"), exp_empty("F3"))
    r = report(fp("F1", E, empty_obs("F1")), fp("F2", E, empty_obs("F2")), fp("F3", INC))
    ev = evaluate_perception(t, r, 0.6)
    assert (ev.false_empty_frames, ev.inconclusive_frames) == (1, 1)
    assert (ev.frames_status_correct, ev.expected_empty_frames_correct) == (1, 1)
    assert ev.detections.recall == 0.0 and ev.detections.precision is None


def test_invented_attribute_and_field_mismatches_are_counted_and_listed():
    t = truth(exp_det("F1", "a", ObjectType.CAR, unknown_attributes=["color"]))
    r = report(fp("F1", D, obs("F1", ObjectType.CAR, attributes=ObjectAttributes(color="red"))))
    ev = evaluate_perception(t, r, 0.6)
    assert ev.invented_attributes == 1 and ev.field_correct["color"] == 0
    assert any("color expected None, got 'red'" in m for m in ev.mismatches)


def test_uncertainty_is_compared_against_the_threshold():
    t = truth(exp_det("F1", "a", ObjectType.PERSON, uncertain=True))
    low = report(fp("F1", D, obs("F1", ObjectType.PERSON, confidence=0.3)))
    unscored = report(fp("F1", D, obs("F1", ObjectType.PERSON)))
    assert evaluate_perception(t, low, 0.6).field_correct["uncertain"] == 1
    assert evaluate_perception(t, unscored, 0.6).field_correct["uncertain"] == 0


def test_duplicate_annotation_entries_count_once():
    t = truth(exp_det("F1", "a", ObjectType.CAR), exp_det("F1", "a", ObjectType.CAR))
    r = report(fp("F1", D, obs("F1", ObjectType.CAR)))
    d = evaluate_perception(t, r, 0.6).detections
    assert (d.true_positives, d.false_negatives) == (1, 0)


def test_expected_frames_without_a_perception_result_are_reported():
    ev = evaluate_perception(truth(exp_empty("GONE")), report(), 0.6)
    assert ev.expected_frames_not_perceived == ["GONE"]
