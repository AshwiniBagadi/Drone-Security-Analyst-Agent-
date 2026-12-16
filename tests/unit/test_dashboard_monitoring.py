"""Headless tests of the Monitoring page (run directly, like the Alerts page tests)."""

from pathlib import Path

import pytest

from aeris.app import database_session, playback_times, run_ids_for, seed_scenarios
from tests.unit.test_app_layer import CFG, settings

pytest.importorskip("streamlit")
from streamlit.testing.v1 import AppTest  # noqa: E402

ROOT = Path(__file__).resolve().parents[2]


def page(db_path: str, run_ids: list[str], reference, root: str) -> None:
    import sys

    for entry in (root, root + "/src"):
        if entry not in sys.path:
            sys.path.insert(0, entry)
    from pathlib import Path

    from dashboard.screens import monitoring

    from aeris.config import load_config
    from aeris.storage import AerisDatabase

    with AerisDatabase(db_path) as db:
        config = load_config(Path(root) / "config" / "property.json")
        monitoring.render(db, config, run_ids, reference)


@pytest.fixture(scope="module")
def seeded(tmp_path_factory):
    s = settings(tmp_path_factory.mktemp("page"))
    with database_session(s) as db:
        seed_scenarios(db, s, CFG)
        times = playback_times(db, run_ids_for("C"))
    return s, times


def run(seeded, key, reference=None):
    args = (str(seeded[0].db_path), run_ids_for(key), reference, str(ROOT))
    return AppTest.from_function(page, args=args, default_timeout=60).run()


def html_of(app) -> str:
    return " ".join(e.proto.body for e in app.get("html"))


def test_cards_and_timeline_render_and_the_zone_can_be_changed(seeded):
    app = run(seeded, "C")
    assert not app.exception
    body = html_of(app)
    for name in ("Parking Lot", "Main Gate", "Warehouse", "Garage"):
        assert f"<h3>{name}</h3>" in body
    assert "Drone-wide gap: zone unknown" in body
    app.segmented_control(key="zone").set_value("warehouse").run()
    assert not app.exception
    body = html_of(app)
    assert 'class="ae-entry k-gap' in body and "Monitoring gap" in body
    app.segmented_control(key="zone").set_value("main_gate").run()
    body = html_of(app)
    assert "Unconfirmed — not a confirmed event" in body
    assert "unavailable (" not in body  # technical details are off by default
    app.toggle(key="zone_technical").set_value(True).run()
    body = html_of(app)
    assert "unavailable (" in body


def test_an_early_reference_time_shows_no_later_frames(seeded):
    app = run(seeded, "C", seeded[1][0])
    assert not app.exception
    body = html_of(app)
    later = run_ids_for("C")[0]
    with database_session(seeded[0]) as db:
        frames = db.ingestion.frames(later)
    hidden = [x.frame.description for x in frames if x.frame.timestamp > seeded[1][0]]
    from html import escape

    shown_now = {x.frame.description for x in frames if x.frame.timestamp <= seeded[1][0]}
    assert hidden
    assert all(escape(d) not in body for d in hidden if d not in shown_now)


def test_scenario_without_alerts_or_gaps_renders(seeded):
    app = run(seeded, "A")
    assert not app.exception
    body = html_of(app)
    assert "Confirmed empty sample" in body
    assert 'class="ae-entry k-gap' not in body
