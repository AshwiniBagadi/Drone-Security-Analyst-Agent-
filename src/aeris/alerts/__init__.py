"""Stage 5 - Alert engine.

``generate_alerts(reasoning_report, config)`` turns qualifying *confirmed* reasoning findings
(loitering, restricted-zone entry) into traceable ``AlertRecord`` objects, de-duplicates repeated
evidence of one incident, and records every finding it did not alert on, with the reason.
Candidate events are carried through but can never raise an alert. In-memory only: no storage,
no notification delivery, no LLM.
"""

from aeris.alerts.engine import generate_alerts
from aeris.alerts.lifecycle import acknowledge, replace_record, resolve
from aeris.alerts.models import (
    AlertRecord,
    AlertReport,
    AlertStatus,
    AlertSummary,
    StatusChange,
    SuppressedAlert,
    SuppressionReason,
)

__all__ = [
    "AlertRecord",
    "AlertReport",
    "AlertStatus",
    "AlertSummary",
    "StatusChange",
    "SuppressedAlert",
    "SuppressionReason",
    "acknowledge",
    "generate_alerts",
    "replace_record",
    "resolve",
]
