"""The dashboard analyst's composition: scope, reference time, providers. No network, no key."""

import json
import logging
import re
from datetime import datetime, timedelta

import pytest

from aeris.agent.tools import DEFAULT_TOOLS, ToolContext, ToolRegistry
from aeris.app import database_session, playback_times, run_ids_for, seed_scenarios
from aeris.app.analyst import (
    AnalystContext,
    ask,
    context_for,
    make_client,
    provider_options,
)
from aeris.app.scoped_history import ScopedHistory
from aeris.llm.errors import LLMConfigurationError
from aeris.llm.gemini import GeminiLLMClient
from aeris.llm.mock import MockLLMClient
from aeris.llm.models import ToolCall
from aeris.models.common import Zone
from aeris.storage import HistoryQueries
from tests.unit.agent_builders import ScriptedLLM, ask_tools, call, say
from tests.unit.gemini_fakes import SECRET, FakeApiError, FakeSdk, fcall, interaction, text
from tests.unit.storage_builders import BLUE, EMPTY, ambiguous_frames, f, presence_frames, saved
from tests.unit.test_app_layer import CFG, settings

TZ = "Asia/Kolkata"
ALL_RUNS = run_ids_for("All")
_STAMP = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}")


@pytest.fixture(scope="module")
def db(tmp_path_factory):
    s = settings(tmp_path_factory.mktemp("analyst"))
    with database_session(s) as database:
        seed_scenarios(database, s, CFG)
        yield database


def context(db, key="All", at=None) -> AnalystContext:
    ids = run_ids_for(key)
    return context_for(key, ids, at or playback_times(db, ids)[-1], TZ)


def run_tool(history, now, name, **arguments):
    ctx = ToolContext(history, TZ, now, 500, 10_000_000)
    result = ToolRegistry().execute(ToolCall(id="c", name=name, arguments=arguments), ctx)
    assert result.ok, result.error_message
    return result.output


def every_output(db, ids, now):
    """All tools, plus evidence for every stored alert and every zone's status."""
    history = ScopedHistory(db, ids, now)
    for tool in DEFAULT_TOOLS:
        if tool.name == "search_text":
            yield run_tool(history, now, tool.name, text="person")
            yield run_tool(history, now, tool.name, text="warehouse")
        elif tool.name == "get_location_status":
            for zone in Zone:
                yield run_tool(history, now, tool.name, zone=zone.value, at=now.isoformat())
        elif tool.name == "get_alert_evidence":
            for run in ALL_RUNS:
                for alert_id in ("ALR-001", "ALR-002"):
                    yield run_tool(history, now, tool.name, run_id=run, alert_id=alert_id)
        else:
            yield run_tool(history, now, tool.name)


def walk(node, path=()):
    if isinstance(node, dict):
        for k, v in node.items():
            yield from walk(v, (*path, k))
    elif isinstance(node, list):
        for v in node:
            yield from walk(v, path)
    else:
        yield path, node


@pytest.mark.parametrize("key", ["A", "B", "C", "All"])
def test_no_tool_returns_anything_outside_the_scope_or_after_the_time(db, key):
    ids = run_ids_for(key)
    frames = {
        (run, x.frame.frame_id): x.frame.timestamp
        for run in ALL_RUNS
        for x in db.ingestion.frames(run)
    }
    for now in playback_times(db, ids):
        for output in every_output(db, ids, now):
            for path, value in walk(output):
                if not isinstance(value, str):
                    continue
                if path[-1] == "run_id" and value in ALL_RUNS:
                    assert value in ids, (output["tool"], path)
                if _STAMP.match(value) and not {"range", "asked_at", "at"} & set(path):
                    assert datetime.fromisoformat(value) <= now, (output["tool"], path, value)
            for record in output["records"]:
                for path, value in walk(record):
                    if path and path[-1] in ("frame_id", "frame_ids") and "run_id" in record:
                        if (record["run_id"], value) in frames:
                            assert frames[record["run_id"], value] <= now, (output["tool"], path)


def test_with_everything_visible_the_scope_changes_no_record(db):
    now = playback_times(db, ALL_RUNS)[-1]
    plain, scoped = HistoryQueries(db.conn), ScopedHistory(db, ALL_RUNS, now)
    for method in ("search_observations", "get_events", "get_candidate_events", "get_alerts"):
        expected = {(r.run_id, r.item.model_dump_json()) for r in getattr(plain, method)()}
        actual = {(r.run_id, r.item.model_dump_json()) for r in getattr(scoped, method)()}
        assert actual == expected, method


