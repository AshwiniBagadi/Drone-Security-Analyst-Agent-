"""Public demo mode: read-only, offline mock only, no key, existing records untouched."""

import shutil
import sqlite3
from datetime import UTC, datetime
from pathlib import Path

import pytest

from aeris.app import AppSettings, database_session, run_ids_for, seed_scenarios
from aeris.app.alerts import change_alert_status
from aeris.app.analyst import make_client, provider_options
from aeris.app.prepare import main as prepare
from aeris.app.session import is_read_only
from aeris.llm.errors import LLMConfigurationError
from aeris.storage import HistoryQueries
from tests.unit.gemini_fakes import SECRET
from tests.unit.test_app_layer import CFG, settings

pytest.importorskip("streamlit")
from streamlit.testing.v1 import AppTest  # noqa: E402

ROOT = Path(__file__).resolve().parents[2]
RUN_B = run_ids_for("B")[0]
NOW = datetime(2030, 1, 1, tzinfo=UTC)


def demo_env(db_path: Path, **extra: str) -> dict[str, str]:
    return {"AERIS_DEMO_MODE": "true", "AERIS_DB_PATH": str(db_path), **extra}


@pytest.fixture
def stored(tmp_path):
    """A database already seeded, as a developer's would be."""
    local = settings(tmp_path)
    with database_session(local) as db:
        seed_scenarios(db, local, CFG)
        dump = list(db.conn.iterdump())
    return AppSettings.from_env(demo_env(local.db_path), base_dir=ROOT), local, dump


def dump_of(local) -> list[str]:
    with database_session(local) as db:
        return list(db.conn.iterdump())


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        (None, False),
        ("", False),
        ("false", False),
        ("0", False),
        ("OFF", False),
        ("true", True),
        ("1", True),
        ("ture", True),  # a typo fails safe
    ],
)
def test_the_setting_is_off_locally_and_fails_safe(value, expected):
    env = {} if value is None else {"AERIS_DEMO_MODE": value}
    assert AppSettings.from_env(env, base_dir=ROOT).demo_mode is expected


def test_no_write_of_any_kind_succeeds_in_demo_mode(stored):
    demo, local, before = stored
    with database_session(demo) as db:
        assert is_read_only(db)
        for action in ("acknowledge", "resolve"):
            result = change_alert_status(db, RUN_B, "ALR-001", action, "note", NOW, 1)
            assert result.outcome == "read_only" and not result.ok
        record = db.alerts.alerts(RUN_B)[0]
        with pytest.raises(sqlite3.OperationalError, match="readonly"):
            db.update_alert(RUN_B, record)  # even bypassing the application function
        with pytest.raises(sqlite3.OperationalError, match="readonly"):
            db.conn.execute("DELETE FROM runs")
    assert dump_of(local) == before


def test_local_mode_keeps_the_alert_lifecycle(stored):
    _, local, _ = stored
    with database_session(local) as db:
        assert not is_read_only(db)
        assert change_alert_status(db, RUN_B, "ALR-001", "acknowledge", "", NOW, 1).ok


def test_hostile_search_text_changes_nothing(stored):
    demo, local, before = stored
    with database_session(demo) as db:
        for text in ("'; DROP TABLE runs; --", '" OR 1=1 NEAR(', "*", "a" * 2000, "\x00"):
            HistoryQueries(db.conn).search_text(text)
    assert dump_of(local) == before


def test_gemini_cannot_be_offered_or_built_and_nothing_is_read(tmp_path):
    env_file = tmp_path / ".env"
    env_file.write_text(f"GEMINI_API_KEY={SECRET}\n", encoding="utf-8")
    env = {"GEMINI_API_KEY": SECRET, "AERIS_LLM_PROVIDER": "gemini"}
    options = provider_options(env, env_file, demo_mode=True)
    assert options.available == ("mock",) and options.gemini_model is None
    with pytest.raises(LLMConfigurationError, match="public demo"):
        make_client("gemini", env, env_file, demo_mode=True)
    assert make_client("mock", env, env_file, demo_mode=True).name.startswith("mock")


# ------------------------------------------------------------------------------- dashboard
def run_app(monkeypatch, db_path: Path) -> AppTest:
    for name, value in demo_env(db_path, GEMINI_API_KEY=SECRET).items():
        monkeypatch.setenv(name, value)
    return AppTest.from_file(str(ROOT / "dashboard" / "app.py"), default_timeout=60).run()


def page_text(app: AppTest) -> str:
    parts = [e.proto.body for e in app.get("html")] + [c.value for c in app.caption]
    return " ".join(parts)


