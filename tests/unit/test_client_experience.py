"""The client-facing presentation: plain wording, zone layout, structured analyst answers."""

from datetime import timedelta
from pathlib import Path

import pytest
from dashboard import labels
from dashboard.screens import answers

from aeris.app import database_session, playback_times, run_ids_for, seed_scenarios
from aeris.app.analyst import ask_with_records, context_for, make_client
from tests.unit.storage_builders import presence_frames, saved
from tests.unit.test_app_layer import CFG, settings

pytest.importorskip("streamlit")
from streamlit.testing.v1 import AppTest  # noqa: E402

ROOT = Path(__file__).resolve().parents[2]
TZ = "Asia/Kolkata"


@pytest.fixture(scope="module")
def db(tmp_path_factory):
    s = settings(tmp_path_factory.mktemp("client"))
    with database_session(s) as database:
        seed_scenarios(database, s, CFG)
        yield database


def ask(db, key, question, at=None):
    ids = run_ids_for(key)
    context = context_for(key, ids, at or playback_times(db, ids)[-1], TZ)
    return context, *ask_with_records(db, context, make_client("mock", {}, None), question)


def test_only_an_established_entry_is_worded_as_entering():
    assert "entered" in labels.headline("restricted_zone_entry", "warehouse", "person")
    for rule in ("restricted_zone_presence", "loitering"):
        assert "entered" not in labels.headline(rule, "warehouse", "person")
    assert labels.headline("loitering", "main_gate", None).startswith("An unidentified object")
    assert labels.duration(360) == "6 minutes" and labels.duration(75) == "1 minute 15 seconds"


def test_alert_records_match_the_stored_alerts(db):
    _, answer, records = ask(db, "B", "What alerts were raised?")
    cited = {(e.run_id, e.record_id) for e in answer.evidence if e.kind == "alert"}
    assert {(i.run_id, i.alert_id) for i in records.incidents} == cited
    stored = {a.alert.alert_id: a for a in db.alerts.alerts(run_ids_for("B")[0])}
    for i in records.incidents:
        a = stored[i.alert_id].alert
        assert (i.severity, i.zone, i.at) == (a.severity, a.zone, a.timestamp)
        assert i.recommendation == a.recommendation and i.object_type == "person"
    text = answers.short_answer(answer, records, TZ)
    assert text.startswith("2 security alerts")
    assert "entered the restricted Warehouse" in text and "stayed too long" in text


def test_sample_rows_come_only_from_cited_records(db):
    _, answer, records = ask(db, "B", "What alerts were raised?")
    frames = {e.record_id for e in answer.evidence if e.kind == "frame"}
    observations = {e.record_id for e in answer.evidence if e.kind == "observation"}
    assert records.samples
    for s in records.samples:
        assert s.frame_id in frames or observations & {o.observation_id for o in s.observations}
    stored = {
        f.frame.frame_id: f.frame.description for f in db.ingestion.frames(run_ids_for("B")[0])
    }
    assert all(stored[s.frame_id] == s.description for s in records.samples)


def test_no_records_is_said_plainly(db):
    ids = run_ids_for("B")
    early = playback_times(db, ids)[0] - timedelta(minutes=1)
    _, answer, records = ask(db, "B", "What alerts were raised?", at=early)
    assert records.nothing and not records.incidents
    text = answers.short_answer(answer, records, TZ)
    assert "No matching records" in text and "does not prove" in text


def test_nothing_after_the_playback_time_is_drawn(db):
    times = playback_times(db, run_ids_for("B"))
    middle = times[len(times) // 2]
    _, _, records = ask(db, "B", "Summarize what happened", at=middle)
    assert records.samples and all(s.at <= middle for s in records.samples)
    assert not records.incidents


def test_unconfirmed_activity_is_kept_apart_from_confirmed(db):
    _, _, records = ask(db, "C", "Summarize what happened")
    assert all(e["record_class"] == "confirmed_event" for e in records.events)
    assert all(c["record_class"] == "candidate_event" for c in records.candidates)


def analyst_page(db_path: str, root: str) -> None:
    import sys

    for entry in (root, root + "/src"):
        if entry not in sys.path:
            sys.path.insert(0, entry)
    from pathlib import Path

    from dashboard.screens import analyst

    from aeris.app import playback_times, run_ids_for
    from aeris.app.analyst import context_for
    from aeris.app.session import database_session
    from aeris.app.settings import AppSettings

    config = AppSettings.from_env(
        {"AERIS_DB_PATH": db_path, "AERIS_DEMO_MODE": "true"}, base_dir=Path(root)
    )
    ids = run_ids_for("B")
    with database_session(config) as database:
        at = playback_times(database, ids)[-1]
    analyst.page(config, context_for("B", ids, at, "Asia/Kolkata"))


def test_the_analyst_page_answers_a_suggestion_with_structured_sections(db):
    path = db.conn.execute("PRAGMA database_list").fetchone()[2]
    app = AppTest.from_function(analyst_page, args=(path, str(ROOT)), default_timeout=60).run()
    app.button(key="analyst_suggest_1").click().run()  # "What alerts were raised?"
    assert not app.exception and not app.error
    body = " ".join(e.proto.body for e in app.get("html"))
    for part in ("Short answer", "Recommended review", "Limitations", "Records cited"):
        assert part in body
    assert "Source frame" in body and "Looked up security alerts" in body
    assert "get_alerts" not in body and "{}" not in body  # no tool names or raw arguments
    assert [e.label.split(":")[0].split(" (")[0] for e in app.expander] == [
        "Supporting evidence",
        "Limitations",
        "How AERIS investigated",
    ]


def overview_page(db_path: str, run_id: str, root: str) -> None:
    import sys

    for entry in (root, root + "/src"):
        if entry not in sys.path:
            sys.path.insert(0, entry)
    from pathlib import Path

    from dashboard.screens import overview

    from aeris.config import load_config
    from aeris.storage import AerisDatabase

    with AerisDatabase(db_path) as database:
        config = load_config(Path(root) / "config" / "property.json")
        overview.render(database, config, [run_id], None, lambda *_: None)


def test_the_overview_points_at_an_alert_and_words_presence_correctly(tmp_path):
    path = tmp_path / "p.db"
    saved(presence_frames(), "r1", path)[0].close()
    app = AppTest.from_function(
        overview_page, args=(str(path), "r1", str(ROOT)), default_timeout=60
    ).run()
    assert not app.exception
    body = " ".join(e.proto.body for e in app.get("html"))
    assert "Investigate first" in body and "was seen inside the restricted" in body
    assert "entered the restricted" not in body
    assert "conceptual layout, not a map" in body and body.count('class="ae-card ae-zone') == 4
    assert [b.label for b in app.button] == ["Open this alert"]


def test_navigation_uses_the_client_names():
    source = (ROOT / "dashboard" / "app.py").read_text(encoding="utf-8")
    for title in (
        "Overview",
        "Zone Monitoring",
        "Security Alerts",
        "Activity History",
        "AI Security Analyst",
        "Demo & Settings",
    ):
        assert f'title="{title}"' in source
