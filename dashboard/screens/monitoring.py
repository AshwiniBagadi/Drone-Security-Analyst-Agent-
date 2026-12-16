"""Zone Monitoring: the zone layout and one zone's history. Data: ``aeris.app.monitoring``."""

from datetime import datetime

import streamlit as st

from aeris.alerts.models import AlertStatus
from aeris.app.alerts import list_alerts
from aeris.app.monitoring import EntryKind, TimelineEntry, build_zone_timeline
from aeris.app.overview import observed_types
from aeris.config import PropertyConfig
from aeris.models.common import Zone
from aeris.models.observation import ObservationKind
from aeris.storage import AerisDatabase
from dashboard import components as ui
from dashboard import labels
from dashboard.screens import zones


def render(
    db: AerisDatabase,
    config: PropertyConfig,
    run_ids: list[str],
    reference: datetime | None,
) -> None:
    st.html(
        ui.hero(
            "Zone monitoring",
            "What the video samples show in each zone up to the playback time. A zone is empty "
            "only where a sample says so; between samples nothing is claimed.",
        )
    )
    if not run_ids:
        st.html(ui.empty("No scenario data is stored for this selection."))
        return
    tz = config.timezone
    alerts = list_alerts(db, run_ids, None, reference).rows
    open_alerts: dict[Zone, int] = {}
    for r in alerts:
        if r.record.status is not AlertStatus.RESOLVED and r.record.alert.zone:
            open_alerts[r.record.alert.zone] = open_alerts.get(r.record.alert.zone, 0) + 1
    st.html(ui.section("Property zones", "conceptual layout, not a map or floor plan"))
    st.html(zones.layout(db, config, run_ids, reference, open_alerts))

    st.html(ui.section("Zone history", "oldest first"))
    zone = st.segmented_control(
        "Show history for",
        list(Zone),
        default=Zone.PARKING_LOT,
        required=True,
        key="zone",
        format_func=labels.name,
    )
    technical = st.toggle("Show technical details", key="zone_technical")
    entries = build_zone_timeline(db, run_ids, zone, reference)
    st.caption(
        f"{sum(e.frame_id is not None for e in entries)} video sample(s) for {labels.name(zone)}. "
        "Each sample is one moment; what happened between samples is unknown."
    )
    headlines = {
        (r.run_id, r.record.alert.alert_id): labels.headline(
            r.record.alert.rule_id, r.record.alert.zone, r.object_type
        )
        for r in alerts
    }
    types = observed_types(db, run_ids)
    body = "".join(_entry(e, zone, tz, types, headlines, technical) for e in entries)
    st.html(f'<div class="ae-timeline">{body}</div>')


def _entry(
    e: TimelineEntry,
    zone: Zone,
    tz: str,
    types: dict,
    headlines: dict,
    technical: bool,
) -> str:
    label, tone = zones.KIND[e.kind]
    chips = [(label, tone)]
    if e.drone_wide:
        chips.append(("Drone-wide gap: zone unknown", "amber"))
    when = "No time" if e.at is None else ui.local_time(e.at, tz)
    if e.kind in (EntryKind.GAP, EntryKind.UNKNOWN) and e.frame_id is None and e.at:
        if e.until is not None:
            when += f"  →  {ui.local_time(e.until, tz)}"
        elif e.drone_wide or e.kind is EntryKind.GAP:
            when += "  →  still open at the playback time"
    rows: list[tuple[str, str]] = [("Zone", labels.name(zone))]
    if e.run_id:
        rows.append(("Scenario", labels.scenario(e.run_id)))
    if e.frame_id:
        found = [labels.describe(o) for o in e.observations if o.kind is ObservationKind.DETECTION]
        if found:
            rows.append(("Seen", "; ".join(found)))
        elif e.kind is EntryKind.EMPTY:
            rows.append(("Seen", "nothing: the sample states the zone is empty"))
        else:
            rows.append(("Seen", "nothing could be read; this does not mean empty"))
    if e.events:
        done = []
        for x in e.events:
            who = next(
                (types[(e.run_id, i)] for i in x.observation_ids if (e.run_id, i) in types), None
            )
            done.append(labels.event_title(x.type, x.zone, who))
        rows.append(("Confirmed", "; ".join(done)))
    if e.candidates:
        rows.append(
            (
                labels.UNCONFIRMED,
                "; ".join(labels.possible(c.candidate_type, c.zone) for c in e.candidates),
            )
        )
    if e.alerts:
        rows.append(("Alert", "; ".join(headlines.get((e.run_id, a), a) for a in e.alerts)))
    if technical and e.frame_id:
        rows.append(("Source frame", e.frame_id))
        rows.append(("Telemetry", _telemetry(e)))
        ids = [x.event_id for x in e.events] + [c.candidate_id for c in e.candidates]
        ids += e.findings + e.alerts
        if ids:
            rows.append(("Record IDs", ", ".join(ids)))
    return ui.timeline_entry(e.kind.value, chips, tone, when, e.text, rows)


def _telemetry(e: TimelineEntry) -> str:
    t = e.telemetry
    if t is None or not t.available:
        return f"unavailable ({t.reason if t else 'no record'})"
    s = t.sample
    position = (
        "position not reported" if s.latitude is None else f"{s.latitude:.5f}, {s.longitude:.5f}"
    )
    altitude = "altitude not reported" if s.altitude_m is None else f"altitude {s.altitude_m:g} m"
    battery = "battery not reported" if s.battery_pct is None else f"battery {s.battery_pct:g}%"
    return f"{s.telemetry_id} · {position} · {altitude} · {battery} · linked by {t.link.method}"