def test_demo_dashboard_says_so_and_offers_only_the_mock(stored, monkeypatch):
    demo, local, before = stored
    app = run_app(monkeypatch, demo.db_path)
    assert not app.exception and not app.error
    assert "public demo, read-only" in page_text(app)
    app.session_state["analyst_provider"] = "gemini"  # forced, as a tampered session would
    app.button(key="analyst_button").click().run()
    assert not app.exception
    assert app.segmented_control(key="analyst_provider").value == "mock"
    app.chat_input[0].set_value("What alerts were raised?").run()
    body = page_text(app)
    assert "ALR-002" in body and "Public demo: only the offline mock" in body
    assert "Gemini is not available" not in body and SECRET not in body
    assert dump_of(local) == before


def test_demo_startup_on_an_empty_database_seeds_without_a_key(tmp_path, monkeypatch):
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    monkeypatch.setenv("AERIS_DEMO_MODE", "true")
    monkeypatch.setenv("AERIS_DB_PATH", str(tmp_path / "new" / "a.db"))
    app = AppTest.from_file(str(ROOT / "dashboard" / "app.py"), default_timeout=60).run()
    assert not app.exception and not app.error
    assert "Active alerts" in page_text(app)


def alerts_page(db_path: str, root: str) -> None:
    import sys

    for entry in (root, root + "/src"):
        if entry not in sys.path:
            sys.path.insert(0, entry)
    from pathlib import Path

    import streamlit as st
    from dashboard.screens import alerts

    from aeris.app import run_ids_for
    from aeris.app.session import database_session
    from aeris.app.settings import AppSettings
    from aeris.config import load_config

    config = AppSettings.from_env(
        {"AERIS_DB_PATH": db_path, "AERIS_DEMO_MODE": "true"}, base_dir=Path(root)
    )
    run = run_ids_for("B")[0]
    st.session_state.setdefault("alert_selected", (run, "ALR-001"))
    # a forged pending confirmation must not reach the database
    st.session_state.setdefault("alert_pending", (run, "ALR-001", "resolve", 1))
    with database_session(config) as db:
        alerts.render(db, load_config(config.config_path), [run], None)


def test_demo_alerts_page_has_evidence_but_no_actions(stored):
    demo, local, before = stored
    app = AppTest.from_function(
        alerts_page, args=(str(demo.db_path), str(ROOT)), default_timeout=60
    ).run()
    assert not app.exception
    body = page_text(app)
    assert "Read-only public demo" in body and "Recommended action" in body
    assert [b.key for b in app.button] == ["back"] and not app.text_area
    assert dump_of(local) == before


# ------------------------------------------------------------------------------- start-up
def test_prepare_is_idempotent_and_reports_failures(tmp_path, capsys):
    env = demo_env(tmp_path / "db" / "a.db")
    assert prepare(env, ROOT) == 0 and prepare(env, ROOT) == 0
    assert "unchanged" in capsys.readouterr().out

    missing = demo_env(tmp_path / "b.db", AERIS_DATA_DIR=str(tmp_path / "nowhere"))
    assert prepare(missing, ROOT) == 1

    bad_config = tmp_path / "bad.json"
    bad_config.write_text("{", encoding="utf-8")
    assert prepare(demo_env(tmp_path / "c.db", AERIS_CONFIG=str(bad_config)), ROOT) == 1

    corrupt = tmp_path / "corrupt.db"
    corrupt.write_bytes(b"this is not a database" * 100)
    assert prepare(demo_env(corrupt), ROOT) == 1
    assert "Traceback" not in capsys.readouterr().err


@pytest.mark.parametrize("broken", ["corrupt_db", "bad_config", "bad_scenarios"])
def test_the_dashboard_explains_broken_setups_without_details(tmp_path, monkeypatch, broken):
    monkeypatch.setenv("AERIS_DB_PATH", str(tmp_path / "a.db"))
    if broken == "corrupt_db":
        (tmp_path / "a.db").write_bytes(b"this is not a database" * 100)
    elif broken == "bad_config":
        (tmp_path / "c.json").write_text("{", encoding="utf-8")
        monkeypatch.setenv("AERIS_CONFIG", str(tmp_path / "c.json"))
    else:
        shutil.copytree(ROOT / "data" / "raw", tmp_path / "raw")
        for file in (tmp_path / "raw").glob("*.json"):
            file.write_text("not json", encoding="utf-8")
        monkeypatch.setenv("AERIS_DATA_DIR", str(tmp_path / "raw"))
    app = AppTest.from_file(str(ROOT / "dashboard" / "app.py"), default_timeout=60).run()
    assert not app.exception
    shown = " ".join(e.value for e in app.error)
    assert shown and str(tmp_path) not in shown and "Traceback" not in shown


def test_an_unexpected_page_error_shows_only_its_type(stored, monkeypatch):
    def boom(*_args, **_kwargs):
        raise RuntimeError("C:/private/detail")

    demo, _, _ = stored
    monkeypatch.setattr("dashboard.screens.overview.build_overview", boom)
    app = run_app(monkeypatch, demo.db_path)
    shown = " ".join(e.value for e in app.error)
    assert "RuntimeError" in shown and "private" not in shown
