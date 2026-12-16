"""Overview: what needs attention, where, and what is missing. Computes nothing about security."""

from collections.abc import Callable
from datetime import datetime

import streamlit as st

from aeris.alerts.models import AlertStatus
from aeris.app import OverviewView, build_overview
from aeris.app.alerts import AlertRow, list_alerts
from aeris.app.overview import observed_types
from aeris.config import PropertyConfig
from aeris.models.alert import AlertSeverity
from aeris.storage import AerisDatabase
from aeris.timeutil import to_local
from dashboard import components as ui
from dashboard import labels
from dashboard.screens import zones

RECENT = 5
RANK = list(labels.SEVERITY_TONE)  # most severe first


def render(
    db: AerisDatabase,
    config: PropertyConfig,
    run_ids: list[str],
    reference: datetime | None,
    open_alert: Callable[[str, str], None] | None = None,
) -> None:
    st.html(
        ui.hero(
            "Security overview",
            "What was recorded up to the playback time. Where there is no video sample, the "
            "state is unknown, not empty.",
        )
    )
    if not run_ids:
        st.html(ui.empty("No scenario data is stored for this selection."))
        return
    view = build_overview(db, run_ids, reference)
    tz = config.timezone
    alerts = list_alerts(db, run_ids, None, reference).rows
    unresolved = [r for r in alerts if r.record.status is not AlertStatus.RESOLVED]
    high = sum(r.record.alert.severity is AlertSeverity.HIGH for r in unresolved)
    attention = sum(z.open_alerts > 0 for z in view.zones)

    st.html(
        ui.kpi_row(
            [
                ("Active alerts", view.active_alerts, "red", "new or acknowledged"),
                ("High severity", high, "red", "among active alerts"),
                ("Zones needing attention", attention, "amber", "with an active alert"),
                ("Monitoring gaps", len(view.gaps), "amber", "periods with no video sample"),
            ]
        )
    )
    st.caption("Alert status is the status now, not the status at the playback time.")

    _first(unresolved, tz, open_alert)

    st.html(ui.section("Zones", "conceptual layout, not a map or floor plan"))
    st.html(
        zones.layout(db, config, run_ids, reference, {z.zone: z.open_alerts for z in view.zones})
    )

    types = observed_types(db, run_ids)
    left, right = st.columns([3, 2], gap="large")
    with left:
        _alerts(alerts, tz)
    with right:
        st.html(ui.section("Alerts by severity"))
        st.html(
            ui.severity_bars(
                [(s.value.title(), view.severity_counts[s], labels.SEVERITY_TONE[s]) for s in RANK]
            )
        )
        _gaps(view, tz)

    left, right = st.columns([3, 2], gap="large")
    with left:
        _events(view, types, tz)
    with right:
        _unconfirmed(view, tz)


def _first(unresolved: list[AlertRow], tz: str, open_alert) -> None:
    """The most severe unresolved alert; ties go to the newest."""
    if not unresolved:
        st.html(
            ui.callout(
                "No active alerts up to this time",
                "This does not mean nothing happened: check the zones and any monitoring gaps.",
                "Nothing to investigate",
                "green",
            )
        )
        return
    row = min(unresolved, key=lambda r: RANK.index(r.record.alert.severity))  # rows: newest first
    a = row.record.alert
    st.html(
        ui.callout(
            labels.headline(a.rule_id, a.zone, row.object_type),
            f"{ui.local_time(a.timestamp, tz)} · {labels.scenario(row.run_id)}",
            f"Investigate first · {a.severity.value.title()} severity",
            labels.SEVERITY_TONE[a.severity],
        )
    )
    if open_alert and st.button("Open this alert", key="overview_open", type="primary"):
        open_alert(row.run_id, a.alert_id)


def _alerts(alerts: list[AlertRow], tz: str) -> None:
    st.html(ui.section("Recent security alerts", "details under Security Alerts"))
    if not alerts:
        st.html(ui.empty("No alerts up to the playback time."))
        return
    items = []
    for row in alerts[:RECENT]:
        rec = row.record
        a = rec.alert
        chips = [
            (f"{a.severity.value.title()} severity", labels.SEVERITY_TONE[a.severity]),
            (labels.STATUS_LABEL[rec.status], labels.STATUS_TONE[rec.status]),
        ]
        if rec.requires_manual_review:
            chips.append(("Needs manual review", "amber"))
        items.append(
            ui.feed_item(
                labels.headline(a.rule_id, a.zone, row.object_type),
                chips,
                "",
                f"{ui.local_time(a.timestamp, tz)} · {labels.scenario(row.run_id)}",
                labels.SEVERITY_TONE[a.severity],
            )
        )
    st.html("".join(items))


def _events(view: OverviewView, types: dict, tz: str) -> None:
    st.html(
        ui.section(
            "Recent confirmed activity", f"{min(RECENT, len(view.events))} of {len(view.events)}"
        )
    )
    if not view.events:
        st.html(ui.empty("No confirmed activity up to the playback time."))
        return
    rows = []
    for r in view.events[:RECENT]:
        e = r.item
        who = next(
            (types[(r.run_id, i)] for i in e.observation_ids if (r.run_id, i) in types), None
        )
        rows.append(
            [
                ui.local_time(e.end_time, tz),
                labels.event_title(e.type, e.zone, who),
                labels.scenario(r.run_id),
            ]
        )
    st.html(ui.table(["Time", "What happened", "Scenario"], rows))


def _unconfirmed(view: OverviewView, tz: str) -> None:
    st.html(ui.section("Unconfirmed activity", "uncertain evidence"))
    if not view.candidates:
        st.html(ui.empty("No unconfirmed activity up to the playback time."))
        return
    items = []
    for r in view.candidates[:RECENT]:
        c = r.item
        items.append(
            ui.feed_item(
                labels.possible(c.candidate_type, c.zone),
                [(labels.UNCONFIRMED, "amber")],
                "The sample was not clear enough to confirm this.",
                f"{ui.local_time(c.end_time, tz)} · {labels.scenario(r.run_id)}",
                "amber",
                "ae-candidate",
            )
        )
    st.html("".join(items))


def _gaps(view: OverviewView, tz: str) -> None:
    st.html(ui.section("Monitoring gaps", "no video sample available"))
    if not view.gaps:
        st.html(ui.empty("No monitoring gaps recorded. This does not mean areas were empty."))
        return
    rows = []
    for r in view.gaps:
        g = r.item.gap
        start, end = to_local(g.start_time, tz), to_local(g.end_time, tz)
        until = "%H:%M" if start.date() == end.date() else "%d %b %H:%M"
        still = view.reference_time is not None and g.end_time > view.reference_time
        rows.append(
            [
                labels.name(g.zone) if g.zone else "Zone unknown",
                f"{start:%d %b %H:%M} – {'still open' if still else end.strftime(until)}",
                labels.scenario(r.run_id),
            ]
        )
    st.html(ui.table(["Zone", "No sample between", "Scenario"], rows))
