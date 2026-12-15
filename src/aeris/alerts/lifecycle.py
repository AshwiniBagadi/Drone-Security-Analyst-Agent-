"""Alert status transitions: NEW -> ACKNOWLEDGED -> RESOLVED (also NEW -> RESOLVED).

Pure functions returning a new record; time is always passed in. Resolving here is an operator
action; it is unrelated to ``condition_ended_*``, which records that the reasoning layer
confirmed the triggering object left (used only to decide whether a later finding is a new
incident).
"""

from datetime import datetime

from aeris.alerts.models import AlertRecord, AlertReport, AlertStatus, StatusChange


def _change(record: AlertRecord, status: AlertStatus, at: datetime, note: str) -> AlertRecord:
    if at < record.history[-1].at:
        raise ValueError("a status change cannot be earlier than the previous one")
    history = [*record.history, StatusChange(status=status, at=at, note=note)]
    return record.model_copy(update={"status": status, "history": history})


def acknowledge(record: AlertRecord, at: datetime, note: str = "acknowledged") -> AlertRecord:
    if record.status is not AlertStatus.NEW:
        raise ValueError(f"only a new alert can be acknowledged (is {record.status.value})")
    return _change(record, AlertStatus.ACKNOWLEDGED, at, note)


def resolve(record: AlertRecord, at: datetime, note: str = "resolved") -> AlertRecord:
    if record.status is AlertStatus.RESOLVED:
        raise ValueError("alert is already resolved")
    return _change(record, AlertStatus.RESOLVED, at, note)


def replace_record(report: AlertReport, record: AlertRecord) -> AlertReport:
    """Return the report with one alert record replaced (matched by alert id)."""
    alerts = [record if a.alert.alert_id == record.alert.alert_id else a for a in report.alerts]
    return report.model_copy(update={"alerts": alerts})
