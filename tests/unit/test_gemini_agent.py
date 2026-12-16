"""Phase 10A: the real agent loop driven by the Gemini adapter over a FAKE SDK.

Proves the adapter only *requests* tools: the agent and ToolRegistry validate and execute, and an
evidence/limitations block is still added by AERIS code.
"""

import pytest

from aeris.agent import Agent
from aeris.llm import GeminiLLMClient
from tests.unit.agent_builders import NOW, TZ, agent_for, clock
from tests.unit.gemini_fakes import (
    SECRET,
    ConnectError,
    FakeApiError,
    FakeSdk,
    fcall,
    interaction,
    text,
    thought,
)
from tests.unit.storage_builders import entry_frames


def build(*script, frames=None, **kw):
    sdk = FakeSdk(*script)
    llm = GeminiLLMClient(SECRET, "gemini-test", sdk_client=sdk, sleep=lambda _s: None, **kw)
    agent, q, p = agent_for(frames or entry_frames(), llm)
    return agent, sdk, q, p


def answer_with_alert_id(request):
    import json

    result = next(s for s in request["input"] if s["type"] == "function_result")
    alert_id = json.loads(result["result"][0]["text"])["records"][0]["alert"]["alert_id"]
    return interaction(text(f"There is one alert: {alert_id}."))


def test_gemini_requests_a_tool_the_agent_runs_and_gemini_writes_the_final_answer():
    agent, sdk, _, p = build(
        interaction(
            thought(), fcall("g-1", "get_alerts", severity="high"), status="requires_action"
        ),
        answer_with_alert_id,
    )
    a = agent.ask("Any high alerts?")
    alert_id = p.alerts.alerts[0].alert.alert_id
    assert a.status == "answered" and alert_id in a.text and a.rounds == 1
    (rec,) = a.tool_calls
    assert (rec.call.id, rec.call.name, rec.ok) == ("g-1", "get_alerts", True)
    assert any(e.kind == "alert" and e.record_id == alert_id for e in a.evidence)  # AERIS evidence
    assert "Evidence:" in a.full_text()  # the AERIS evidence block is appended to Gemini's text
    req2 = sdk.requests[1]["input"]
    assert [s["type"] for s in req2] == [
        "user_input",
        "thought",
        "function_call",
        "function_result",
    ]
    assert req2[3]["call_id"] == "g-1"
    assert "get_alerts" in {t["name"] for t in sdk.requests[0]["tools"]}
    assert sdk.requests[0]["store"] is False and "AERIS" in sdk.requests[0]["system_instruction"]


def test_multiple_rounds_through_the_agent():
    agent, sdk, _, _ = build(
        interaction(fcall("a", "get_alerts")),
        interaction(fcall("b", "get_monitoring_gaps"), fcall("c", "get_events")),
        interaction(text("Summary without ids.")),
    )
    a = agent.ask("Summarise")
    assert [(t.round, t.call.id) for t in a.tool_calls] == [(1, "a"), (2, "b"), (2, "c")]
    assert a.rounds == 2 and len(sdk.requests) == 3
    assert [s["call_id"] for s in sdk.requests[2]["input"] if s["type"] == "function_result"] == [
        "a",
        "b",
        "c",
    ]


def test_text_only_answer_is_flagged_as_not_evidence_based():
    agent, _, _, _ = build(interaction(text("I can answer questions about the property.")))
    a = agent.ask("hello")
    assert (
        a.status == "answered"
        and a.tool_calls == []
        and "not based on stored evidence" in a.limitations[0]
    )


@pytest.mark.parametrize("name", ["run_shell", "delete_run", "os.system", "GET_ALERTS"])
def test_gemini_cannot_run_anything_outside_the_registry(name):
    agent, sdk, q, _ = build(
        interaction(fcall("x", name, command="rm -rf /")), interaction(text("sorry"))
    )
    a = agent.ask("do it")
    (rec,) = a.tool_calls
    assert not rec.ok and rec.error_code == "unknown_tool"
    assert "unknown_tool" in sdk.requests[1]["input"][-1]["result"][0]["text"]  # told to Gemini


def test_invalid_arguments_from_gemini_are_rejected_by_the_registry_not_the_adapter():
    agent, _, _, _ = build(
        interaction(fcall("v", "get_alerts", zone="basement")), interaction(text("ok"))
    )
    (rec,) = agent.ask("alerts in the basement").tool_calls
    assert rec.error_code == "invalid_arguments"


