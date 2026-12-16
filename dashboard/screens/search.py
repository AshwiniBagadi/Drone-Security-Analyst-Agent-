"""Activity History: draws the views of ``aeris.app.search``. Read-only.

Stored text is only ever shown through the escaping helpers in ``dashboard.components``; the
search text is never echoed back. Record IDs are hidden unless asked for.
"""

from datetime import datetime

import streamlit as st

from aeris.app.overview import observed_types
from aeris.app.search import (
    MAX_TEXT,
    TEXT_VIEWS,
    VEHICLE_TYPES,
    SearchError,
    SearchFilter,
    SearchResult,
    SearchRow,
    View,
    evidence,
    local_range,
    search,
)
from aeris.config import PropertyConfig
from aeris.models.common import ObjectType, Zone
from aeris.models.event import EventType
from aeris.storage import AerisDatabase
from dashboard import components as ui
from dashboard import labels

VIEW_LABEL = {
    View.FRAMES: "Video samples",
    View.OBSERVATIONS: "Sightings",
    View.EVENTS: "Confirmed activity",
    View.CANDIDATES: "Unconfirmed activity",
    View.VEHICLES: "Vehicles",
}
HELP = {
    View.FRAMES: "Every sample received. Keywords match the sample description.",
    View.OBSERVATIONS: "What was read from each sample. Keywords match the type, colour, "
    "action and zone, not the description.",
    View.EVENTS: "Confirmed activity only. Keywords match the stored summary.",
    View.CANDIDATES: "Possible readings of unclear samples. None of these is confirmed. Keywords "
    "match the stored summary.",
    View.VEHICLES: "Vehicle sightings, grouped where they are a likely match. A group is not "
    "proof that it is the same vehicle. With a location or time filter, a group shows only the "
    "sightings inside it.",
}
ANY = "Any"


def render(
    db: AerisDatabase,
    config: PropertyConfig,
    run_ids: list[str],
    reference: datetime | None,
) -> None:
    st.html(
        ui.hero(
            "Activity history",
            "Search what was recorded up to the playback time. A match is something to check "
            "against its evidence, not proof of what happened.",
        )
    )
    if not run_ids:
        st.html(ui.empty("No scenario data is stored for this selection."))
        return
    tz = config.timezone
    view = st.segmented_control(
        "Show",
        list(View),
        default=View.FRAMES,
        required=True,
        key="hs_view",
        format_func=VIEW_LABEL.get,
    )
    st.caption(HELP[view])
    try:
        filters = _filters(view, tz)
    except SearchError as exc:
        st.warning(str(exc))
        return
    result = search(db, view, run_ids, filters, reference)
    if result.notice:
        st.warning(result.notice)
        return

    shown = f"showing the newest {len(result.rows)} of {result.total}" if result.truncated else ""
    st.html(ui.section("Results", shown or f"{result.total} found, newest first"))
    if result.truncated:
        st.warning(
            f"Only {len(result.rows)} of {result.total} matches are listed. Narrow the filters "
            "to see the others."
        )
    _coverage(result, reference, tz)
    if not result.rows:
        if result.frames_in_range:
            st.html(
                ui.empty(
                    f"No stored record matches. {result.frames_in_range} video sample(s) exist "
                    "for this location and time; no match is not proof that nothing happened."
                )
            )
        else:
            st.html(
                ui.empty(
                    "No video samples were received for this location and time, so nothing is "
                    "known about it. This does not mean it was empty."
                )
            )
        return
    types = observed_types(db, run_ids)
    ids = st.toggle("Show record IDs", key="hs_ids")
    st.html(_table(view, result.rows, tz, types, ids))
    _inspect(db, view, result.rows, reference, tz, types)


