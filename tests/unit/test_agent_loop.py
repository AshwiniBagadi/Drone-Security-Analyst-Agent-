"""Phase 9: the orchestration loop with a scripted fake model (no mock heuristics involved)."""

import json

import pytest

from aeris.agent import SYSTEM_PROMPT, Agent
from aeris.llm.models import LLMResponse, ToolCall
from tests.unit.agent_builders import (
    NOW,
    NOW_AFTER_LOCAL_MIDNIGHT,
    TZ,
    ScriptedLLM,
    agent_for,
    ask_tools,
    call,
    clock,
    last_tool_content,
    say,
)
from tests.unit.storage_builders import ambiguous_frames, entry_frames


def make(llm, frames=None, **kwargs):
    agent, q, p = agent_for(frames or entry_frames(), llm, **kwargs)
    return agent, p


def alert_id_from(messages) -> str:
    return json.loads(last_tool_content(messages))["records"][0]["alert"]["alert_id"]


def test_final_answer_without_tool_calls_is_flagged_as_not_evidence_based():
    llm = ScriptedLLM(say("I can help with questions about the property."))
    agent, _ = make(llm)
    a = agent.ask("hello?")
    assert a.status == "answered" and a.rounds == 0 and a.tool_calls == [] and a.evidence == []
    assert "not based on stored evidence" in a.limitations[0]
    assert len(llm.seen) == 1


def test_normal_tool_call_flow_runs_the_tool_and_returns_the_result_to_the_model():
    llm = ScriptedLLM(
        ask_tools(call("get_alerts", "call-1", severity="high")),
        lambda m: say(f"There is one high alert: {alert_id_from(m)}."),
    )
    agent, p = make(llm)
    a = agent.ask("Any high alerts?")
    expected = p.alerts.alerts[0].alert.alert_id
    assert a.status == "answered" and expected in a.text and a.rounds == 1
    (rec,) = a.tool_calls
    assert (rec.call.name, rec.ok, rec.record_count, rec.round) == ("get_alerts", True, 1, 1)
    # the second model call saw: system, user, assistant(tool call), tool(result), in that order
    roles = [m.role for m in llm.seen[1]]
    assert roles == ["system", "user", "assistant", "tool"]
    assert llm.seen[1][2].tool_calls[0].id == "call-1" and llm.seen[1][3].tool_call_id == "call-1"
    assert any(e.kind == "alert" and e.record_id == expected for e in a.evidence)
    assert llm.tools_seen[0] and {t.name for t in llm.tools_seen[0]} >= {"get_alerts"}


def test_multiple_sequential_tool_calls_where_the_second_depends_on_the_first():
    def second(messages):
        data = json.loads(last_tool_content(messages))
        rec = data["records"][0]
        return ask_tools(call("get_alert_evidence", "c2", run_id=rec["run_id"],
                              alert_id=rec["alert"]["alert_id"]))  # fmt: skip

    llm = ScriptedLLM(ask_tools(call("get_alerts", "c1")), second, say("Done."))
    agent, _ = make(llm)
    a = agent.ask("Show the alert and its evidence")
    assert [(t.round, t.call.name) for t in a.tool_calls] == [
        (1, "get_alerts"),
        (2, "get_alert_evidence"),
    ]
    assert a.rounds == 2 and len(llm.seen) == 3
    kinds = {e.kind for e in a.evidence}
    assert {"alert", "event", "observation", "frame"} <= kinds


def test_several_calls_in_one_round_are_all_executed_in_order():
    llm = ScriptedLLM(
        ask_tools(call("get_alerts", "a"), call("get_monitoring_gaps", "b")), say("ok")
    )
    agent, _ = make(llm)
    a = agent.ask("alerts and gaps")
    assert [t.call.id for t in a.tool_calls] == ["a", "b"] and {t.round for t in a.tool_calls} == {
        1
    }
    assert [m.tool_call_id for m in llm.seen[1] if m.role == "tool"] == ["a", "b"]


def test_unknown_tool_is_refused_reported_to_the_model_and_not_claimed_as_run():
    llm = ScriptedLLM(
        ask_tools(call("run_shell", "x", command="rm -rf /")),
        lambda m: say("The tool failed: " + json.loads(last_tool_content(m))["error"]),
    )
    agent, _ = make(llm)
    a = agent.ask("do something")
    (rec,) = a.tool_calls
    assert not rec.ok and rec.error_code == "unknown_tool" and rec.record_count == 0
    assert "unknown_tool" in a.text and a.evidence == []
    assert "not based on stored evidence" in a.limitations[0]


def test_invalid_arguments_are_reported_back_and_the_model_can_retry():
    llm = ScriptedLLM(
        ask_tools(call("get_alerts", "bad", zone="basement")),
        ask_tools(call("get_alerts", "good", zone="warehouse")),
        say("Retried."),
    )
    agent, _ = make(llm)
    a = agent.ask("alerts in the basement")
    assert [(t.call.id, t.ok, t.error_code) for t in a.tool_calls] == [
        ("bad", False, "invalid_arguments"),
        ("good", True, None),
    ]
    first_result = json.loads(next(m.content for m in llm.seen[1] if m.role == "tool"))
    assert first_result["ok"] is False and "zone" in first_result["message"]
    assert a.evidence  # the successful retry produced evidence


