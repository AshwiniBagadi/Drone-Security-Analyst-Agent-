"""Phase 11I.1: negations are refused, no subject is dropped, repeated ids stay with their run."""

import pytest
from dashboard.screens import answers

from aeris.app import database_session, playback_times, run_ids_for, seed_scenarios
from aeris.app.analyst import ask_with_records, context_for, make_client
from aeris.llm import intents
from tests.unit.test_app_layer import CFG, settings

TZ = "Asia/Kolkata"
TODAY = "2025-01-17"


@pytest.fixture(scope="module")
def db(tmp_path_factory):
    s = settings(tmp_path_factory.mktemp("safety"))
    with database_session(s) as database:
        seed_scenarios(database, s, CFG)
        yield database


def ask(db, key, question, at=None):
    ids = run_ids_for(key)
    context = context_for(key, ids, at or playback_times(db, ids)[-1], TZ)
    answer, records = ask_with_records(db, context, make_client("mock"), question)
    return answer, records, answers.short_answer(answer, records, TZ)


def drawn(records) -> str:
    return "".join(answers._findings(records, TZ))


def calls(answer):
    return [c.call.name for c in answer.tool_calls]


# ------------------------------------------------------------------------------- negation
@pytest.mark.parametrize(
    "question",
    [
        "Show alerts not in the warehouse.",
        "Which zones have no monitoring gaps?",
        "Were there no suspicious activities?",
        "Show vehicles that were not detected at the main gate.",
        "summarise everything except the garage",
        "Summarise without alerts",
        "What happened outside the warehouse?",
        "Which alerts weren't acknowledged?",
        "alerts that havent been resolved",
        "Show events excluding the parking lot",
        "evidence for events other than EV-001",
        "explain alerts apart from ALR-001",
        "Is the garage not empty?",
        "Who was never seen at the gate?",
        "unconfirmed activity anywhere but the gate",
        "show frames without a van",
        "search for anything but a van",
        "non-restricted alerts",
        "zones with zero alerts",
        "which areas are free of intruders",
        "periods that were not monitored",
    ],
)
def test_a_negated_question_is_refused_and_nothing_is_searched(db, question):
    assert intents.classify(question, TODAY).reason == "negation"
    answer, records, shown = ask(db, "All", question)
    assert answer.tool_calls == [] and answer.evidence == [] and records.nothing
    assert "will not answer the opposite" in shown and "No matching records" not in shown


@pytest.mark.parametrize(
    ("positive", "negative"),
    [
        ("Show alerts in the warehouse", "Show alerts not in the warehouse"),
        ("Show monitoring gaps", "Show no monitoring gaps"),
        ("Were there suspicious activities?", "Were there no suspicious activities?"),
        ("Which vehicles were detected?", "Which vehicles were never detected?"),
        ("unacknowledged alerts", "alerts not acknowledged"),
    ],
)
def test_the_positive_wording_is_answered_and_the_negative_one_is_not(db, positive, negative):
    assert ask(db, "All", positive)[0].tool_calls
    assert not ask(db, "All", negative)[0].tool_calls


# -------------------------------------------------------------------------- several subjects
@pytest.mark.parametrize(
    ("question", "kinds"),
    [
        ("Summarise vehicles and security alerts.", [intents.VEHICLES, intents.ALERTS]),
        ("Show monitoring gaps and suspicious activity.", [intents.GAPS, intents.SUSPICIOUS]),
        ("alerts, vehicles and gaps", [intents.ALERTS, intents.VEHICLES, intents.GAPS]),
        ("What alerts were raised? Which vehicles were detected?",
         [intents.ALERTS, intents.VEHICLES]),
        ("summarise everything and show monitoring gaps", [intents.SUMMARY, intents.GAPS]),
        ("who was seen as well as unconfirmed events",
         [intents.OBSERVATIONS, intents.CANDIDATES]),
        ("show events plus alerts", [intents.EVENTS, intents.ALERTS]),
    ],
)  # fmt: skip
def test_every_subject_is_looked_up_once_and_stated(db, question, kinds):
    intent = intents.classify(question, TODAY)
    assert intent.kind == intents.MULTI and [p.kind for p in intent.parts] == kinds
    answer, records, shown = ask(db, "All", question)
    made = [(c.call.name, str(c.call.arguments)) for c in answer.tool_calls]
    assert all(c.ok for c in answer.tool_calls) and len(made) == len(set(made))
    wanted = {tool for kind in kinds for tool in answers.PART_TOOLS[kind]}
    assert wanted <= set(calls(answer))
    assert shown.count("(all zones)") == len(kinds)
    for group in (records.events, records.candidates, records.gaps, records.observations):
        ids = [(x["run_id"], str(sorted(x.items(), key=str))) for x in group]
        assert len(ids) == len(set(ids))


def test_combined_answers_have_a_section_per_subject(db):
    _, records, shown = ask(db, "All", "Summarise vehicles and security alerts")
    assert "Vehicles (all zones): 3 vehicle records." in shown and "Alerts (all zones): 2" in shown
    html = drawn(records)
    assert "Security alerts" in html and "Vehicles" in html
    assert "Key findings by scenario" not in html  # nothing was looked up for those columns


def test_two_places_are_both_searched_and_no_other(db):
    answer, records, _ = ask(db, "All", "What happened at the main gate and warehouse?")
    assert {c.call.arguments["zone"] for c in answer.tool_calls} == {"main_gate", "warehouse"}
    assert {e["zone"] for e in records.events} == {"main_gate", "warehouse"}
    assert {o["zone"] for o in records.observations} == {"main_gate", "warehouse"}
    assert len(records.incidents) == 2
    _, records, _ = ask(db, "All", "who entered or left the warehouse?")
    assert {e["zone"] for e in records.events} == {"warehouse"}


