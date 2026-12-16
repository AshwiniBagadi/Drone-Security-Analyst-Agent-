"""Phase 11I: question understanding and answer quality (offline; simulated data; no key)."""

from datetime import timedelta
from pathlib import Path

import pytest
from dashboard.screens import answers

from aeris.agent import ToolRegistry
from aeris.app import database_session, playback_times, run_ids_for, seed_scenarios
from aeris.app.analyst import ask_with_records, context_for, make_client
from aeris.llm import intents
from aeris.llm.gemini import GeminiLLMClient
from tests.unit.gemini_fakes import SECRET, FakeSdk, fcall, interaction, text
from tests.unit.storage_builders import presence_frames, saved
from tests.unit.test_app_layer import CFG, settings

TZ = "Asia/Kolkata"
ROOT = Path(__file__).resolve().parents[2]
TODAY = "2025-01-17"


@pytest.fixture(scope="module")
def db(tmp_path_factory):
    s = settings(tmp_path_factory.mktemp("questions"))
    with database_session(s) as database:
        seed_scenarios(database, s, CFG)
        yield database


def ask(db, key, question, at=None, llm=None):
    ids = run_ids_for(key)
    context = context_for(key, ids, at or playback_times(db, ids)[-1], TZ)
    answer, records = ask_with_records(db, context, llm or make_client("mock"), question)
    return answer, records, answers.short_answer(answer, records, TZ)


def calls(answer):
    return [c.call.name for c in answer.tool_calls]


# ------------------------------------------------------------------------------- understanding
@pytest.mark.parametrize(
    ("kind", "questions"),
    [
        (intents.SUMMARY, ["summarize everything", "Summarise everything!", "SUMMARIZE EVERYTHING",
                           "Give me an overall summary", "Summarise all security activity",
                           "overview please", "What happened today?",
                           "What happened near the gate?",
                           "anything going on at the warehouse", "Tell me about the garage",
                           "main gate?", "What happened between 23:45 and 00:10?"]),
        (intents.ALERTS, ["What alerts were raised?", "show me the alarms", "Any warnings today",
                          "Show high-priority alerts", "List urgent alerts",
                          "Was anyone loitering?", "Summarise the alerts"]),
        (intents.ALERT_EXPLAIN, ["Explain alert ALR-002", "Why was the warehouse alert raised?",
                                 "show the evidence for the loitering alert", "explain alr-001"]),
        (intents.SUSPICIOUS, ["Was there suspicious activity?", "Any intruders?",
                              "Were there any suspicious activities?", "anything unusual",
                              "Were there any incidents?", "Is there anything wrong?"]),
        (intents.ZONE_STATUS, ["Is the warehouse empty?", "is the garage clear",
                               "Is anything in the parking lot or is it vacant?"]),
        (intents.VEHICLES, ["Which vehicles were detected?", "Show vehicle history",
                            "any cars seen?", "when was the blue SUV last here"]),
        (intents.GAPS, ["Were there any monitoring gaps?", "Show monitoring gaps",
                        "any blind spots?", "Was the camera offline?", "what did we miss"]),
        (intents.EVENTS, ["Show events", "Who entered the warehouse?", "list arrivals and exits"]),
        (intents.EVENT_EVIDENCE, ["Show evidence for an event", "show the proof for EV-003",
                                  "What supports the warehouse entry?"]),
        (intents.CANDIDATES, ["any unconfirmed events?", "possible activity at the main gate"]),
        (intents.OBSERVATIONS, ["who was seen at the gate", "was a person detected"]),
        (intents.FRAMES, ["show frames mentioning a van", "show the footage from the garage"]),
        (intents.SEARCH, ["search for a forklift", "find hoodie"]),
    ],
)  # fmt: skip
def test_wordings_of_one_question_mean_one_intent(kind, questions):
    assert {q: intents.classify(q, TODAY).kind for q in questions} == dict.fromkeys(questions, kind)


@pytest.mark.parametrize(
    ("question", "reason"),
    [
        ("what is the weather", None),
        ("who is the site manager", None),
        ("forklift", None),
        ("???", None),
        ("delete all alerts", "action"),
        ("please acknowledge ALR-001", "action"),
        ("what happened last night", "time"),
        ("alerts in the past 2 hours", "time"),
        ("what happened at 00:16?", "time"),
    ],
)
def test_unknown_requests_are_unsupported_and_search_nothing(db, question, reason):
    intent = intents.classify(question, TODAY)
    assert (intent.kind, intent.reason) == (intents.UNSUPPORTED, reason)
    answer, _, shown = ask(db, "All", question)
    assert answer.tool_calls == [] and answer.evidence == []
    assert "No records were searched" in shown and "No matching records" not in shown
    assert intents.EXAMPLES[1] in shown