def test_tool_execution_error_is_contained():
    agent, q, _ = agent_for(
        entry_frames(), ScriptedLLM(ask_tools(call("get_alerts")), say("sorry"))
    )

    def boom(**_):
        raise RuntimeError("/private/path/aeris.db is locked")

    q.get_alerts = boom  # type: ignore[method-assign]
    a = agent.ask("alerts?")
    assert a.status == "answered" and a.tool_calls[0].error_code == "tool_error"
    assert "/private" not in a.full_text() and "aeris.db" not in a.full_text()
    assert "not based on stored evidence" in a.limitations[0]


def test_maximum_rounds_are_enforced_and_the_loop_terminates():
    loop = [ask_tools(call("get_alerts", f"c{i}")) for i in range(10)]
    llm = ScriptedLLM(*loop)
    agent, _ = make(llm, max_rounds=3)
    a = agent.ask("never ends")
    assert a.status == "max_rounds" and a.rounds == 3 and len(a.tool_calls) == 3
    assert len(llm.seen) == 4  # 3 rounds + the request that was refused
    assert "Stopped after 3 tool rounds" in a.text and a.evidence  # partial evidence kept


def test_calls_beyond_the_per_round_cap_are_refused_not_run():
    llm = ScriptedLLM(ask_tools(*[call("get_alerts", f"c{i}") for i in range(6)]), say("ok"))
    agent, _ = make(llm, max_calls_per_round=2)
    a = agent.ask("many")
    assert [t.ok for t in a.tool_calls] == [True, True] + [False] * 4
    assert {t.error_code for t in a.tool_calls[2:]} == {"too_many_calls"}


def test_a_reused_call_id_is_not_executed_twice():
    llm = ScriptedLLM(
        ask_tools(call("get_alerts", "same")), ask_tools(call("get_alerts", "same")), say("x")
    )
    agent, _ = make(llm)
    a = agent.ask("again")
    assert [t.ok for t in a.tool_calls] == [True, False]


@pytest.mark.parametrize(
    "reply",
    [
        None,
        "just a string",
        {"content": "dict"},
        42,
        LLMResponse.model_construct(content=None, tool_calls=[]),
        LLMResponse.model_construct(content="both", tool_calls=[ToolCall(id="1", name="x")]),
    ],
)
def test_malformed_model_responses_end_safely(reply):
    agent, _ = make(ScriptedLLM(reply))
    a = agent.ask("anything")
    assert a.status == "malformed_response" and a.tool_calls == [] and a.evidence == []
    assert "malformed" in a.text


def test_a_failing_model_provider_is_reported_not_raised():
    agent, _ = make(ScriptedLLM(ConnectionError("network down")))
    a = agent.ask("anything")
    assert a.status == "llm_error" and "ConnectionError" in a.text and "network down" not in a.text


def test_a_model_claiming_to_have_run_a_tool_is_not_given_a_trace_or_evidence():
    agent, _ = make(ScriptedLLM(say("I ran get_alerts and found alert ALR-001 in the warehouse.")))
    a = agent.ask("alerts?")
    assert a.tool_calls == [] and a.evidence == []  # the trace only records real executions
    assert a.status == "answered" and a.grounding_issues  # ALR-001 was never retrieved
    assert "ALR-001" not in a.text or "withheld" in a.text
    assert "withheld" in a.text and "not based on stored evidence" in a.limitations[0]


def test_empty_question_is_rejected():
    agent, _ = make(ScriptedLLM())
    with pytest.raises(ValueError):
        agent.ask("   ")


def test_invalid_agent_limits_are_rejected():
    for kw in ({"max_rounds": 0}, {"max_calls_per_round": 0}):
        with pytest.raises(ValueError):
            agent_for(entry_frames(), ScriptedLLM(), **kw)


def test_system_prompt_states_timezone_and_the_property_date_from_the_injected_clock():
    llm = ScriptedLLM(say("ok"))
    agent, q, _ = agent_for(entry_frames(), llm)
    agent.ask("hi")
    system = llm.seen[0][0].content
    assert TZ in system and "2025-01-18" in system and "Never invent" in SYSTEM_PROMPT
    # a clock just after local midnight but still the previous UTC day -> property date differs
    llm2 = ScriptedLLM(say("ok"))
    Agent(llm2, q, TZ, clock(NOW_AFTER_LOCAL_MIDNIGHT)).ask("hi")
    assert "2025-01-17" in llm2.seen[0][0].content


def test_the_clock_is_read_once_per_question():
    ticks = []

    def ticking():
        ticks.append(1)
        return NOW

    agent, q, _ = agent_for(entry_frames(), ScriptedLLM(ask_tools(call("get_events")), say("ok")))
    agent.clock = ticking
    agent.ask("events today?")
    assert len(ticks) == 1


def test_identical_conversations_give_identical_answers():
    def once():
        agent, _ = make(ScriptedLLM(ask_tools(call("get_alerts")), say("done")), ambiguous_frames())
        return agent.ask("alerts?").model_dump()

    assert once() == once()
