"""Headless tests of the Historical Search page."""

from datetime import date, time
from pathlib import Path

import pytest

from aeris.app import database_session, run_ids_for, seed_scenarios
from tests.unit.storage_builders import saved
from tests.unit.test_app_layer import CFG, settings

pytest.importorskip("streamlit")
from streamlit.testing.v1 import AppTest  # noqa: E402

ROOT = Path(__file__).resolve().parents[2]


def page(db_path: str, run_ids: list[str], root: str) -> None:
    import sys

    for entry in (root, root + "/src"):
        if entry not in sys.path:
            sys.path.insert(0, entry)
    from pathlib import Path

    from dashboard.screens import search

    from aeris.config import load_config
    from aeris.storage import AerisDatabase

    with AerisDatabase(db_path) as db:
        config = load_config(Path(root) / "config" / "property.json")
        search.render(db, config, run_ids, None)


@pytest.fixture(scope="module")
def seeded(tmp_path_factory):
    s = settings(tmp_path_factory.mktemp("searchpage"))
    with database_session(s) as db:
        seed_scenarios(db, s, CFG)
    return s


def start(db_path, run_ids):
    args = (str(db_path), run_ids, str(ROOT))
    return AppTest.from_function(page, args=args, default_timeout=60).run()


def html_of(app) -> str:
    return " ".join(e.proto.body for e in app.get("html"))


def test_every_view_renders_and_a_result_can_be_inspected(seeded):
    app = start(seeded.db_path, run_ids_for("All"))
    for view, marker in [
        ("frames", "<th>Description</th>"),
        ("observations", "<th>Detected</th>"),
        ("events", "<th>Summary</th>"),
        ("candidates", "Unconfirmed — not a confirmed event"),
        ("vehicles", "not proof"),
    ]:
        app.segmented_control(key="hs_view").set_value(view).run()
        assert not app.exception
        assert marker in html_of(app), view
        pick = app.selectbox(key="hs_pick")
        pick.select_index(0).run()
        assert not app.exception
        assert 'class="ae-timeline"' in html_of(app)


def test_filters_narrow_results_and_bad_input_is_explained(seeded):
    app = start(seeded.db_path, run_ids_for("B"))
    app.selectbox(key="hs_zone").set_value("warehouse").run()
    app.text_input(key="hs_text").set_value("person").run()
    body = html_of(app)
    assert "B-F020" in body and "Main Gate" not in body
    app.text_input(key="hs_text").set_value("zebra").run()
    assert "No stored record matches" in html_of(app)
    app.text_input(key="hs_text").set_value("?!").run()
    assert "letters or digits" in app.warning[0].value
    app.text_input(key="hs_text").set_value("").run()
    app.time_input(key="hs_from_time").set_value(time(10, 0)).run()
    assert "needs a date" in app.warning[0].value
    app.date_input(key="hs_from_date").set_value(date(2025, 1, 18)).run()
    assert "No video samples were received" in html_of(app)


def test_truncation_and_escaping(tmp_path):
    from tests.unit.storage_builders import f

    hostile = "A person is <script>alert(1)</script> walking."
    path = tmp_path / "many.db"
    frames = [f(f"F{i:03}", i * 60, "garage", hostile) for i in range(55)]
    saved(frames, path=path)[0].close()
    app = start(path, ["r1"])
    assert not app.exception
    assert "Only 50 of 55" in app.warning[0].value
    body = html_of(app)
    assert "<script>" not in body and "&lt;script&gt;" in body


def test_the_page_is_reachable_from_the_navigation(seeded, monkeypatch):
    monkeypatch.setenv("AERIS_DB_PATH", str(seeded.db_path))
    app = AppTest.from_file(str(ROOT / "dashboard" / "app.py"), default_timeout=60).run()
    assert not app.exception
    assert 'url_path="search"' in (ROOT / "dashboard" / "app.py").read_text(encoding="utf-8")