def test_a_run_outside_the_scope_does_not_exist(db):
    now = playback_times(db, ALL_RUNS)[-1]
    history = ScopedHistory(db, run_ids_for("A"), now)
    other = run_ids_for("B")[0]
    assert run_tool(history, now, "search_frames", run_id=other)["total"] == 0
    out = run_tool(history, now, "get_alert_evidence", run_id=other, alert_id="ALR-001")
    assert out["found"] is False


def test_evidence_of_an_alert_waits_until_it_is_complete(db):
    ids = run_ids_for("B")
    full = ScopedHistory(db, ids, playback_times(db, ids)[-1])
    alert = next(r for r in full.get_alerts() if r.item.alert.rule_id == "loitering")
    evidence = full.get_alert_evidence(alert.run_id, "ALR-001")
    latest = max(e.end_time for e in evidence.events)
    early = ScopedHistory(db, ids, latest - timedelta(seconds=1))
    assert early.get_alert_evidence(alert.run_id, "ALR-001") is None
    assert "ALR-001" not in {r.item.alert.alert_id for r in early.get_alerts()}


def test_later_frames_change_neither_entities_nor_empty_spans():
    store = saved(
        [f("V1", 0, "garage", "A blue car is parked here."), f("V2", 60, "garage", BLUE)]
    )[0]
    first = store.ingestion.frames("r1")[0].frame.timestamp
    history = ScopedHistory(store, ["r1"], first)
    (track,) = history.get_vehicle_history().tracks
    assert track.entity.observation_ids == [track.observations[0].observation_id]
    assert track.entity.last_seen == first
    assert history.get_vehicle_history(object_type=None, color="BLUE").tracks

    empty = saved([f("E1", 0, "garage", EMPTY), f("E2", 600, "garage", EMPTY)])[0]
    start = empty.ingestion.frames("r1")[0].frame.timestamp
    middle = start + timedelta(minutes=5)
    (status,) = ScopedHistory(empty, ["r1"], middle).get_location_status(Zone.GARAGE, middle)
    assert not status.confirmed_empty and status.state.frame_ids == []


def test_an_unfinished_gap_is_open_and_never_empty():
    store = saved([f("E1", 0, "garage", EMPTY), f("E2", 7200, "garage", EMPTY)])[0]
    start = store.ingestion.frames("r1")[0].frame.timestamp
    now = start + timedelta(hours=1)
    history = ScopedHistory(store, ["r1"], now)
    (gap,) = run_tool(history, now, "get_monitoring_gaps")["records"]
    assert (gap["still_open"], gap["end_time"], gap["before_frame_id"]) == (True, None, None)
    status = run_tool(history, now, "get_location_status", zone="garage", at=now.isoformat())
    assert status["records"][0]["state"]["kind"] == "monitoring_gap"
    assert status["records"][0]["confirmed_empty"] is False
    later = (now + timedelta(days=1)).isoformat()
    ahead = run_tool(history, now, "get_location_status", zone="garage", at=later)
    assert "after the reference time" in ahead["records"][0]["explanation"]


def test_operator_notes_are_not_passed_to_the_model(tmp_path):
    from aeris.app.alerts import change_alert_status

    s = settings(tmp_path)
    with database_session(s) as db:
        seed_scenarios(db, s, CFG)
        run = run_ids_for("B")[0]
        change_alert_status(
            db, run, "ALR-001", "acknowledge", "Call Priya on 98450", datetime.now().astimezone(), 1
        )
        history = ScopedHistory(db, [run], playback_times(db, [run])[-1])
        records = history.get_alerts()
        assert "Priya" not in " ".join(r.item.model_dump_json() for r in records)
        assert any(r.item.status.value == "acknowledged" for r in records)


# ------------------------------------------------------------------------------- questions
def test_mock_answers_with_evidence_and_writes_nothing(db):
    before = list(db.conn.iterdump())
    answer = ask(db, context(db), MockLLMClient(), "Show the evidence for ALR-002")
    assert answer.status == "answered" and not answer.grounding_issues
    assert [c.call.name for c in answer.tool_calls] == ["get_alerts", "get_alert_evidence"]
    assert {e.run_id for e in answer.evidence} <= set(ALL_RUNS)
    assert list(db.conn.iterdump()) == before


@pytest.mark.parametrize(("key", "found"), [("A", False), ("B", True), ("C", False)])
def test_each_scenario_answers_only_for_itself(db, key, found):
    answer = ask(db, context(db, key), MockLLMClient(), "What alerts were raised?")
    assert bool(answer.evidence) is found
    assert {e.run_id for e in answer.evidence} <= set(run_ids_for(key))


