"""Application composition layer between the dashboard and the core.

It wires existing components together (settings, pipeline, scenario seeding, database sessions,
read-only view models). It decides nothing: no detection, reasoning or alert rules live here, and
it never imports Streamlit.
"""

from aeris.app.overview import OverviewView, build_overview, playback_times
from aeris.app.pipeline import PipelineResult, run_pipeline
from aeris.app.scenarios import SCENARIOS, Scenario, run_ids_for
from aeris.app.seeding import SeedResult, seed_scenarios
from aeris.app.session import database_session
from aeris.app.settings import AppSettings

__all__ = [
    "SCENARIOS",
    "AppSettings",
    "OverviewView",
    "PipelineResult",
    "Scenario",
    "SeedResult",
    "build_overview",
    "database_session",
    "playback_times",
    "run_ids_for",
    "run_pipeline",
    "seed_scenarios",
]
