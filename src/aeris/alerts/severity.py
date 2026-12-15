"""Severity policy: one configured level per rule, plain and explainable.

This is a transparent mapping, not a validated risk score. Other considerations (restricted zone,
threshold met, evidence certainty) are enforced by *eligibility* - a finding that is not certain
or does not meet the rule never becomes an alert, so there is no "weak alert" to down-rank - and
are recorded on the alert as caveats. Nothing escalates automatically.
"""

from aeris.config import PropertyConfig
from aeris.models.alert import AlertSeverity


def classify(
    rule_id: str, config: PropertyConfig, identity_confirmed: bool = True
) -> tuple[AlertSeverity, str]:
    if not identity_confirmed:
        level = config.alerts.ambiguous_identity_severity
        return level, (
            f"rule '{rule_id}' is normally {config.alerts.severity[rule_id].value}, but the "
            "entity identity is unconfirmed (ambiguous association), so the configured "
            f"alerts.ambiguous_identity_severity {level.value} applies and manual review is "
            "required; the event itself is confirmed. A fixed mapping, not a risk score"
        )
    level = config.alerts.severity[rule_id]
    return level, (
        f"configured severity for rule '{rule_id}' is {level.value} (alerts.severity in the "
        "property config); a fixed mapping, not a risk score"
    )
