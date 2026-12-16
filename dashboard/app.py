"""AERIS dashboard entry point:  streamlit run dashboard/app.py

UI only. Data comes from ``aeris.app``; this package contains no ingestion, reasoning, alert,
query or model-tool logic.
"""

import logging
import os
import sqlite3
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
for entry in (ROOT, ROOT / "src"):  # makes `dashboard` and an uninstalled `aeris` importable
    if str(entry) not in sys.path:
        sys.path.insert(0, str(entry))

import streamlit as st  # noqa: E402
from pydantic import ValidationError  # noqa: E402

from aeris.app import (  # noqa: E402
    SCENARIOS,
    AppSettings,
    database_session,
    playback_times,
    run_ids_for,
    seed_scenarios,
)
from aeris.app.analyst import context_for  # noqa: E402
from aeris.config import load_config  # noqa: E402
from aeris.storage import StorageError  # noqa: E402
from dashboard import components as ui  # noqa: E402
from dashboard.screens import (  # noqa: E402
    alerts,
    analyst,
    data_status,
    monitoring,
    overview,
    search,
)
from dashboard.theme import CSS  # noqa: E402

log = logging.getLogger("aeris.dashboard")

SCENARIO_TEXT = {
    "A": "An ordinary day: routine vehicles and people.",
    "B": "Night-time incidents: someone lingering at the gate and entering the warehouse.",
    "C": "Difficult input: missing samples and unclear sightings.",
    "All": "All three recorded scenarios together.",
}


def stop_with(title: str, exc: Exception) -> None:
    # Only the error type is shown: messages may carry local paths or configuration values.
    st.error(f"{title} ({type(exc).__name__}). Check the server log and the AERIS_* paths.")
    st.stop()


def main() -> None:
    st.set_page_config(
        page_title="AERIS", page_icon="🛰️", layout="wide", initial_sidebar_state="auto"
    )
    st.html(CSS)
    st.logo(ui.logo_svg(), size="large")
    settings = AppSettings.from_env(base_dir=ROOT)
    try:
        config = load_config(settings.config_path)
    except (OSError, ValueError) as exc:
        stop_with("The property configuration could not be loaded", exc)

    try:
        with database_session(settings) as db:
            stored = set(db.runs.list_ids())
            previous = st.session_state.get("seed")
            missing = any(s.run_id not in stored for s in SCENARIOS)
            if previous is None or previous[0] != str(settings.db_path) or missing:
                with (
                    st.spinner("Preparing the scenario database…"),
                    database_session(settings, seeding=True) as writer,
                ):
                    results = seed_scenarios(writer, settings, config)
                st.session_state["seed"] = (str(settings.db_path), results)
            results = st.session_state["seed"][1]
            stored = set(db.runs.list_ids())

            with st.sidebar:
                st.html(ui.brand())
                st.markdown("**Demo controls**")
                selection = st.segmented_control(
                    "Scenario",
                    [s.key for s in SCENARIOS] + ["All"],
                    default="All",
                    required=True,
                    key="scenario",
                )
                st.caption(SCENARIO_TEXT[selection or "All"])
                run_ids = [r for r in run_ids_for(selection or "All") if r in stored]
                times = playback_times(db, run_ids)
                reference = None
                if len(times) > 1:
                    reference = st.select_slider(
                        "Playback time",
                        options=times,
                        value=times[-1],
                        format_func=lambda t: ui.local_time(t, config.timezone),
                        key=f"reference_{selection}",
                        help="Shows only what had been recorded by this moment.",
                    )
                elif times:
                    reference = times[0]
                st.caption(f"Times are local to the property ({config.timezone}).")
                if settings.demo_mode:
                    st.caption("**Public demo · read-only.** Nothing you do here is saved.")

            for r in results:
                if not r.ok:
                    st.error(f"{r.run_id}: {r.message}")

            # read only when the analyst is used; AERIS_ENV_FILE overrides for tests
            env_file = (
                None  # the public demo never reads a configuration file or key
                if settings.demo_mode
                else Path(os.environ.get("AERIS_ENV_FILE") or ROOT / ".env")
            )
            context = context_for(selection or "All", run_ids, reference, config.timezone)

            def open_alert(run_id: str, alert_id: str) -> None:
                st.session_state["alert_selected"] = (run_id, alert_id)
                st.session_state.pop("alert_pending", None)
                st.switch_page(alerts_page)

            alerts_page = st.Page(
                lambda: alerts.render(db, config, run_ids, reference),
                title="Security Alerts",
                url_path="alerts",
                icon=":material/notifications:",
            )
            page = st.navigation(
                {
                    "": [
                        st.Page(
                            lambda: overview.render(db, config, run_ids, reference, open_alert),
                            title="Overview",
                            url_path="overview",
                            icon=":material/dashboard:",
                            default=True,
                        ),
                        st.Page(
                            lambda: monitoring.render(db, config, run_ids, reference),
                            title="Zone Monitoring",
                            url_path="monitoring",
                            icon=":material/grid_view:",
                        ),
                        alerts_page,
                        st.Page(
                            lambda: search.render(db, config, run_ids, reference),
                            title="Activity History",
                            url_path="search",
                            icon=":material/history:",
                        ),
                        st.Page(
                            lambda: analyst.page(settings, context, env_file),
                            title="AI Security Analyst",
                            url_path="analyst",
                            icon=":material/forum:",
                        ),
                    ],
                    "Demo": [
                        st.Page(
                            lambda: data_status.render(db, settings, results),
                            title="Demo & Settings",
                            url_path="data",
                            icon=":material/settings:",
                        )
                    ],
                },
                expanded=True,
            )
            when = "" if reference is None else ui.local_time(reference, config.timezone)
            scope = "All scenarios" if selection == "All" else f"Scenario {selection}"
            text = (
                f"{scope} · playback time {when} · recorded text samples, not a live drone feed"
                if when
                else "No scenario data in this selection · not a live drone feed"
            )
            if settings.demo_mode:
                text += " · public demo, read-only"
            st.html(ui.banner(text))
            page.run()
            if page.url_path != "analyst":
                analyst.launcher(settings, context, env_file)
    except (OSError, StorageError, sqlite3.Error) as exc:
        stop_with("The scenario database is unavailable", exc)
    except ValidationError as exc:  # e.g. an alert whose evidence rows are all gone
        stop_with("A stored record is incomplete and cannot be shown", exc)
    except Exception as exc:  # Streamlit's rerun/stop signals are not Exception subclasses
        log.error("dashboard page failed", exc_info=True)
        stop_with("Something went wrong while showing this page", exc)


main()
