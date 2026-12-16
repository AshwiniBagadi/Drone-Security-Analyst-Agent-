"""Phase 9: the MockLLMClient - interface contract, planning rules, determinism, honesty."""

import json

import pytest

from aeris.agent import ToolRegistry
from aeris.llm import LLMClient, MockLLMClient
from aeris.llm.models import LLMResponse, Message, ToolCall, ToolDefinition
from tests.unit.agent_builders import agent_for
from tests.unit.storage_builders import entry_frames

TOOLS = ToolRegistry().definitions()
MOCK = MockLLMClient()


def first(question):
    r = MOCK.complete(
        [Message(role="system", content="s"), Message(role="user", content=question)], TOOLS
    )
    return r


def planned(question):
    return [(c.name, c.arguments) for c in first(question).tool_calls]


def test_the_mock_satisfies_the_llm_client_interface():
    client: LLMClient = MockLLMClient()
    assert client.name and isinstance(first("alerts today?"), LLMResponse)


@pytest.mark.parametrize(
    ("question", "tool", "expected"),
    [
        ("What security alerts were generated yesterday?", "get_alerts", {"period": "yesterday"}),
        ("Show high severity alerts in the warehouse", "get_alerts",
         {"severity": "high", "zone": "warehouse"}),
        ("Which alerts are waiting for manual review?", "get_alerts",
         {"requires_manual_review": True}),
        ("Any restricted zone presence alerts?", "get_alerts",
         {"rule_id": "restricted_zone_presence"}),
        ("Were there any monitoring gaps in the warehouse?", "get_monitoring_gaps",
         {"zone": "warehouse"}),
        ("Is the garage empty at 3:30 pm yesterday?", "get_location_status",
         {"zone": "garage", "time_of_day": "15:30", "period": "yesterday"}),
        ("Is the warehouse empty at 09:10 on 2025-01-18?", "get_location_status",
         {"zone": "warehouse", "time_of_day": "09:10", "period": "2025-01-18"}),
        ("Any possible events at the main gate?", "get_candidate_events", {"zone": "main_gate"}),
        ("When was a blue SUV last seen?", "get_vehicle_history",
         {"color": "blue", "object_type": "suv"}),
        ("Which vehicles were observed today?", "get_vehicle_history", {"period": "today"}),
        ("Who entered the warehouse last week?", "get_events",
         {"zone": "warehouse", "period": "last_week"}),
        ("Has a person been observed inside the warehouse?", "search_observations",
         {"zone": "warehouse", "object_type": "person", "kind": "detection"}),
        ("Show all observations from the main gate between 2025-01-16T23:30 and 2025-01-17T00:10",
         "search_observations",
         {"zone": "main_gate", "start": "2025-01-16T23:30", "end": "2025-01-17T00:10"}),
        ("Show frames mentioning a white van this morning", "search_frames",
         {"text": "white van", "period": "this_morning"}),
        ("Search for a forklift", "search_text", {"text": "forklift"}),
    ],
)  # fmt: skip
def test_questions_become_the_expected_tool_calls(question, tool, expected):
    calls = planned(question)
    assert calls[0][0] == tool
    for key, value in expected.items():
        assert calls[0][1].get(key) == value, (key, calls[0][1])


def test_what_happened_asks_for_every_kind_of_record_of_that_zone():
    calls = planned("What happened near the garage today?")
    assert [n for n, _ in calls] == [
        "get_alerts", "get_events", "get_candidate_events", "get_monitoring_gaps",
    ]  # fmt: skip
    assert all(a == {"zone": "garage", "period": "today"} for _, a in calls)


def test_a_question_it_cannot_use_gets_a_clarification_not_a_guess():
    r = first("???")
    assert r.tool_calls == [] and "could not tell" in r.content


def test_tools_not_offered_are_not_requested():
    only = [t for t in TOOLS if t.name == "get_events"]
    r = MOCK.complete([Message(role="user", content="alerts today?")], only)
    assert r.tool_calls == [] and r.content


def test_the_mock_is_stateless_and_deterministic():
    msgs = [Message(role="user", content="Show high alerts")]
    assert (
        MOCK.complete(msgs, TOOLS)
        == MOCK.complete(msgs, TOOLS)
        == MockLLMClient().complete(msgs, TOOLS)
    )


def test_second_step_uses_the_first_tool_result_to_choose_the_next_call():
    q = "Show the evidence supporting alert ALR-001"
    start = [Message(role="user", content=q)]
    r1 = MOCK.complete(start, TOOLS)
    assert [c.name for c in r1.tool_calls] == ["get_alerts"]
    record = {"run_id": "RUN-X", "record_class": "alert", "alert": {"alert_id": "ALR-001"}}
    result = {"ok": True, "tool": "get_alerts", "found": True, "total": 1, "truncated": False,
              "records": [record]}  # fmt: skip
    history = [
        *start,
        Message(role="assistant", tool_calls=r1.tool_calls),
        Message(
            role="tool",
            tool_call_id=r1.tool_calls[0].id,
            name="get_alerts",
            content=json.dumps(result),
        ),
    ]
    r2 = MOCK.complete(history, TOOLS)
    assert [(c.name, c.arguments) for c in r2.tool_calls] == [
        ("get_alert_evidence", {"run_id": "RUN-X", "alert_id": "ALR-001"})
    ]
    assert r2.tool_calls[0].id != r1.tool_calls[0].id  # ids stay unique across rounds


def test_the_final_answer_only_contains_what_the_tool_results_contained():
    agent, _, p = agent_for(entry_frames())
    a = agent.ask("What alerts were generated?")
    assert [t.call.name for t in a.tool_calls] == ["get_alerts"]
    assert p.alerts.alerts[0].alert.message in a.text
    assert "Here is what the stored records show." in a.text


def test_a_tool_failure_is_reported_in_the_answer_not_hidden():
    agent, q, _ = agent_for(entry_frames())

    def boom(**_):
        raise RuntimeError("x")

    q.get_alerts = boom  # type: ignore[method-assign]
    a = agent.ask("What alerts were generated?")
    assert "The tool failed (tool_error)" in a.text and a.evidence == []


def test_message_and_response_models_reject_inconsistent_shapes():
    with pytest.raises(ValueError):
        LLMResponse()
    with pytest.raises(ValueError):
        LLMResponse(content="x", tool_calls=[ToolCall(id="1", name="t")])
    with pytest.raises(ValueError):
        Message(role="user", tool_calls=[ToolCall(id="1", name="t")])
    with pytest.raises(ValueError):
        Message(role="tool", content="r")
    assert ToolDefinition(name="t", description="d", parameters={}).name == "t"
