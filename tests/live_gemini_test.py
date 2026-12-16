"""OPT-IN live check against the real Gemini API (never part of the default test run).

Run it yourself, after putting your key in your own environment or a git-ignored ``.env``:

    $env:AERIS_RUN_LIVE_LLM = "1"        # PowerShell; the key itself is read from GEMINI_API_KEY
    python -m pytest tests/live_gemini_test.py -m live_llm -v

It sends REAL requests (they may count against your quota). It is skipped unless
``AERIS_RUN_LIVE_LLM=1`` AND a key is configured, and it never prints the key.
"""

import os
from pathlib import Path

import pytest

from aeris.agent import Agent
from aeris.llm import GeminiLLMClient, settings_from_env
from aeris.storage import HistoryQueries
from tests.unit.agent_builders import NOW_AFTER_LOCAL_MIDNIGHT, TZ, clock, scenario_db

ROOT = Path(__file__).resolve().parents[1]
pytestmark = [
    pytest.mark.live_llm,
    pytest.mark.skipif(
        os.environ.get("AERIS_RUN_LIVE_LLM") != "1",
        reason="live Gemini tests are opt-in: set AERIS_RUN_LIVE_LLM=1 and GEMINI_API_KEY",
    ),
]


@pytest.fixture(scope="module")
def agent():
    env = {**os.environ, "AERIS_LLM_PROVIDER": "gemini"}
    try:
        settings = settings_from_env(env, env_file=ROOT / ".env")
    except Exception as exc:  # noqa: BLE001 - report configuration problems, never the key
        pytest.skip(f"Gemini is not configured: {getattr(exc, 'user_message', type(exc).__name__)}")
    llm = GeminiLLMClient(
        settings.gemini_api_key,
        settings.gemini_model,
        api_version=settings.gemini_api_version,
        thinking_level=settings.gemini_thinking_level,
        max_retries=1,
    )
    db = scenario_db()
    return Agent(llm, HistoryQueries(db.conn), TZ, clock(NOW_AFTER_LOCAL_MIDNIGHT), max_rounds=6)


def test_gemini_answers_a_basic_question(agent):
    a = agent.ask("In one sentence, what can you tell me about this property's monitoring?")
    assert a.status == "answered", (a.text, a.llm_diagnostics)
    assert a.text.strip()


def test_gemini_calls_a_read_only_tool_through_the_agent_and_answers_with_evidence(agent):
    a = agent.ask("Has a person been observed inside the warehouse? Use the stored records.")
    assert a.status == "answered", (a.text, a.llm_diagnostics)
    assert any(t.ok for t in a.tool_calls), "Gemini never successfully used an offered tool"
    assert all(t.call.name in agent.registry.names() for t in a.tool_calls)
    assert a.evidence, "AERIS evidence block is missing"
    assert a.limitations, "AERIS limitations block is missing"
    assert not a.grounding_issues, a.grounding_issues
