"""Headless dashboard tests (Streamlit AppTest) and component escaping.

They check what is rendered, not how it looks. Skipped if Streamlit is not installed.
"""

import re
from pathlib import Path

import pytest
from dashboard import components as ui

from aeris.app import AppSettings, database_session

ROOT = Path(__file__).resolve().parents[2]
APP = str(ROOT / "dashboard" / "app.py")

pytest.importorskip("streamlit")
from streamlit.testing.v1 import AppTest  # noqa: E402


def html_of(app: AppTest) -> str:
    return " ".join(e.proto.body for e in app.get("html"))


def kpi(body: str, label: str) -> int:
    match = re.search(rf'<div class="l">{label}</div><div class="v">(\d+)</div>', body)
    assert match, label
    return int(match.group(1))


@pytest.fixture
def app(tmp_path, monkeypatch):
    monkeypatch.setenv("AERIS_DB_PATH", str(tmp_path / "ui.db"))
    monkeypatch.setenv("GEMINI_API_KEY", "not-a-real-key-123")
    return AppTest.from_file(APP, default_timeout=60)


def test_overview_renders_real_data(app):
    app.run()
    assert not app.exception and not app.error
    body = html_of(app)
    assert "SIMULATION MODE — HISTORICAL SCENARIO PLAYBACK" in body
    assert "Unconfirmed — not a confirmed event" in body
    for zone in ("Parking Lot", "Main Gate", "Warehouse", "Garage"):
        assert zone in body
    assert kpi(body, "Active alerts") == 2
    assert kpi(body, "High severity") == 1
    assert kpi(body, "Zones needing attention") == 2
    assert "not-a-real-key-123" not in body


def test_scenario_selector_changes_the_scope(app):
    app.run()
    app.sidebar.segmented_control[0].set_value("A").run()
    assert not app.exception
    body = html_of(app)
    assert kpi(body, "Active alerts") == 0
    assert "No alerts up to the playback time" in body
    app.sidebar.segmented_control[0].set_value("B").run()
    assert kpi(html_of(app), "Active alerts") == 2


def test_reference_time_slider_rewinds(app):
    app.run()
    app.sidebar.segmented_control[0].set_value("B").run()
    slider = app.sidebar.select_slider[0]
    slider.set_value(slider.value.replace(year=2025, month=1, day=16, hour=18, minute=15)).run()
    assert not app.exception
    assert kpi(html_of(app), "Active alerts") == 0


def test_a_run_conflict_is_shown_and_the_app_still_works(app, tmp_path):
    app.run()
    settings = AppSettings.from_env({"AERIS_DB_PATH": str(tmp_path / "ui.db")}, base_dir=ROOT)
    with database_session(settings) as db:
        db.conn.execute("UPDATE runs SET content_hash = 'x' WHERE run_id = 'scenario_b_security'")
    fresh = AppTest.from_file(APP, default_timeout=60).run()
    assert not fresh.exception
    assert any("kept unchanged" in e.value for e in fresh.error)
    assert kpi(html_of(fresh), "Active alerts") == 2


def test_a_corrupt_database_gives_a_readable_error(app, tmp_path):
    (tmp_path / "ui.db").write_bytes(b"this is not a sqlite database" * 100)
    app.run()
    assert not app.exception
    assert any("database is unavailable" in e.value for e in app.error)


def test_components_escape_data():
    hostile = '<script>alert("x")</script>'
    rendered = [
        ui.banner(hostile),
        ui.feed_item(hostile, [(hostile, "red")], hostile, hostile),
        ui.zone_card(hostile, [(hostile, "red")], [(hostile, hostile)]),
        ui.table([hostile], [[hostile]]),
        ui.kpi_row([(hostile, 1, "red", hostile)]),
        ui.severity_bars([(hostile, 0, "red")]),
    ]
    assert all("<script>" not in r for r in rendered)