def test_tools_are_offered_as_plain_declarations_with_no_callables():
    agent, sdk, _, _ = build(interaction(text("x")))
    agent.ask("hi")
    for t in sdk.requests[0]["tools"]:
        assert set(t) == {"type", "name", "description", "parameters"} and t["type"] == "function"
    assert not any(callable(v) for r in sdk.requests for v in r.values())


@pytest.mark.parametrize(
    ("exc", "phrase"),
    [
        (FakeApiError(401, "bad"), "rejected the API key"),
        (FakeApiError(429, "quota"), "rate limit"),
        (ConnectError("down"), "could not be reached"),
        (FakeApiError(500, "x"), "reported an error"),
    ],
)
def test_provider_failures_become_a_safe_llm_error_answer(exc, phrase):
    agent, _, _, _ = build(*[exc] * 4)
    a = agent.ask("alerts?")
    assert a.status == "llm_error" and phrase in a.text
    assert SECRET not in a.full_text() and "Traceback" not in a.full_text()
    assert a.tool_calls == [] and a.evidence == []


def test_failure_in_a_later_round_keeps_the_trace_and_never_touches_the_database():
    agent, _, q, _ = build(interaction(fcall("f", "get_alerts")), FakeApiError(401), max_retries=0)
    before = q.conn.total_changes
    a = agent.ask("alerts?")
    assert a.status == "llm_error" and [t.call.id for t in a.tool_calls] == ["f"] and a.evidence
    assert q.conn.total_changes == before


def test_malformed_and_empty_gemini_replies_end_the_question_safely():
    agent, _, _, _ = build(
        interaction(),
        interaction({"type": "function_call", "id": "", "name": "t", "arguments": {}}),
    )
    a = agent.ask("one")
    assert a.status == "llm_error" and "empty reply" in a.text
    b = agent.ask("two")
    assert b.status == "llm_error" and "malformed reply" in b.text


def test_answer_citing_an_unretrieved_record_is_still_withheld():
    agent, _, _, _ = build(
        interaction(fcall("c", "get_alerts")), interaction(text("Alert ALR-777 exists."))
    )
    a = agent.ask("alerts?")
    assert a.grounding_issues and a.text.startswith("The drafted answer was withheld")


def test_clock_and_property_date_reach_gemini_through_the_system_instruction():
    sdk = FakeSdk(interaction(text("ok")))
    llm = GeminiLLMClient(SECRET, sdk_client=sdk)
    _, q, _ = agent_for(entry_frames())
    Agent(llm, q, TZ, clock(NOW)).ask("hi")
    assert "2025-01-18" in sdk.requests[0]["system_instruction"]


def test_adapter_parses_real_sdk_response_types():
    pytest.importorskip("google.genai")
    from google.genai._gaos.google_genai import interactions as sdk_types

    it1 = sdk_types.Interaction.model_validate(
        {
            "id": "i1",
            "status": "requires_action",
            "steps": [
                {"type": "thought", "signature": "sig"},
                {
                    "type": "function_call",
                    "id": "fc1",
                    "name": "get_alerts",
                    "arguments": {"zone": "warehouse"},
                },
            ],
        }
    )
    it2 = sdk_types.Interaction.model_validate(
        {
            "id": "i2",
            "status": "completed",
            "steps": [{"type": "model_output", "content": [{"type": "text", "text": "done"}]}],
        }
    )
    sdk = FakeSdk(it1, it2)
    llm = GeminiLLMClient(SECRET, sdk_client=sdk)
    from aeris.llm import Message

    first = llm.complete([Message(role="user", content="q")], [])
    assert first.tool_calls[0].id == "fc1" and first.tool_calls[0].arguments == {
        "zone": "warehouse"
    }
    h = [
        Message(role="user", content="q"),
        Message(role="assistant", tool_calls=first.tool_calls),
        Message(role="tool", tool_call_id="fc1", content="{}"),
    ]
    assert llm.complete(h, []).content == "done"
    echoed = sdk.requests[1]["input"]
    assert echoed[1] == {"type": "thought", "signature": "sig"}
    assert echoed[2] == {
        "type": "function_call",
        "id": "fc1",
        "name": "get_alerts",
        "arguments": {"zone": "warehouse"},
    }
