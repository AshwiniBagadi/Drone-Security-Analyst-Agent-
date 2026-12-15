"""Score perception output against hand-written ground truth (no LLM involved).

What is measured
- Detection matching per frame: an expected detection and a predicted detection match when they
  have the same frame and object_type (one-to-one; the closest remaining pair wins). From that:
  precision, recall, F1 over detections.
- Frame status: expected empty / detections vs predicted status (inconclusive is always wrong).
- Field agreement on matched pairs: action, color, make, model, plate, visibility, uncertainty.
- Invented attributes: a predicted attribute value where the annotation says it must be unknown
  or has no value.
What is NOT measured: entity identity / tracking, events, alerts, timestamps (copied from the
frame), and anything about real video. The scenarios are tiny, hand-made and the mock was written
with them in view, so high scores here show the rules work on these cases, not real-world accuracy.
Duplicate annotation entries for the same (frame, object_label) are counted once, because
ingestion collapses duplicate deliveries into one frame.
"""

from dataclasses import dataclass

from aeris.datasets.annotations import ExpectedObservation, GroundTruth
from aeris.models.common import AerisModel
from aeris.models.observation import Observation, ObservationKind
from aeris.perception.base import PerceptionStatus
from aeris.perception.pipeline import PerceptionReport

_ATTRS = ("color", "make", "model", "plate")


class Score(AerisModel):
    true_positives: int
    false_positives: int
    false_negatives: int
    precision: float | None  # None when undefined (no predictions / no expectations)
    recall: float | None
    f1: float | None


class PerceptionEvaluation(AerisModel):
    detections: Score
    frames_expected: int
    frames_status_correct: int
    expected_empty_frames_correct: int
    expected_empty_frames: int
    false_empty_frames: int  # predicted empty where the annotation has an object
    inconclusive_frames: int
    matched_pairs: int
    field_correct: dict[str, int]  # per field, correct among matched pairs
    invented_attributes: int
    mismatches: list[str]  # every disagreement, human readable
    expected_frames_not_perceived: list[str]


def _score(tp: int, fp: int, fn: int) -> Score:
    p = tp / (tp + fp) if tp + fp else None
    r = tp / (tp + fn) if tp + fn else None
    f = 2 * p * r / (p + r) if p is not None and r is not None and p + r else None
    return Score(
        true_positives=tp, false_positives=fp, false_negatives=fn, precision=p, recall=r, f1=f
    )


@dataclass
class _Pair:
    exp: ExpectedObservation
    pred: Observation


def _fields(exp: ExpectedObservation, pred: Observation, uncertain_below: float) -> dict:
    uncertain = pred.confidence is not None and pred.confidence < uncertain_below
    out = {
        "action": (exp.action, pred.action),
        "visibility": (exp.visibility, pred.visibility),
        "uncertain": (exp.uncertain, uncertain),
    }
    for name in _ATTRS:
        out[name] = (getattr(exp.attributes, name), getattr(pred.attributes, name))
    return out


def evaluate_perception(
    truth: GroundTruth, report: PerceptionReport, uncertain_below: float
) -> PerceptionEvaluation:
    expected: dict[str, list[ExpectedObservation]] = {}
    seen: set[tuple[str, str | None, str]] = set()
    for e in truth.expected_observations:
        key = (e.frame_id, e.object_label, e.kind.value)
        if key in seen:
            continue
        seen.add(key)
        expected.setdefault(e.frame_id, []).append(e)

    perceived = {f.frame_id: f for f in report.frames}
    missing = sorted(set(expected) - set(perceived))
    tp = fp = fn = 0
    mismatches: list[str] = []
    field_correct = dict.fromkeys(("action", "visibility", "uncertain", *_ATTRS), 0)
    pairs = 0
    invented = 0
    status_ok = empty_ok = empty_total = false_empty = inconclusive = 0
    frames_expected = 0

    for frame_id, fp_result in perceived.items():
        exp_list = expected.get(frame_id)
        if exp_list is None:
            continue
        frames_expected += 1
        exp_empty = all(e.kind is ObservationKind.EMPTY for e in exp_list)
        want = PerceptionStatus.EMPTY if exp_empty else PerceptionStatus.DETECTIONS
        got = fp_result.status
        status_ok += got is want
        inconclusive += got is PerceptionStatus.INCONCLUSIVE
        if exp_empty:
            empty_total += 1
            empty_ok += got is PerceptionStatus.EMPTY
        elif got is PerceptionStatus.EMPTY:
            false_empty += 1
        if got is not want:
            mismatches.append(f"{frame_id}: expected status {want.value}, got {got.value}")

        exp_det = [e for e in exp_list if e.kind is ObservationKind.DETECTION]
        pred_det = [o for o in fp_result.observations if o.kind is ObservationKind.DETECTION]
        matched: list[_Pair] = []
        free = list(pred_det)
        for e in exp_det:
            cands = [o for o in free if o.object_type is e.object_type]
            if not cands:
                continue
            best = min(
                cands,
                key=lambda o, e=e: sum(a != b for a, b in _fields(e, o, uncertain_below).values()),
            )
            free.remove(best)
            matched.append(_Pair(e, best))
        tp += len(matched)
        fn += len(exp_det) - len(matched)
        fp += len(free)
        for e in exp_det:
            if not any(p.exp is e for p in matched):
                mismatches.append(f"{frame_id}: missed expected {e.object_type.value}")
        for o in free:
            mismatches.append(f"{frame_id}: unexpected {o.object_type.value}")
        for pair in matched:
            pairs += 1
            label = f"{frame_id} {pair.exp.object_type.value}"
            for name, (want_v, got_v) in _fields(pair.exp, pair.pred, uncertain_below).items():
                if want_v == got_v:
                    field_correct[name] += 1
                else:
                    mismatches.append(f"{label}: {name} expected {want_v!r}, got {got_v!r}")
                if name in _ATTRS and got_v is not None and want_v is None:
                    invented += 1

    return PerceptionEvaluation(
        detections=_score(tp, fp, fn),
        frames_expected=frames_expected,
        frames_status_correct=status_ok,
        expected_empty_frames_correct=empty_ok,
        expected_empty_frames=empty_total,
        false_empty_frames=false_empty,
        inconclusive_frames=inconclusive,
        matched_pairs=pairs,
        field_correct=field_correct,
        invented_attributes=invented,
        mismatches=mismatches,
        expected_frames_not_perceived=missing,
    )
