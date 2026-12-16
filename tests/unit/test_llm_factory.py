"""Phase 10A: provider selection and configuration (no network, no real key)."""

import pytest

from aeris.llm import (
    GeminiLLMClient,
    LLMConfigurationError,
    LLMSettings,
    MockLLMClient,
    create_llm_client,
    settings_from_env,
)
from aeris.llm.factory import read_env_file
from tests.unit.gemini_fakes import SECRET, FakeSdk


def test_mock_is_the_default_and_needs_no_key():
    s = settings_from_env({})
    assert s.provider == "mock" and isinstance(create_llm_client(s), MockLLMClient)
    assert isinstance(
        create_llm_client(settings_from_env({"AERIS_LLM_PROVIDER": "  MOCK "})), MockLLMClient
    )
    # a stray key does not switch provider
    assert settings_from_env({"GEMINI_API_KEY": SECRET}).provider == "mock"


def test_gemini_selection_uses_environment_model_and_key():
    env = {
        "AERIS_LLM_PROVIDER": "Gemini",
        "GEMINI_API_KEY": f" {SECRET} ",
        "AERIS_GEMINI_MODEL": "gemini-x.1",
    }
    s = settings_from_env(env)
    client = create_llm_client(s, sdk_client=FakeSdk())
    assert isinstance(client, GeminiLLMClient) and client.model == "gemini-x.1"
    assert s.gemini_api_key == SECRET


def test_gemini_model_defaults_when_not_configured():
    s = settings_from_env({"AERIS_LLM_PROVIDER": "gemini", "GEMINI_API_KEY": SECRET})
    assert s.gemini_model == "gemini-3.8-flash"


def test_gemini_without_a_key_is_a_clear_error():
    with pytest.raises(LLMConfigurationError, match="GEMINI_API_KEY"):
        settings_from_env({"AERIS_LLM_PROVIDER": "gemini"})
    with pytest.raises(LLMConfigurationError, match="GEMINI_API_KEY"):
        settings_from_env({"AERIS_LLM_PROVIDER": "gemini", "GEMINI_API_KEY": "  "})


@pytest.mark.parametrize("bad", ["openai", "gemni", "mock,gemini", "1"])
def test_invalid_provider_names_are_rejected_without_echoing_secrets(bad):
    with pytest.raises(
        LLMConfigurationError, match="AERIS_LLM_PROVIDER must be one of mock, gemini"
    ):
        settings_from_env({"AERIS_LLM_PROVIDER": bad, "GEMINI_API_KEY": SECRET})


def test_invalid_model_in_environment_is_rejected():
    with pytest.raises(LLMConfigurationError, match="AERIS_GEMINI_MODEL"):
        settings_from_env(
            {"AERIS_LLM_PROVIDER": "gemini", "GEMINI_API_KEY": SECRET, "AERIS_GEMINI_MODEL": "a b"}
        )


def test_settings_and_errors_never_show_the_key():
    s = settings_from_env({"AERIS_LLM_PROVIDER": "gemini", "GEMINI_API_KEY": SECRET})
    assert SECRET not in repr(s) and SECRET not in str(s) and "<set>" in repr(s)
    with pytest.raises(LLMConfigurationError) as err:
        settings_from_env({"AERIS_LLM_PROVIDER": "nope", "GEMINI_API_KEY": SECRET})
    assert SECRET not in str(err.value)
    assert SECRET not in repr(LLMSettings(provider="gemini", gemini_api_key=SECRET))


def test_env_file_is_only_read_when_named_and_real_environment_wins(tmp_path):
    f = tmp_path / ".env"
    f.write_text(
        '# comment\n\nAERIS_LLM_PROVIDER=gemini\nexport GEMINI_API_KEY="' + SECRET + '"\n'
        "AERIS_GEMINI_MODEL='gemini-file'\n",
        encoding="utf-8",
    )
    assert read_env_file(f)["GEMINI_API_KEY"] == SECRET
    assert settings_from_env({}, env_file=f).gemini_model == "gemini-file"
    assert (
        settings_from_env({"AERIS_GEMINI_MODEL": "from-env"}, env_file=f).gemini_model == "from-env"
    )
    assert settings_from_env({"AERIS_LLM_PROVIDER": "mock"}, env_file=f).provider == "mock"
    assert read_env_file(tmp_path / "missing.env") == {}


def test_default_environment_reading_uses_os_environ_only(monkeypatch):
    monkeypatch.delenv("AERIS_LLM_PROVIDER", raising=False)
    monkeypatch.setenv("GEMINI_API_KEY", SECRET)
    assert settings_from_env().provider == "mock"
    monkeypatch.setenv("AERIS_LLM_PROVIDER", "gemini")
    assert settings_from_env().provider == "gemini"


def test_missing_sdk_package_is_a_configuration_error(monkeypatch):
    import builtins

    real = builtins.__import__

    def fake(name, *a, **k):
        if name == "google" or name.startswith("google.genai"):
            raise ImportError("no module")
        return real(name, *a, **k)

    monkeypatch.setattr(builtins, "__import__", fake)
    with pytest.raises(LLMConfigurationError, match="google-genai"):
        GeminiLLMClient(SECRET)


def test_default_provider_drives_the_unchanged_agent_exactly_as_before():
    from tests.unit.agent_builders import agent_for
    from tests.unit.storage_builders import entry_frames

    llm = create_llm_client(settings_from_env({}))
    agent, _, p = agent_for(entry_frames(), llm)
    a = agent.ask("What alerts were generated?")
    assert llm.name == "mock-rule-based-v1" and a.status == "answered"
    assert [t.call.name for t in a.tool_calls] == ["get_alerts"]
    assert p.alerts.alerts[0].alert.alert_id in a.text
