"""Headless tests of the Alerts page. It is run directly (AppTest cannot switch to function pages),
with the same database the application layer would open."""

from pathlib import Path

import pytest

from aeris.app import database_session, seed_scenarios
from aeris.app.alerts import alert_detail
from aeris.storage import AerisDatabase
from tests.unit.storage_builders import ambiguous_frames, presence_frames, saved
from tests.unit.test_app_layer import CFG, settings

pytest.importorskip("streamlit")
from streamlit.testing.v1 import AppTest  # noqa: E402

ROOT = Path(__file__).resolve().parents[2]
B = "scenario_b_security"


def page(db_path: str, run_ids: list[str], root: str) -> None:
    import sys

    for entry in (root, root + "/src"):
        if entry not in sys.path:
            sys.path.insert(0, entry)
    from pathlib import Path

    from dashboard.screens import alerts

    from aeris.config import load_config
    from aeris.storage import AerisDatabase

    with AerisDatabase(db_path) as db:
        config = load_config(Path(root) / "config" / "property.json")
        alerts.render(db, config, run_ids, None)


def run(db_path, run_ids):
    args = (str(db_path), run_ids, str(ROOT))
    return AppTest.from_function(page, args=args, default_timeout=60).run()


def html_of(app) -> str:
    return " ".join(e.proto.body for e in app.get("html"))


@pytest.fixture
def seeded(tmp_path):
    s = settings(tmp_path)
    with database_session(s) as db:
        seed_scenarios(db, s, CFG)
    return s


def record(s, alert_id="ALR-001"):
    with database_session(s) as db:
        return alert_detail(db, B, alert_id).evidence.alert


def test_list_filters_and_investigation(seeded):
    app = run(seeded.db_path, [B])
    assert not app.exception
    assert "2 of 2 match" in html_of(app)
    app.selectbox(key="f_rule").set_value("loitering").run()
    assert "1 of 2 match" in html_of(app)
    app.button(key=f"open_{B}_ALR-001").click().run()
    assert not app.exception
    body = html_of(app)
    assert "Why AERIS flagged it" in body and "Supporting evidence" in body
    assert "Raised by rule · scenario time" in body
    app.button(key="back").click().run()
    assert app.selectbox(key="f_rule").value == "loitering"


def test_acknowledge_needs_confirmation_and_cancel_writes_nothing(seeded):
    app = run(seeded.db_path, [B])
    app.button(key=f"open_{B}_ALR-001").click().run()
    app.button(key="ask_acknowledge").click().run()
    assert record(seeded).status.value == "new"
    app.button(key="cancel").click().run()
    assert record(seeded).status.value == "new"
    app.button(key="ask_acknowledge").click().run()
    app.text_area[0].input("<b>on it</b>").run()
    app.button(key="confirm").click().run()
    assert not app.exception
    assert record(seeded).history[-1].note == "<b>on it</b>"
    body = html_of(app)
    assert "&lt;b&gt;on it&lt;/b&gt;" in body and "<b>on it</b>" not in body
    assert "Operator action · your clock" in body
    assert app.success


def test_resolve_requires_a_note(seeded):
    app = run(seeded.db_path, [B])
    app.button(key=f"open_{B}_ALR-001").click().run()
    app.button(key="ask_resolve").click().run()
    app.button(key="confirm").click().run()
    assert any("note" in w.value for w in app.warning)
    assert record(seeded).status.value == "new"
    app.text_area[0].input("checked").run()
    app.button(key="confirm").click().run()
    assert record(seeded).status.value == "resolved"
    assert "cannot be changed or deleted" in html_of(app)


def test_a_stale_confirmation_is_refused(seeded):
    first = run(seeded.db_path, [B])
    first.button(key=f"open_{B}_ALR-001").click().run()
    first.button(key="ask_acknowledge").click().run()
    second = run(seeded.db_path, [B])
    second.button(key=f"open_{B}_ALR-001").click().run()
    second.button(key="ask_acknowledge").click().run()
    second.button(key="confirm").click().run()
    first.button(key="confirm").click().run()
    assert any("changed since you opened it" in w.value for w in first.warning)
    assert len(record(seeded).history) == 2


@pytest.mark.parametrize(
    ("frames", "expected", "absent"),
    [
        (presence_frames, "NOT established: presence observed only", "Established: a transition"),
        (ambiguous_frames, "Possible match — not confirmed", "Linked across samples"),
    ],
)
def test_presence_and_ambiguity_are_labelled(tmp_path, frames, expected, absent):
    path = tmp_path / "s.db"
    saved(frames(), "r1", path)[0].close()
    app = run(path, ["r1"])
    app.button(key="open_r1_ALR-001").click().run()
    assert not app.exception
    body = html_of(app)
    assert expected in body and absent not in body


def test_an_incomplete_stored_alert_gives_a_readable_error(tmp_path, monkeypatch):
    path = tmp_path / "bad.db"
    monkeypatch.setenv("AERIS_DB_PATH", str(path))
    app = AppTest.from_file(str(ROOT / "dashboard" / "app.py"), default_timeout=60).run()
    with AerisDatabase(path) as db:
        db.conn.execute("DELETE FROM alert_frames")
    app.run()
    assert not app.exception
    assert any("incomplete" in e.value for e in app.error)
