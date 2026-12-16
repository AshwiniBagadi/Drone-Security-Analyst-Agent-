"""Alert views and operator actions for the dashboard.

Reading goes through ``HistoryQueries``; status changes use the existing lifecycle functions and
``AerisDatabase.update_alert``. Nothing here decides whether something is an alert. Alerts are
identified by ``(run_id, alert_id)``: alert ids repeat across runs.
"""

import sqlite3
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import Literal

from aeris.alerts.lifecycle import acknowledge, resolve
from aeris.alerts.models import AlertRecord, AlertStatus
from aeris.app.session import is_read_only
from aeris.models.alert import AlertSeverity
from aeris.models.common import ObjectType, Zone
from aeris.storage import AerisDatabase, HistoryQueries, IntegrityViolation
from aeris.storage.queries import AlertEvidence

Action = Literal["acknowledge", "resolve"]
Outcome = Literal["done", "stale", "illegal", "invalid", "not_found", "error", "read_only"]
MAX_NOTE = 500
_ACTIONS = {"acknowledge": acknowledge, "resolve": resolve}


@dataclass(frozen=True)
class AlertFilter:
    severity: AlertSeverity | None = None
    status: AlertStatus | None = None
    rule_id: str | None = None
    zone: Zone | None = None
    manual_review: bool | None = None
    start: datetime | None = None  # timezone-aware, inclusive
    end: datetime | None = None


@dataclass(frozen=True)
class AlertRow:
    run_id: str
    record: AlertRecord
    object_type: ObjectType | None  # from the triggering observation; None = unknown


@dataclass(frozen=True)
class AlertListView:
    rows: list[AlertRow]  # filtered, newest first
    status_counts: dict[AlertStatus, int]  # the whole scope, not affected by the filters

    @property
    def total(self) -> int:
        return sum(self.status_counts.values())

    @property
    def active(self) -> int:
        return self.status_counts[AlertStatus.NEW] + self.status_counts[AlertStatus.ACKNOWLEDGED]


@dataclass(frozen=True)
class AlertDetail:
    evidence: AlertEvidence
    object_type: ObjectType | None
    missing: list[str]  # referenced by the alert but not found in the store


@dataclass(frozen=True)
class ActionResult:
    outcome: Outcome
    message: str

    @property
    def ok(self) -> bool:
        return self.outcome == "done"


def allowed_actions(status: AlertStatus) -> tuple[Action, ...]:
    """Which buttons to offer. The lifecycle functions remain the authority."""
    return {
        AlertStatus.NEW: ("acknowledge", "resolve"),
        AlertStatus.ACKNOWLEDGED: ("resolve",),
        AlertStatus.RESOLVED: (),
    }[status]


def _earliest(*moments: datetime | None) -> datetime | None:
    known = [m for m in moments if m is not None]
    return min(known) if known else None


def list_alerts(
    db: AerisDatabase,
    run_ids: Sequence[str],
    filters: AlertFilter | None = None,
    reference_time: datetime | None = None,
) -> AlertListView:
    """Alerts up to the reference time; ``filters`` narrow the list but not the counts."""
    f = filters or AlertFilter()
    q = HistoryQueries(db.conn)
    everything = [r for run in run_ids for r in q.get_alerts(run_id=run, end=reference_time)]
    matching = [
        r
        for run in run_ids
        for r in q.get_alerts(
            run_id=run,
            severity=f.severity,
            status=f.status,
            rule_id=f.rule_id,
            zone=f.zone,
            requires_manual_review=f.manual_review,
            start=f.start,
            end=_earliest(f.end, reference_time),
        )
    ]
    matching.sort(
        key=lambda r: (r.item.alert.timestamp, r.run_id, r.item.alert.alert_id), reverse=True
    )
    rows = []
    for r in matching:
        seen = q.search_observations(run_id=r.run_id, frame_id=r.item.trigger_frame_id)
        kind = next(
            (
                o.item.object_type
                for o in seen
                if o.item.observation_id == r.item.trigger_observation_id
            ),
            None,
        )
        rows.append(AlertRow(r.run_id, r.item, kind))
    return AlertListView(
        rows=rows,
        status_counts={s: sum(r.item.status is s for r in everything) for s in AlertStatus},
    )


def alert_detail(db: AerisDatabase, run_id: str, alert_id: str) -> AlertDetail | None:
    ev = HistoryQueries(db.conn).get_alert_evidence(run_id, alert_id)
    if ev is None:
        return None
    rec = ev.alert
    checks = (
        ("event", rec.alert.event_ids, [e.event_id for e in ev.events]),
        ("observation", rec.observation_ids, [o.observation_id for o in ev.observations]),
        ("frame", rec.frame_ids, [f.frame.frame_id for f in ev.frames]),
        ("monitoring gap", rec.alert.gap_ids, [g.gap.gap_id for g in ev.gaps]),
        ("entity", rec.alert.entity_ids, [e.entity_id for e in ev.entities]),
        (
            "compatible entity",
            rec.compatible_entity_ids,
            [e.entity_id for e in ev.compatible_entities],
        ),
    )
    missing = [f"{kind} {i}" for kind, wanted, found in checks for i in wanted if i not in found]
    if ev.loitering_finding is None and ev.restricted_zone_finding is None:
        missing.append(f"finding {rec.finding_id}")
    kind = next(
        (o.object_type for o in ev.observations if o.observation_id == rec.trigger_observation_id),
        None,
    )
    return AlertDetail(ev, kind, missing)


def change_alert_status(
    db: AerisDatabase,
    run_id: str,
    alert_id: str,
    action: Action,
    note: str,
    at: datetime,
    expected_history_length: int,
) -> ActionResult:
    """Acknowledge or resolve one alert.

    ``at`` is the operator's clock (not scenario time). ``expected_history_length`` is what the
    operator was looking at when they confirmed: if the alert changed since, nothing is written.
    """
    if is_read_only(db):
        return ActionResult(
            "read_only", "This is a read-only demo: alert status cannot be changed."
        )
    note = note.strip()
    if len(note) > MAX_NOTE:
        return ActionResult("invalid", f"The note is longer than {MAX_NOTE} characters.")
    if action == "resolve" and not note:
        return ActionResult("invalid", "Add a note saying why the alert is resolved.")
    record = next((a for a in db.alerts.alerts(run_id) if a.alert.alert_id == alert_id), None)
    if record is None:
        return ActionResult("not_found", "That alert no longer exists in the database.")
    stale = ActionResult(
        "stale", "This alert changed since you opened it. Review it again; nothing was written."
    )
    if len(record.history) != expected_history_length:
        return stale
    try:
        changed = _ACTIONS[action](record, at, note) if note else _ACTIONS[action](record, at)
    except ValueError as exc:  # the lifecycle's own wording; no data in it
        return ActionResult("illegal", f"Not allowed: {exc}.")
    try:
        db.update_alert(run_id, changed)
    except IntegrityViolation:
        return stale
    except sqlite3.OperationalError:
        return ActionResult("error", "The database is busy. Nothing was written; try again.")
    return ActionResult("done", f"Alert {alert_id} is now {changed.status.value}.")