def test_record_ids_stay_run_scoped(db):
    answer = ask(db, context(db), MockLLMClient(), "Which frames mention the warehouse?")
    a003 = {e.run_id for e in answer.evidence if e.record_id.endswith("F003")}
    events = ask(db, context(db), MockLLMClient(), "What happened?")
    assert len(a003) > 1
    keys = {(e.kind, e.run_id, e.record_id) for e in events.evidence}
    assert len(keys) == len(events.evidence)


@pytest.mark.parametrize(
    ("question", "expected"),
    [
        ("Were there any possible or unconfirmed events?", "NOT confirmed"),
        ("Were there any monitoring gaps?", "Monitoring gaps are periods"),
        ("Tell me about vehicles", "not proof of identity"),
    ],
)
def test_caveats_reach_the_answer(db, question, expected):
    answer = ask(db, context(db), MockLLMClient(), question)
    assert any(expected in x for x in answer.limitations)


@pytest.mark.parametrize(
    ("frames", "expected"),
    [(presence_frames, "not established"), (ambiguous_frames, "manual review")],
)
def test_presence_and_ambiguity_caveats(frames, expected):
    store = saved(frames())[0]
    now = store.ingestion.frames("r1")[-1].frame.timestamp
    answer = ask(store, context_for("B", ["r1"], now, TZ), MockLLMClient(), "What alerts?")
    assert any(expected in x for x in answer.limitations)


def test_unknown_questions_and_no_results_are_stated(db):
    unclear = ask(db, context(db), MockLLMClient(), "??")
    assert "could not tell" in unclear.text and not unclear.evidence
    nothing = ask(db, context(db, "A"), MockLLMClient(), "Search for zebra giraffe")
    assert any("absence of a record" in x for x in nothing.limitations)


def test_truncation_grounding_and_round_limits(db):
    ctx = context(db)
    many = ScriptedLLM(ask_tools(call("search_frames", limit=1)), say("one frame"))
    answer = ask(db, ctx, many, "frames")
    assert answer.tool_calls[0].truncated and any("truncated" in x for x in answer.limitations)
    invented = ScriptedLLM(say("ALR-999 shows an intruder."))
    withheld = ask(db, ctx, invented, "anything?")
    assert withheld.grounding_issues and "withheld" in withheld.text
    bad = ScriptedLLM(ask_tools(call("delete_alert")), say("done"))
    assert ask(db, ctx, bad, "delete it").tool_calls[0].error_code == "unknown_tool"


def test_the_model_is_told_the_context_and_today_is_the_reference_day(db):
    llm = ScriptedLLM(say("ok"))
    ask(db, context(db, "B"), llm, "hello")
    system = llm.seen[0][0].content
    assert "limited to scenario B" in system
    assert "Today at the property is 2025-01-17" in system


@pytest.mark.parametrize("question", ["", "   ", "x" * 501])
def test_question_length_is_bounded(db, question):
    with pytest.raises(ValueError):
        ask(db, context(db), MockLLMClient(), question)


# ------------------------------------------------------------------------------- providers
def test_mock_needs_no_configuration_and_gemini_is_explained():
    options = provider_options(env={})
    assert options.available == ("mock",) and "GEMINI_API_KEY" in options.gemini_problem
    assert make_client("mock", env={}).name.startswith("mock")
    with pytest.raises(LLMConfigurationError):
        make_client("gemini", env={})  # no silent fallback
    with pytest.raises(LLMConfigurationError):
        make_client("other", env={})


def test_a_configured_key_offers_gemini_without_exposing_it():
    env = {"GEMINI_API_KEY": SECRET, "AERIS_GEMINI_MODEL": "gemini-3.5-flash-lite"}
    options = provider_options(env=env)
    assert options.available == ("mock", "gemini")
    assert options.gemini_model == "gemini-3.5-flash-lite"
    assert SECRET not in repr(options)


def _gemini(*script) -> GeminiLLMClient:
    return GeminiLLMClient(SECRET, sdk_client=FakeSdk(*script), sleep=lambda _: None)


def test_gemini_tool_loop_and_errors_are_safe(db, caplog):
    ctx = context(db, "B")
    llm = _gemini(
        interaction(fcall("g1", "get_alerts")), interaction(text("Two alerts are stored."))
    )
    answer = ask(db, ctx, llm, "alerts?")
    assert answer.status == "answered" and answer.evidence
    with caplog.at_level(logging.DEBUG):
        failed = ask(db, ctx, _gemini(FakeApiError(401, "bad key")), "alerts?")
    assert failed.status == "llm_error" and failed.llm_diagnostics == {}
    assert SECRET not in failed.model_dump_json() and SECRET not in caplog.text
    assert json.loads(failed.model_dump_json())["evidence"] == []