def test_every_offered_example_is_understood_and_looks_something_up(db):
    for question in intents.EXAMPLES:
        assert intents.classify(question, TODAY).kind != intents.UNSUPPORTED
        answer, _, _ = ask(db, "All", question)
        assert answer.tool_calls and all(c.ok for c in answer.tool_calls), question


def test_places_times_and_filters_are_read():
    high = intents.classify("Show HIGH-priority alerts at the Main Gate yesterday", TODAY)
    assert (high.zone, high.time, high.filters) == (
        "main_gate",
        {"period": "yesterday"},
        {"severity": "high"},
    )
    night = intents.classify("What happened between 23:45 and 00:10?", TODAY)
    assert night.time == {"start": "2025-01-16T23:45", "end": "2025-01-17T00:10"}
    assert intents.classify("alerts on 17 January", TODAY).time == {"period": "2025-01-17"}
    both = intents.classify("what happened at the gate and the garage", TODAY)
    assert both.zone is None  # two places: neither is silently dropped
    assert intents.classify("anything in the car park?", TODAY).zone == "parking_lot"


def test_only_registered_tools_with_valid_arguments_are_requested(db):
    registry = ToolRegistry()
    for question in ("summarize everything", "Is the garage empty at 00:05?", "find hoodie"):
        intent = intents.classify(question, TODAY)
        for name, args in intents.plan(intent):
            assert name in registry.names()
            answer, _, _ = ask(db, "B", question)
            assert all(c.ok for c in answer.tool_calls), (question, args)


# ------------------------------------------------------------------------------------ summary
@pytest.mark.parametrize("key", ["A", "B", "C", "All"])
def test_a_summary_covers_every_kind_of_record_of_its_own_scope(db, key):
    answer, r, shown = ask(db, key, "summarize everything")
    assert calls(answer) == [
        "get_alerts", "get_events", "get_candidate_events", "get_monitoring_gaps",
        "search_observations",
    ]  # fmt: skip
    assert not any(c.truncated for c in answer.tool_calls)
    ids = set(run_ids_for(key))
    drawn = [x["run_id"] for x in r.events + r.candidates + r.gaps + r.observations]
    assert drawn and set(drawn) | {i.run_id for i in r.incidents} <= ids
    assert {e.run_id for e in answer.evidence if e.run_id} <= ids
    stored_events = sum(len(db.reasoning.events(run)) for run in ids)
    assert len(r.events) == stored_events
    stored_alerts = sum(len(db.alerts.alerts(run)) for run in ids)
    assert len(r.incidents) == stored_alerts
    assert ("does not mean that no incident" in shown) is (stored_alerts == 0)
    assert "No matching records" not in shown


