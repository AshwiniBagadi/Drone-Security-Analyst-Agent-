"""Headless tests of the analyst drawer. Env is passed in: no ``.env``, no real key, no network."""

from pathlib import Path

import pytest

from aeris.app import database_session, seed_scenarios
from aeris.llm.gemini import GeminiLLMClient
from tests.unit.gemini_fakes import SECRET, FakeApiError, FakeSdk
from tests.unit.test_app_layer import CFG, settings

pytest.importorskip("streamlit")
from streamlit.testing.v1 import AppTest  # noqa: E402

ROOT = Path(__file__).resolve().parents[2]


def page(db_path: str, env: dict, root: str) -> None:
    import sys

    for entry in (root, root + "/src"):
        if entry not in sys.path:
            sys.path.insert(0, entry)
    from pathlib import Path

    import streamlit as st
    from dashboard.screens import analyst

    from aeris.app import playback_times, run_ids_for
    from aeris.app.analyst import context_for
    from aeris.app.session import database_session
    from aeris.app.settings import AppSettings

    config = AppSettings.from_env({"AERIS_DB_PATH": db_path}, base_dir=Path(root))
    selection = st.session_state.get("selection", "All")
    ids = run_ids_for(selection)
    with database_session(config) as db:
        times = playback_times(db, ids)
    analyst.launcher(config, context_for(selection, ids, times[-1], "Asia/Kolkata"), None, env)


@pytest.fixture(scope="module")
def seeded(tmp_path_factory):
    s = settings(tmp_path_factory.mktemp("drawer"))
    with database_session(s) as db:
        seed_scenarios(db, s, CFG)
    return s


def opened(seeded, env=None):
    args = (str(seeded.db_path), env or {}, str(ROOT))
    app = AppTest.from_function(page, args=args, default_timeout=60).run()
    app.button(key="analyst_button").click().run()
    return app


def html_of(app) -> str:
    return " ".join(e.proto.body for e in app.get("html"))


def test_the_drawer_opens_with_mock_active_and_no_key(seeded):
    app = opened(seeded)
    assert not app.exception
    assert app.segmented_control(key="analyst_provider").value == "mock"
    text = " ".join(c.value for c in app.caption)
    assert "Active: Mock" in text and "Gemini is not available" in text
    assert "Context: all scenarios" in html_of(app)


def test_ask_see_evidence_then_start_a_new_chat(seeded):
    app = opened(seeded)
    app.chat_input[0].set_value("What alerts were raised?").run()
    assert not app.exception
    body = html_of(app)
    assert "What alerts were raised?" in body and "Answered" in body
    assert "ALR-002" in body and "Looked up security alerts" in body and "Limitations" in body
    app.chat_input[0].set_value("Were there any <b>monitoring gaps</b>?").run()
    body = html_of(app)
    assert "<b>monitoring" not in body and "&lt;b&gt;monitoring" in body
    assert len(app.session_state["analyst_history"]) == 2
    app.button(key="analyst_reset").click().run()
    assert app.session_state["analyst_history"] == []


def test_changing_the_context_clears_old_answers(seeded):
    app = opened(seeded)
    app.chat_input[0].set_value("What alerts were raised?").run()
    app.session_state["selection"] = "A"
    app.run()
    assert app.session_state["analyst_history"] == []
    assert "cleared" in app.info[0].value
    assert "ALR-002" not in html_of(app)


def test_a_gemini_failure_is_shown_and_mock_must_be_chosen(seeded, monkeypatch):
    def fake(configured, **_):
        sdk = FakeSdk(FakeApiError(401, "API key not valid"))
        return GeminiLLMClient(configured.gemini_api_key, sdk_client=sdk, sleep=lambda _: None)

    import aeris.app.analyst as composition

    real = composition.create_llm_client
    monkeypatch.setattr(
        composition,
        "create_llm_client",
        lambda s: fake(s) if s.provider == "gemini" else real(s),
    )
    app = opened(seeded, {"GEMINI_API_KEY": SECRET})
    app.segmented_control(key="analyst_provider").set_value("gemini").run()
    app.chat_input[0].set_value("What alerts were raised?").run()
    assert not app.exception
    body = html_of(app)
    assert "Model error" in body and "Mock (offline rules)" not in body  # no silent fallback
    everything = body + " ".join(c.value for c in app.caption)
    assert SECRET not in everything and SECRET not in str(app.session_state["analyst_history"])
    app.button(key="analyst_to_mock").click().run()
    assert app.segmented_control(key="analyst_provider").value == "mock"
    app.chat_input[0].set_value("What alerts were raised?").run()
    assert "Answered" in html_of(app)


def test_an_unexpected_failure_shows_only_its_type(seeded, monkeypatch):
    import aeris.app.analyst as composition

    def boom(*_args, **_kwargs):
        raise RuntimeError(r"C:\secret\path")

    monkeypatch.setattr(composition, "create_llm_client", boom)
    app = opened(seeded)
    app.chat_input[0].set_value("alerts").run()
    assert "RuntimeError" in app.error[0].value and "secret" not in app.error[0].value


def test_the_full_app_has_the_entry_point(seeded, monkeypatch, tmp_path):
    monkeypatch.setenv("AERIS_DB_PATH", str(seeded.db_path))
    monkeypatch.setenv("AERIS_ENV_FILE", str(tmp_path / "none.env"))
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    app = AppTest.from_file(str(ROOT / "dashboard" / "app.py"), default_timeout=60).run()
    app.button(key="analyst_button").click().run()
    assert not app.exception
    app.chat_input[0].set_value("What alerts were raised?").run()
    assert "ALR-002" in html_of(app)


def test_the_context_line_shows_a_scenario_named_in_the_question(seeded):
    app = opened(seeded)
    app.chat_input[0].set_value("alerts in scenario B").run()
    assert not app.exception
    captions = [c.value for c in app.caption if c.value.startswith("Context:")]
    assert captions and captions[-1].startswith("Context: scenario B, records up to")