def _filters(view: View, tz: str) -> SearchFilter:
    text = object_type = event_type = None
    a, b = st.columns(2)
    zone = a.selectbox(
        "Location",
        [ANY, *Zone],
        key="hs_zone",
        format_func=lambda v: v if v == ANY else labels.name(v),
    )
    if view in (View.OBSERVATIONS, View.VEHICLES):
        choices = list(ObjectType) if view is View.OBSERVATIONS else list(VEHICLE_TYPES)
        object_type = b.selectbox(
            "Object type",
            [ANY, *choices],
            key=f"hs_type_{view.value}",
            format_func=lambda v: v if v == ANY else labels.name(v),
        )
    elif view is View.EVENTS:
        event_type = b.selectbox(
            "Activity type",
            [ANY, *EventType],
            key="hs_event",
            format_func=lambda v: v if v == ANY else labels.EVENT_LABEL.get(v, labels.name(v)),
        )
    if view in TEXT_VIEWS:
        text = st.text_input("Search keywords", key="hs_text", max_chars=MAX_TEXT)
    c1, c2 = st.columns(2)  # two rows: four in a row clip the date in a narrow window
    from_date = c1.date_input("From date", value=None, key="hs_from_date")
    from_time = c2.time_input("From time", value=None, key="hs_from_time", step=300)
    c3, c4 = st.columns(2)
    to_date = c3.date_input("To date", value=None, key="hs_to_date")
    to_time = c4.time_input("To time", value=None, key="hs_to_time", step=300)
    st.caption(f"Dates and times are property time ({tz}). A date without a time covers the day.")
    start, end = local_range(tz, from_date, from_time, to_date, to_time)
    return SearchFilter(
        text=text,
        zone=None if zone == ANY else zone,
        object_type=None if object_type in (None, ANY) else object_type,
        event_type=None if event_type in (None, ANY) else event_type,
        start=start,
        end=end,
    )


def _coverage(result: SearchResult, reference: datetime | None, tz: str) -> None:
    """Gaps of the searched range: what is missing is unknown, not empty."""
    if not result.gaps:
        return
    rows = []
    for g in result.gaps:
        gap = g.item.gap
        ended = reference is None or gap.end_time <= reference
        rows.append(
            [
                labels.scenario(g.run_id),
                "Zone unknown" if gap.zone is None else labels.name(gap.zone),
                ui.local_time(gap.start_time, tz),
                ui.local_time(gap.end_time, tz) if ended else "still open",
            ]
        )
    with st.expander(f"Monitoring gaps in this range: {len(rows)} (unknown, not empty)"):
        st.html(ui.table(["Scenario", "Location", "From", "To"], rows))


def _who(run_id: str, observation_ids, types: dict) -> str | None:
    return next((types[(run_id, i)] for i in observation_ids if (run_id, i) in types), None)


def _title(view: View, row: SearchRow, types: dict) -> str:
    """One plain sentence naming a result."""
    r = row.record
    if view is View.FRAMES:
        return f"Sample at {labels.name(r.frame.zone)}"
    if view is View.OBSERVATIONS:
        return f"{labels.describe(r)} at {labels.name(r.zone)}"
    if view is View.EVENTS:
        return labels.event_title(r.type, r.zone, _who(row.run_id, r.observation_ids, types))
    if view is View.CANDIDATES:
        return labels.possible(r.candidate_type, r.zone)
    sightings = r.observations if hasattr(r, "observations") else [r.observation]
    return "; ".join(dict.fromkeys(labels.describe(o) for o in sightings))


def _table(view: View, rows: list[SearchRow], tz: str, types: dict, ids: bool) -> str:
    def when(moment: datetime) -> str:
        return ui.local_time(moment, tz)

    body = []
    for row in rows:
        r, run = row.record, labels.scenario(row.run_id)
        frames = ", ".join(row.frame_ids)
        if view is View.FRAMES:
            f = r.frame
            line = [when(f.timestamp), labels.name(f.zone), run, f.description, f.frame_id]
        elif view is View.OBSERVATIONS:
            line = [when(r.timestamp), labels.name(r.zone), run, labels.describe(r), frames]
        elif view in (View.EVENTS, View.CANDIDATES):
            common = [when(r.start_time), when(r.end_time), labels.name(r.zone), run]
            if view is View.EVENTS:
                line = [*common, _title(view, row, types), frames]
            else:
                line = [
                    *common,
                    labels.UNCONFIRMED,
                    _title(view, row, types),
                    r.uncertainty_detail,
                    frames,
                ]
        else:
            line = _vehicle(row, when)
        if ids:
            line.append(_record_ids(view, row))
        body.append(line)
    headers = {
        View.FRAMES: ["Time", "Location", "Scenario", "Description", "Source frame"],
        View.OBSERVATIONS: ["Time", "Location", "Scenario", "Detected", "Source frame"],
        View.EVENTS: ["From", "To", "Location", "Scenario", "Summary", "Source frames"],
        View.CANDIDATES: ["From", "To", "Location", "Scenario", "Status", "Possible activity",
                          "Why it is unclear", "Source frames"],
        View.VEHICLES: ["Scenario", "Described as", "Grouping", "First seen", "Last seen",
                        "Locations", "Source frames"],
    }[view]  # fmt: skip
    return ui.table([*headers, *(["Record IDs"] if ids else [])], body, wide=True)