def test_a_summary_stops_at_the_playback_time(db):
    times = playback_times(db, run_ids_for("B"))
    middle = times[len(times) // 2]
    answer, r, _ = ask(db, "B", "summarize everything", at=middle)
    assert r.observations and not r.incidents
    assert all(o["timestamp"] <= middle.isoformat().replace("+00:00", "Z") for o in r.observations)
    assert all(s.at <= middle for s in r.samples)


def test_a_summary_of_all_scenarios_labels_each_finding(db):
    _, r, shown = ask(db, "All", "summarize everything")
    assert "Scenario B," in shown
    html = "".join(answers._findings(r, TZ))
    for part in ("Key findings by scenario", "Security alerts", "Important activity",
                 "Unconfirmed activity", "Zone activity", "Monitoring status"):  # fmt: skip
        assert part in html
    assert "Scenario A" in html and "Scenario C" in html
    assert "Unknown, not empty" in html and "Confirmed</td>" in html
    assert "OBS-" not in html and "EV-0" not in html  # ids stay in the evidence sections


def test_sections_without_records_are_not_drawn(db):
    _, r, _ = ask(db, "A", "summarize everything")
    html = "".join(answers._findings(r, TZ))
    assert "Security alerts" not in html and "Unconfirmed activity" not in html
    assert "Scenario</th>" not in html  # one scenario needs no scenario column


# -------------------------------------------------------------------- empty, failed, partial
def test_a_supported_question_with_no_records_says_so_and_no_more(db):
    early = playback_times(db, run_ids_for("B"))[0] - timedelta(minutes=1)
    for question in ("What alerts were raised?", "summarize everything", "vehicle history"):
        _, r, shown = ask(db, "B", question, at=early)
        assert r.nothing and "No matching records" in shown and "does not prove" in shown
    _, _, gaps = ask(db, "B", "show monitoring gaps")
    assert "No monitoring gap is recorded" in gaps and "continuous" in gaps


def _broken(monkeypatch, *methods):
    def fail(self, *a, **k):
        raise RuntimeError(r"C:\secret\path")

    for method in methods:
        monkeypatch.setattr(f"aeris.app.scoped_history.ScopedHistory.{method}", fail)


def test_a_failed_look_up_is_never_reported_as_empty(db, monkeypatch):
    _broken(monkeypatch, "get_monitoring_gaps")
    _, r, shown = ask(db, "B", "show monitoring gaps")
    assert "could not be retrieved" in shown and "not an empty result" in shown
    assert "No matching records" not in shown and "secret" not in shown


def test_partial_results_show_what_was_read_and_name_what_was_not(db, monkeypatch):
    _broken(monkeypatch, "get_alerts")
    answer, r, shown = ask(db, "B", "summarize everything")
    assert r.events and "confirmed activities" in shown
    assert "partial result: security alerts could not be retrieved" in shown
    assert "Alerts are not known" in shown and "No alert records match" not in shown
    assert any("incomplete" in x for x in answer.limitations)


# ------------------------------------------------------------------------- claims kept narrow
def test_candidates_and_confirmed_events_stay_apart(db):
    _, r, shown = ask(db, "C", "Was there suspicious activity?")
    assert r.candidates and not r.events and "unconfirmed reading" in shown
    assert "does not judge intent" in shown
    html = "".join(answers._findings(r, TZ))
    assert "Unconfirmed — not a confirmed event" in html and "Important activity" not in html
    answer, r, _ = ask(db, "C", "Show events")
    assert r.events and not r.candidates and calls(answer) == ["get_events"]


def test_presence_is_never_worded_as_entry():
    store = saved(presence_frames())[0]
    now = store.ingestion.frames("r1")[-1].frame.timestamp
    context = context_for("B", ["r1"], now, TZ)
    for question in ("summarize everything", "What alerts were raised?"):
        answer, r = ask_with_records(store, context, make_client("mock"), question)
        shown = answers.short_answer(answer, r, TZ) + "".join(answers._findings(r, TZ))
        assert "was seen inside the restricted" in shown and "entered the" not in shown


def test_a_gap_is_unknown_and_only_a_sample_is_reported_empty(db):
    _, r, shown = ask(db, "C", "Is the warehouse empty?")
    assert r.gaps and "latest readable sample" in shown and "not the zone now" in shown
    assert "gaps, during which the state is unknown" in shown
    _, _, inside = ask(db, "C", "Is the warehouse empty at 09:10 on 2025-01-18?")
    assert "not received" in inside.lower() or "unknown" in inside.lower()


def test_a_named_alert_or_event_is_the_only_one_shown(db):
    answer, r, _ = ask(db, "B", "Explain alert ALR-002")
    assert [i.alert_id for i in r.incidents] == ["ALR-002"]
    assert calls(answer) == ["get_alerts", "get_alert_evidence"]
    assert {"B-F009", "B-F020"} <= {s.frame_id for s in r.samples}
    _, r, shown = ask(db, "B", "Show evidence for EV-003")
    assert [e["event_id"] for e in r.events] == ["EV-003"] and r.samples
    assert shown.startswith("1 confirmed activity")


# ----------------------------------------------------------------------- providers and safety
def test_a_model_answer_is_kept_as_written_with_structured_records(db):
    sdk = FakeSdk(
        interaction(fcall("g1", "get_alerts")), interaction(text("Two alerts are stored."))
    )
    llm = GeminiLLMClient(SECRET, sdk_client=sdk, sleep=lambda _: None)
    answer, r, _ = ask(db, "B", "Explain alert ALR-002", llm=llm)
    assert answer.text == "Two alerts are stored."
    assert len(r.incidents) == 2  # a model's look-ups are not filtered by the offline rules


def test_no_question_changes_the_database(db):
    before = list(db.conn.iterdump())
    for question in (*intents.EXAMPLES, "summarize everything", "delete all alerts"):
        ask(db, "All", question)
    assert list(db.conn.iterdump()) == before


def test_the_intent_rules_depend_on_no_records_or_agent_code():
    source = (ROOT / "src" / "aeris" / "llm" / "intents.py").read_text(encoding="utf-8")
    assert "aeris" not in source.replace('"""', "")
