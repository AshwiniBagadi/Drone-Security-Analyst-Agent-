"""Score reasoning output against hand-written ground truth (no LLM involved).

Measured
- Entity association: pair counting over observations. A pair "belongs together" if the
  annotation gives both the same object_label; predicted pairs share an entity_id. Observations
  left unassociated count as singletons. Reported as precision / recall / F1 of pairs.
- Events: exact match on (type, zone, start, end, timing, entity label, evidence frames). Reported
  twice: ``all_events`` (every annotated event) and ``certain_events`` (annotated events flagged
  ``uncertain`` are set aside, because the reasoning stage deliberately infers no event from an
  uncertain observation). The set-aside events are listed, not hidden.
- Candidate events: scored on their own against exactly those annotated uncertain events, with the
  same key minus the entity label (an uncertain sighting has no entity hypothesis). Candidates and
  confirmed events are never pooled into one score.
- Rule findings vs annotated alerts: (rule, zone, trigger frame). Findings are alert INPUTS; no
  alert exists yet. Annotated non-alerts are checked as "must not fire".
Not measured: real-world tracking accuracy, confidence calibration, anything about video.
The scenarios are tiny and hand-made, so scores demonstrate agreement with them, nothing more.
"""

from collections import Counter

from aeris.datasets.annotations import ExpectedObservation, GroundTruth
from aeris.models.common import AerisModel
from aeris.models.observation import ObservationKind
from aeris.reasoning.models import ReasoningReport


class PairScore(AerisModel):
    true_positives: int
    false_positives: int
    false_negatives: int
    precision: float | None
    recall: float | None
    f1: float | None


class EventScore(PairScore):
    missed: list[str]  # annotated events (ref) not produced
    unexpected: list[str]  # produced events (id) not annotated
    by_type: dict[str, dict[str, int]]  # type -> {tp, fp, fn}


class FindingScore(AerisModel):
    expected: list[str]
    produced: list[str]
    missed: list[str]
    unexpected: list[str]
    non_alert_violations: list[str]  # findings that hit an annotated non-alert


class ReasoningEvaluation(AerisModel):
    entities: PairScore
    all_events: EventScore
    certain_events: EventScore
    set_aside_uncertain_events: list[str]
    candidate_events: EventScore  # CANDIDATES vs annotated uncertain events (scored separately)
    loitering: FindingScore
    restricted_zone: FindingScore
    unlabelled_observations: list[str]  # predicted detections with no annotation match


def _score(tp: int, fp: int, fn: int) -> dict:
    p = tp / (tp + fp) if tp + fp else None
    r = tp / (tp + fn) if tp + fn else None
    f = 2 * p * r / (p + r) if p is not None and r is not None and p + r else None
    return {
        "true_positives": tp,
        "false_positives": fp,
        "false_negatives": fn,
        "precision": p,
        "recall": r,
        "f1": f,
    }


def _label_observations(
    truth: GroundTruth, report: ReasoningReport
) -> tuple[dict[str, str], list[str]]:
    expected: dict[str, list[ExpectedObservation]] = {}
    seen: set[tuple[str, str | None]] = set()
    for e in truth.expected_observations:
        if e.kind is not ObservationKind.DETECTION or (e.frame_id, e.object_label) in seen:
            continue
        seen.add((e.frame_id, e.object_label))
        expected.setdefault(e.frame_id, []).append(e)
    labels: dict[str, str] = {}
    unlabelled: list[str] = []
    used: set[tuple[str, str]] = set()
    for o in report.observations:
        if o.kind is not ObservationKind.DETECTION:
            continue
        match = next(
            (
                e
                for e in expected.get(o.frame_id, [])
                if (e.frame_id, e.object_label) not in used
                and e.object_type is o.object_type
                and all(
                    getattr(o.attributes, k) in (None, v) or v is None
                    for k, v in e.attributes.model_dump().items()
                )
            ),
            None,
        )
        if match is None:
            unlabelled.append(o.observation_id)
        else:
            used.add((match.frame_id, match.object_label))
            labels[o.observation_id] = match.object_label
    return labels, unlabelled


def _pairs(groups: dict[str, list[str]]) -> set[frozenset[str]]:
    out: set[frozenset[str]] = set()
    for members in groups.values():
        ms = sorted(members)
        out.update(frozenset((a, b)) for i, a in enumerate(ms) for b in ms[i + 1 :])
    return out