def _record_ids(view: View, row: SearchRow) -> str:
    r = row.record
    found = [row.record_id]
    if view is View.OBSERVATIONS and r.entity_id:
        found.append(f"{r.entity_id} (likely match)")
    if view is View.EVENTS:
        found += [f"{e} (likely match)" for e in r.entity_ids]
    if view is View.FRAMES and r.frame.sequence is not None:
        found.append(f"sequence {r.frame.sequence}")
    return ", ".join(found)


def _vehicle(row: SearchRow, when) -> list[str]:
    track = row.record
    if hasattr(track, "observations"):
        sightings = track.observations
        grouping = f"Likely one vehicle, not proof ({len(sightings)} sighting(s))"
    else:
        sightings = [track.observation]
        grouping = "Not grouped"
        if track.compatible_entity_ids:
            grouping += ": may match an earlier vehicle, not established"
    return [
        labels.scenario(row.run_id),
        "; ".join(dict.fromkeys(labels.describe(o) for o in sightings)),
        grouping,
        when(sightings[0].timestamp),
        when(sightings[-1].timestamp),
        ", ".join(dict.fromkeys(labels.name(o.zone) for o in sightings)),
        ", ".join(row.frame_ids),
    ]


def _inspect(
    db: AerisDatabase,
    view: View,
    rows: list[SearchRow],
    reference: datetime | None,
    tz: str,
    types: dict,
) -> None:
    by_key = {r.key: r for r in rows}
    if st.session_state.get("hs_pick") not in by_key:
        st.session_state.pop("hs_pick", None)
    st.html(ui.section("Evidence", "the video samples behind one result"))
    picked = st.selectbox(
        "Open the evidence for",
        list(by_key),
        index=None,
        key="hs_pick",
        placeholder="Choose a result",
        format_func=lambda k: (
            f"{ui.local_time(by_key[k].at, tz)} · {_title(view, by_key[k], types)}"
        ),
    )
    if picked is None:
        return
    row = by_key[picked]
    if view is View.CANDIDATES:
        c = row.record
        st.html(
            ui.facts(
                [
                    ("Status", labels.UNCONFIRMED),
                    ("Uncertainty", c.uncertainty_detail),
                    ("Why not confirmed", c.not_confirmed_because),
                    *[("Caveat", x) for x in c.caveats],
                ],
                stacked=True,
            )
        )
    elif view is View.EVENTS and row.record.type is EventType.ZONE_ENTRY:
        st.caption("“First seen in zone” does not by itself show a move into the zone.")
    entries = []
    for e in evidence(db, row, reference):
        f = e.frame.frame
        facts = [
            ("Source frame", f.frame_id),
            ("Scenario", labels.scenario(row.run_id)),
            (
                "Seen",
                "; ".join(labels.describe(o) for o in e.observations) or "nothing could be read",
            ),
        ]
        if e.findings and st.session_state.get("hs_ids"):
            facts.append(("Findings", "; ".join(e.findings)))
        entries.append(
            ui.timeline_entry(
                "object",
                [(labels.name(f.zone), "lavender")],
                "lavender",
                ui.local_time(f.timestamp, tz),
                f.description,
                facts,
            )
        )
    st.html(f'<div class="ae-timeline">{"".join(entries)}</div>')
    st.caption("Samples are simulated text descriptions, not images.")
