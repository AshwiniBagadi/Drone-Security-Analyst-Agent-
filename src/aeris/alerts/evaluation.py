"""Score generated alerts against the hand-written ``expected_alerts`` / ``expected_non_alerts``.

An alert matches an annotated one on (rule, zone, trigger frame); severity is compared on matched
pairs. An alert whose trigger frame is listed under an annotated non-alert (same rule, or
``any_rule``) is a *violation*. Suppression behaviour (duplicates, reasons) is reported, not
scored. No LLM; the scenarios are tiny and hand-made, so the numbers show agreement with them,
not real-world security accuracy.
"""

from pydantic import Field

from aeris.alerts.models import AlertReport
from aeris.datasets.annotations import GroundTruth
from aeris.models.common import AerisModel


class AlertEvaluation(AerisModel):
    true_positives: int
    false_positives: int
    false_negatives: int
    precision: float | None
    recall: float | None
    f1: float | None
    expected: list[str]
    produced: list[str]
    missed: list[str]  # false negatives, "rule:zone:frame"
    unexpected: list[str]  # false positives
    severity_mismatches: list[str] = Field(default_factory=list)
    non_alert_violations: list[str] = Field(default_factory=list)
    review_required_alerts: list[str] = Field(
        default_factory=list
    )  # produced, identity unconfirmed
    duplicates_suppressed: int
    suppressed_by_reason: dict[str, int]


def _covers(rule_id: str) -> tuple[str, ...]:
    """Annotated non-alerts that apply to an alert of this rule. 'Nothing entered' also means no
    presence alert, so a presence alert is held to the restricted_zone_entry non-alerts too."""
    extra = ("restricted_zone_entry",) if rule_id == "restricted_zone_presence" else ()
    return (rule_id, "any_rule", *extra)


def evaluate_alerts(truth: GroundTruth, report: AlertReport) -> AlertEvaluation:
    expected = {(a.rule_id, a.zone.value, a.trigger_frame_id): a for a in truth.expected_alerts}
    produced = {
        (r.alert.rule_id, r.alert.zone.value if r.alert.zone else "", r.trigger_frame_id): r
        for r in report.alerts
    }
    tp = set(expected) & set(produced)
    missed, unexpected = set(expected) - set(produced), set(produced) - set(expected)
    p = len(tp) / len(produced) if produced else None
    r = len(tp) / len(expected) if expected else None
    f1 = 2 * p * r / (p + r) if p is not None and r is not None and p + r else None
    fmt = lambda keys: sorted(":".join(k) for k in keys)  # noqa: E731
    severity = [
        f"{':'.join(k)}: expected {expected[k].severity.value}, got "
        f"{produced[k].alert.severity.value}"
        for k in sorted(tp)
        if expected[k].severity is not produced[k].alert.severity
    ]
    non = [
        (n.rule_id, n.zone.value if n.zone else None, f)
        for n in truth.expected_non_alerts
        for f in n.frame_ids
    ]
    violations = [
        ":".join(k)
        for k in sorted(produced)
        if any(
            rule in _covers(k[0]) and zone in (k[1], None) and frame == k[2]
            for rule, zone, frame in non
        )
    ]
    reasons: dict[str, int] = {}
    for s in report.suppressed:
        reasons[s.reason.value] = reasons.get(s.reason.value, 0) + 1
    return AlertEvaluation(
        true_positives=len(tp),
        false_positives=len(unexpected),
        false_negatives=len(missed),
        precision=p,
        recall=r,
        f1=f1,
        expected=fmt(expected),
        produced=fmt(produced),
        missed=fmt(missed),
        unexpected=fmt(unexpected),
        severity_mismatches=severity,
        non_alert_violations=violations,
        review_required_alerts=fmt(k for k, r in produced.items() if r.requires_manual_review),
        duplicates_suppressed=reasons.get("duplicate_incident", 0),
        suppressed_by_reason=reasons,
    )