def evaluate_reasoning(truth: GroundTruth, report: ReasoningReport) -> ReasoningEvaluation:
    labels, unlabelled = _label_observations(truth, report)

    exp_groups: dict[str, list[str]] = {}
    pred_groups: dict[str, list[str]] = {}
    for o in report.observations:
        if o.observation_id not in labels:
            continue
        exp_groups.setdefault(labels[o.observation_id], []).append(o.observation_id)
        pred_groups.setdefault(o.entity_id or f"single:{o.observation_id}", []).append(
            o.observation_id
        )
    ep, pp = _pairs(exp_groups), _pairs(pred_groups)
    entities = PairScore(**_score(len(ep & pp), len(pp - ep), len(ep - pp)))

    entity_label: dict[str, str] = {}
    for ent in report.entities:
        ls = {labels[i] for i in ent.observation_ids if i in labels}
        entity_label[ent.entity_id] = next(iter(ls)) if len(ls) == 1 else "MIXED"

    def pred_key(ev):
        frames = frozenset(report.evidence_for(ev.event_id).frame_ids)
        label = entity_label.get(ev.entity_ids[0]) if ev.entity_ids else None
        return (
            ev.type.value,
            ev.zone.value,
            ev.start_time,
            ev.end_time,
            ev.timing.value,
            label,
            frames,
        )

    def exp_key(ex):
        label = ex.entity_labels[0] if ex.entity_labels else None
        return (
            ex.type.value, ex.zone.value, ex.start_time, ex.end_time, ex.timing.value, label,
            frozenset(ex.evidence_frame_ids),
        )  # fmt: skip

    def score_events(expected) -> EventScore:
        exp = {}
        for ex in expected:
            exp.setdefault(exp_key(ex), []).append(ex.event_ref)
        pred = {}
        for ev in report.events:
            pred.setdefault(pred_key(ev), []).append(ev.event_id)
        e_count = Counter({k: len(v) for k, v in exp.items()})
        p_count = Counter({k: len(v) for k, v in pred.items()})
        tp_c = e_count & p_count
        missed = [r for k, refs in exp.items() for r in refs[tp_c[k] :]]
        unexpected = [r for k, ids in pred.items() for r in ids[tp_c[k] :]]
        by_type: dict[str, dict[str, int]] = {}
        for k, c in tp_c.items():
            by_type.setdefault(k[0], {"tp": 0, "fp": 0, "fn": 0})["tp"] += c
        for k, refs in exp.items():
            by_type.setdefault(k[0], {"tp": 0, "fp": 0, "fn": 0})["fn"] += len(refs) - tp_c[k]
        for k, ids in pred.items():
            by_type.setdefault(k[0], {"tp": 0, "fp": 0, "fn": 0})["fp"] += len(ids) - tp_c[k]
        tp = sum(tp_c.values())
        return EventScore(
            **_score(tp, len(unexpected), len(missed)),
            missed=sorted(missed),
            unexpected=sorted(unexpected),
            by_type=by_type,
        )

    def score_candidates(expected) -> EventScore:
        def ckey(c):
            t = c.candidate_type.event_type
            return (
                t.value if t else c.candidate_type.value, c.zone.value, c.start_time, c.end_time,
                c.timing.value, frozenset(c.frame_ids),
            )  # fmt: skip

        exp: dict = {}
        for ex in expected:
            k = (ex.type.value, ex.zone.value, ex.start_time, ex.end_time, ex.timing.value)
            exp.setdefault(k + (frozenset(ex.evidence_frame_ids),), []).append(ex.event_ref)
        pred: dict = {}
        for c in report.candidate_events:
            pred.setdefault(ckey(c), []).append(c.candidate_id)
        tp_c = Counter({k: len(v) for k, v in exp.items()}) & Counter(
            {k: len(v) for k, v in pred.items()}
        )
        missed = [r for k, refs in exp.items() for r in refs[tp_c[k] :]]
        unexpected = [r for k, ids in pred.items() for r in ids[tp_c[k] :]]
        by_type: dict[str, dict[str, int]] = {}
        for k in set(exp) | set(pred):
            row = by_type.setdefault(k[0], {"tp": 0, "fp": 0, "fn": 0})
            row["tp"] += tp_c[k]
            row["fn"] += len(exp.get(k, [])) - tp_c[k]
            row["fp"] += len(pred.get(k, [])) - tp_c[k]
        return EventScore(
            **_score(sum(tp_c.values()), len(unexpected), len(missed)),
            missed=sorted(missed),
            unexpected=sorted(unexpected),
            by_type=by_type,
        )

    all_events = score_events(truth.expected_events)
    set_aside = [e for e in truth.expected_events if e.uncertain]
    certain_events = score_events([e for e in truth.expected_events if not e.uncertain])

    def finding_score(
        rule_id: str,
        produced: set[tuple[str, str]],
        also_forbidden: set[tuple[str, str]] = frozenset(),
    ) -> FindingScore:
        expected = {
            (a.zone.value, a.trigger_frame_id)
            for a in truth.expected_alerts
            if a.rule_id == rule_id
        }
        non = {
            (n.zone.value if n.zone else None, f)
            for n in truth.expected_non_alerts
            if n.rule_id in (rule_id, "any_rule")
            for f in n.frame_ids
        }
        checked = produced | also_forbidden
        violations = [f"{z}:{f}" for z, f in sorted(checked) if (z, f) in non or (None, f) in non]
        fmt = lambda s: sorted(f"{z}:{f}" for z, f in s)  # noqa: E731
        return FindingScore(
            expected=fmt(expected),
            produced=fmt(produced),
            missed=fmt(expected - produced),
            unexpected=fmt(produced - expected),
            non_alert_violations=violations,
        )

    loitering = finding_score(
        "loitering", {(f.zone.value, f.trigger_frame_id) for f in report.loitering_findings}
    )
    restricted = finding_score(
        "restricted_zone_entry",
        {
            (f.zone.value, f.frame_id)
            for f in report.restricted_zone_findings
            if f.qualifies and f.entry_established
        },
        # presence-only findings are not entries, but must still not hit an annotated non-alert
        {
            (f.zone.value, f.frame_id)
            for f in report.restricted_zone_findings
            if f.qualifies and not f.entry_established
        },
    )
    return ReasoningEvaluation(
        entities=entities,
        all_events=all_events,
        certain_events=certain_events,
        set_aside_uncertain_events=sorted(e.event_ref for e in set_aside),
        candidate_events=score_candidates(set_aside),
        loitering=loitering,
        restricted_zone=restricted,
        unlabelled_observations=unlabelled,
    )
