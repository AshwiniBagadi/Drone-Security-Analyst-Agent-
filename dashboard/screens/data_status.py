"""Demo & Settings: what the scenarios are, how this copy is running, and what is stored."""

import streamlit as st

from aeris.app import SCENARIOS, AppSettings, SeedResult
from aeris.storage import AerisDatabase
from dashboard import components as ui

STATUS = {
    "created": "Prepared in this session",
    "unchanged": "Ready",
    "conflict": "CONFLICT: stored run kept",
    "error": "Could not load",
}
ABOUT = (
    ("A · Normal monitoring", "Routine vehicles and people. No alerts."),
    ("B · Security incidents", "Someone lingers at the main gate and enters the warehouse."),
    ("C · Difficult input", "Missing samples, repeated deliveries and unclear sightings."),
)


def render(db: AerisDatabase, settings: AppSettings, results: list[SeedResult]) -> None:
    st.html(
        ui.hero(
            "Demo & settings",
            "Everything shown is simulated: hand-written text samples and telemetry, not camera "
            "footage. Pick a scenario and playback time in the sidebar.",
        )
    )
    st.html(ui.section("Scenarios"))
    st.html(ui.facts(list(ABOUT), stacked=True))

    st.html(ui.section("How this copy is running"))
    st.html(
        ui.facts(
            [
                (
                    "Mode",
                    "Public demo: read-only, offline analyst only"
                    if settings.demo_mode
                    else "Local: alerts can be acknowledged and resolved",
                )
            ],
            stacked=True,
        )
    )

    by_run = {r.run_id: r for r in results}
    stored = set(db.runs.list_ids())
    rows = []
    for s in SCENARIOS:
        counts = db.runs.counts(s.run_id) if s.run_id in stored else None
        result = by_run.get(s.run_id)
        rows.append(
            [s.key, s.title, STATUS[result.status] if result else "Not checked"]
            + [
                "-" if counts is None else str(counts[k])
                for k in ("frames", "telemetry", "events", "candidate_events", "alerts")
            ]
        )
    with st.expander("Stored data"):
        st.html(
            ui.table(
                [
                    "Key",
                    "Scenario",
                    "State",
                    "Samples",
                    "Telemetry",
                    "Confirmed",
                    "Unconfirmed",
                    "Alerts",
                ],
                rows,
            )
        )
        st.caption(
            f"Database file: {settings.display_path(settings.db_path)}. An existing run is never "
            "replaced, so alert history is preserved."
        )
