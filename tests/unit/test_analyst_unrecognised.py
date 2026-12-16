"""Phase 11I.2.2: a condition AERIS cannot read is refused before a language model is called.
Fake SDK only: no network, no key."""

import pytest
from dashboard.screens import answers

from aeris.app import database_session, playback_times, run_ids_for, seed_scenarios
from aeris.llm import intents
from tests.unit.gemini_fakes import fcall, interaction, text
from tests.unit.test_analyst_filters import ask, gemini, run_of
from tests.unit.test_app_layer import CFG, settings

TODAY = "2025-01-18"


@pytest.fixture(scope="module")
def db(tmp_path_factory):
    s = settings(tmp_path_factory.mktemp("words"))
    with database_session(s) as database:
        seed_scenarios(database, s, CFG)
        yield database


def model():
    return gemini(
        interaction(fcall("g1", "get_alerts"), fcall("g2", "get_events")),
        interaction(text("Done.")),
    )


@pytest.mark.parametrize(
    ("question", "named"),
    [
        ("Show the riskiest alerts", "riskiest"),
        ("Show the latest alerts", "latest"),
        ("Show vehicles with a dent", "dent"),
        ("Show the most suspicious vehicles", "most"),
        ("Show the riskiest high-severity alerts", "riskiest"),
        ("Show damaged vehicles", "damaged"),
        ("Which alerts are the worst?", "worst"),
        ("Show parked cars", "parked"),
        ("Sort the alerts by importance", "sort"),
        ("Show 3 alerts", "3"),
        ("Show recent events", "recent"),
        ("Alerts overnight", "overnight"),
        ("Alerts after 09:00", "09"),
        ("Show restricted zone alerts", "restricted"),
        ("Which is the most dangerous?", "dangerous"),
        ("Unidentified people at the gate", "unidentified"),
    ],
)
def test_an_unsupported_condition_never_reaches_the_model(db, question, named):
    llm, sdk = gemini()  # an empty script: any call to the model fails the test
    answer, records, _ = ask(db, "All", question, llm=llm)
    assert sdk.requests == [] and records.refused
    assert answer.tool_calls == [] and answer.evidence == [] and records.ran == ()
    assert "could not tell" in answer.text and named in answer.text
    assert "Supported filters are" in answer.text and answers.applied_filters(answer, ()) is None


def test_high_severity_is_enforced(db):
    answer, records, _ = ask(db, "All", "Show high-severity alerts", llm=model()[0])
    assert records.enforced and {i.severity for i in records.incidents} == {"high"}


def test_both_severities_are_enforced(db):
    answer, records, _ = ask(db, "All", "Show high and medium alerts", llm=model()[0])
    assert records.enforced and {i.severity for i in records.incidents} == {"high", "medium"}
    assert answers.applied_filters(answer, records.ran) == "severity high or medium"


@pytest.mark.parametrize(
    "question",
    [
        "What alerts were raised?",
        "Summarise all security activity",
        "Were there any suspicious activities?",
        "Show monitoring gaps",
        "Which vehicles were detected?",
        "explain ALR-001 in scenario B",
        "Can you tell me if anything unusual happened?",
        "How many alerts are there?",
        "What did the drone see?",
        "How secure was the property?",
    ],
)
def test_an_ordinary_question_reaches_the_model(db, question):
    llm, sdk = model()
    _, records, _ = ask(db, "All", question, llm=llm)
    assert sdk.requests and not records.refused


@pytest.mark.parametrize(
    "question",
    [
        "Summarise today's security activity",
        "What happened yesterday?",
        "What happened this morning near the gate?",
        "alerts on 17 January 2025",
        "events between 23:45 and 00:10",
        "was the garage empty at 09:10?",
        "Why was the warehouse alert raised?",
        "Were there blue cars or red trucks last week?",
        "Search for a forklift",
    ],
)
def test_recognised_places_times_and_words_are_not_mistaken_for_conditions(question):
    intent = intents.classify(question, TODAY)
    assert intent.kind != intents.UNSUPPORTED
    assert intents.unrecognised_words(question, intent) == []


@pytest.mark.parametrize("question", [*intents.EXAMPLES, "Show high and medium severity alerts."])
def test_the_suggested_questions_are_all_accepted(question):
    assert intents.unrecognised_words(question, intents.classify(question, TODAY)) == []


def test_scenario_and_playback_time_still_apply(db):
    times = playback_times(db, run_ids_for("B"))
    for at, expected in ((times[0], 0), (times[-1], 1)):
        _, records, _ = ask(db, "All", "high alerts in scenario B", at=at, llm=model()[0])
        assert len(records.incidents) == expected
        assert {i.run_id for i in records.incidents} <= {run_of("B")}


def test_the_mock_is_not_affected(db):
    answer, records, _ = ask(db, "All", "Show the riskiest alerts")
    assert not records.refused and [c.call.name for c in answer.tool_calls] == ["get_alerts"]