def test_a_place_is_applied_only_to_the_subject_it_was_said_with(db):
    _, records, shown = ask(db, "All", "Show alerts at the gate and monitoring gaps")
    assert "Alerts (Main Gate): 1 alert." in shown and "Monitoring gaps (all zones)" in shown
    assert [i.zone for i in records.incidents] == ["main_gate"]


def test_two_values_for_one_filter_are_each_looked_up(db):
    for question in ("high and medium alerts", "show high alerts and medium alerts"):
        answer, records, _ = ask(db, "All", question)
        assert [c.call.arguments["severity"] for c in answer.tool_calls] == ["high", "medium"]
        assert {i.severity for i in records.incidents} == {"high", "medium"}


@pytest.mark.parametrize(
    ("question", "reason", "named"),
    [
        ("alerts and the weather", "part", "'the weather'"),
        ("what is the drone battery and were there gaps", "part", "'what is the drone battery'"),
        ("Is the warehouse empty and were there alerts?", "combination",
         "whether a zone is empty and alerts"),
        ("explain ALR-001 and show monitoring gaps", "combination", "an alert explanation"),
        ("show frames of the gate and vehicles", "combination", "video samples"),
        ("suspicious vehicles", "combination", "vehicles with suspicious activity"),
        ("vehicle alerts", "combination", "alerts with vehicles"),
        ("explain ALR-001 and ALR-002", "ids", "one alert or event at a time"),
        ("alerts yesterday and gaps today", "time", "which time you mean"),
    ],
)  # fmt: skip
def test_what_cannot_be_combined_is_named_and_nothing_is_half_answered(db, question, reason, named):
    assert intents.classify(question, TODAY).reason == reason
    answer, _, shown = ask(db, "All", question)
    assert answer.tool_calls == [] and named in shown


def test_a_failed_part_is_named_and_the_rest_is_shown(db, monkeypatch):
    def fail(self, *a, **k):
        raise RuntimeError("boom")

    monkeypatch.setattr("aeris.app.scoped_history.ScopedHistory.get_alerts", fail)
    _, _, shown = ask(db, "All", "alerts and vehicles")
    assert "Alerts (all zones): could not be retrieved" in shown
    assert "Vehicles (all zones): 3 vehicle records" in shown


def test_long_combinations_stay_within_the_agent_limit(db):
    question = "summary, vehicles, sightings and events at the gate, garage and warehouse"
    intent = intents.classify(question, TODAY)
    if intent.kind != intents.UNSUPPORTED:
        answer, _, _ = ask(db, "All", question)
        assert answer.status == "answered" and len(answer.tool_calls) == len(intents.plan(intent))


# ------------------------------------------------------------------------- repeated record ids
def test_a_repeated_event_id_is_shown_per_scenario_and_says_so(db):
    _, records, shown = ask(db, "All", "Show evidence for EV-003")
    assert sorted(e["run_id"] for e in records.events) == sorted(run_ids_for("All"))
    assert "used separately in Scenario A, Scenario B, Scenario C" in shown
    for event in records.events:
        stored = {
            x.event_id: x for x in db.reasoning.events(event["run_id"])
        }["EV-003"]  # fmt: skip
        assert event["observation_ids"] == stored.observation_ids
    allowed = {(e["run_id"], o) for e in records.events for o in e["observation_ids"]}
    for s in records.samples:
        assert any((s.run_id, o.observation_id) in allowed for o in s.observations)


@pytest.mark.parametrize("letter", ["A", "B", "C"])
def test_naming_a_scenario_searches_only_that_one(db, letter):
    answer, records, shown = ask(db, "All", f"Show evidence for EV-003 in scenario {letter}")
    (run,) = run_ids_for(letter)
    assert [e["run_id"] for e in records.events] == [run]
    assert {e.run_id for e in answer.evidence if e.run_id} == {run}
    assert {s.run_id for s in records.samples} == {run}
    assert "used separately" not in shown
    assert any(f"only scenario {letter}" in x for x in answer.limitations)


def test_the_evidence_table_names_the_scenario_of_each_sample(db, monkeypatch):
    shown: list[str] = []
    monkeypatch.setattr(answers.st, "html", shown.append)
    _, records, _ = ask(db, "All", "Show evidence for EV-003")
    answers._evidence(records, TZ, expanded=True)
    assert "Scenario</th>" in shown[-1]
    assert all(f"Scenario {x}" in shown[-1] for x in "ABC")


def test_named_scenarios_narrow_but_never_widen_the_scope(db):
    answer, _, _ = ask(db, "All", "What happened in scenarios A and C?")
    assert {e.run_id for e in answer.evidence if e.run_id} == {
        *run_ids_for("A"),
        *run_ids_for("C"),
    }
    answer, records, shown = ask(db, "A", "What alerts were raised in scenario B?")
    assert answer.tool_calls == [] and records.nothing and "outside the selected scope" in shown


@pytest.mark.parametrize("key", ["A", "B", "C", "All"])
def test_combined_questions_keep_scope_and_playback_time(db, key):
    ids = run_ids_for(key)
    times = playback_times(db, ids)
    middle = times[len(times) // 2]
    for at in (middle, times[-1]):
        answer, records, _ = ask(db, key, "summary of alerts and vehicles and gaps", at=at)
        assert {e.run_id for e in answer.evidence if e.run_id} <= set(ids)
        assert all(s.at <= at and s.run_id in ids for s in records.samples)
        assert all(i.at <= at for i in records.incidents)


def test_none_of_these_questions_writes_anything(db):
    before = list(db.conn.iterdump())
    for question in ("alerts, vehicles and gaps", "no alerts", "EV-003 in scenario B"):
        ask(db, "All", question)
    assert list(db.conn.iterdump()) == before
