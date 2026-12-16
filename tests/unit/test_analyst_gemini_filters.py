"""Phase 11I.2.1: a language model is held to the filters in the question, or the question is
refused before the model is called. Fake SDK only: no network, no key."""

import pytest
from dashboard.screens import answers

from aeris.app import database_session, playback_times, run_ids_for, seed_scenarios
from tests.unit.gemini_fakes import fcall, interaction, text
from tests.unit.test_analyst_filters import ask, gemini, run_of
from tests.unit.test_app_layer import CFG, settings


@pytest.fixture(scope="module")
def db(tmp_path_factory):
    s = settings(tmp_path_factory.mktemp("guard"))
    with database_session(s) as database:
        seed_scenarios(database, s, CFG)
        yield database


def scripted(*calls):
    """A model that asks for these tools, each with whatever arguments it likes, then answers."""
    requests = [fcall(f"g{i}", name, **args) for i, (name, args) in enumerate(calls)]
    return gemini(interaction(*requests), interaction(text("Done.")))


def ran(records, name):
    return [args for tool, args in records.ran if tool == name]


def seen(records):
    return {(i.run_id, i.alert_id) for i in records.incidents}


# what the model asks for must not matter: nothing, one of the two values, or something else
MODEL_ARGS = [{}, {"severity": "high"}, {"severity": "low", "zone": "garage"}, {"limit": 1}]


@pytest.mark.parametrize("model_args", MODEL_ARGS)
def test_two_severities_are_enforced_whatever_the_model_asks(db, model_args):
    llm, _ = scripted(("get_alerts", model_args))
    answer, records, _ = ask(db, "All", "Show high and medium severity alerts.", llm=llm)
    assert ran(records, "get_alerts") == [{"severity": "high"}, {"severity": "medium"}]
    assert records.enforced and {i.severity for i in records.incidents} == {"high", "medium"}
    assert answers.applied_filters(answer, records.ran) == "severity high or medium"
    mock = ask(db, "All", "Show high and medium severity alerts.")[1]
    assert seen(records) == seen(mock)


def test_one_severity_excludes_the_others_even_if_the_model_asks_for_all(db):
    llm, _ = scripted(("get_alerts", {}))
    _, records, _ = ask(db, "All", "Show high severity alerts.", llm=llm)
    assert {i.severity for i in records.incidents} == {"high"}


@pytest.mark.parametrize(
    ("question", "tool", "key", "values"),
    [
        ("Show cars and trucks.", "get_vehicle_history", "object_type", ["car", "truck"]),
        ("blue and white vehicles", "get_vehicle_history", "color", ["blue", "white"]),
        ("new and resolved alerts", "get_alerts", "status", ["new", "resolved"]),
        ("arrivals and exits", "get_events", "event_type", ["zone_entry", "zone_exit"]),
        ("loitering and presence alerts", "get_alerts", "rule_id",
         ["restricted_zone_presence", "loitering"]),
        ("Show activity in the warehouse and garage.", "get_events", "zone",
         ["warehouse", "garage"]),
    ],
)  # fmt: skip
def test_each_kind_of_multiple_value_is_enforced(db, question, tool, key, values):
    llm, _ = scripted((tool, {}))
    _, records, _ = ask(db, "All", question, llm=llm)
    assert records.enforced
    assert sorted(a[key] for a in ran(records, tool)) == sorted(values)


def test_zones_are_a_union_and_nothing_else_comes_back(db):
    llm, _ = scripted(("get_events", {"zone": "main_gate"}), ("search_observations", {}))
    answer, records, _ = ask(db, "All", "Show activity in the warehouse and garage.", llm=llm)
    zones = {r["zone"] for r in records.events + records.observations}
    assert zones == {"warehouse", "garage"}
    assert all(c.ok for c in answer.tool_calls)


def test_different_filters_are_all_applied_together(db):
    llm, _ = scripted(("get_alerts", {}))
    question = "high and medium alerts at the gate and warehouse on 17 January"
    _, records, _ = ask(db, "All", question, llm=llm)
    got = ran(records, "get_alerts")
    assert len(got) == 4 and {a["period"] for a in got} == {"2025-01-17"}
    assert {(a["severity"], a["zone"]) for a in got} == {
        (s, z) for s in ("high", "medium") for z in ("main_gate", "warehouse")
    }


def test_the_model_sees_only_matching_records(db):
    llm, sdk = scripted(("get_alerts", {}))
    ask(db, "All", "medium severity alerts", llm=llm)
    sent = str(sdk.requests[-1]["input"])
    assert "A person entered" not in sent and "restricted_zone_entry" not in sent


def test_a_tool_that_cannot_apply_the_filters_is_blocked(db):
    llm, sdk = scripted(("get_alerts", {}), ("get_events", {}), ("search_text", {"text": "a"}))
    answer, records, _ = ask(db, "All", "high severity alerts", llm=llm)
    assert [c.ok for c in answer.tool_calls] == [True, False, False]
    assert records.events == [] and "blocked_by_filters" in str(sdk.requests[-1]["input"])
    assert any("was blocked" in x for x in answer.limitations)
    assert not any("look-ups failed" in x for x in answer.limitations)


def test_evidence_is_given_only_for_a_matching_alert(db):
    every = [("A", "ALR-001"), ("B", "ALR-001"), ("B", "ALR-002")]
    mock = ask(db, "All", "medium severity alerts")[1]
    for letter, alert_id in every:
        llm, _ = scripted(("get_alert_evidence", {"run_id": run_of(letter), "alert_id": alert_id}))
        answer, records, _ = ask(db, "All", "medium severity alerts", llm=llm)
        if (run_of(letter), alert_id) in seen(mock):
            assert answer.tool_calls[0].ok and answer.evidence
        else:  # nothing was looked up with the filters, so the reply is not shown at all
            assert records.refused and answer.evidence == [] and records.incidents == []


def test_a_model_that_looks_nothing_up_is_not_shown(db):
    llm, _ = gemini(interaction(text("There are no medium alerts.")))
    answer, records, _ = ask(db, "All", "medium severity alerts", llm=llm)
    assert records.refused and "no medium" not in answer.text
    assert answers.applied_filters(answer, records.ran) is None


def test_a_look_up_the_model_skipped_is_named(db):
    llm, _ = scripted(("get_alerts", {}))
    answer, _, _ = ask(db, "All", "what happened at the gate?", llm=llm)
    assert any("did not run" in x and "get_events" in x for x in answer.limitations)


@pytest.mark.parametrize(
    "question",
    [
        "blue cars and trucks",
        "show high vehicles",
        "alerts for a person",
        "show the latest alert",
        "vehicles with plate KA01",
        "alerts but not at the gate",
        "alerts in the last 2 hours",
        "high alerts and vehicles at the gate",
        "can you tell me anything odd about red things",
        "scenario B alerts and scenario A vehicles",
    ],
)
def test_a_filter_that_cannot_be_guaranteed_never_reaches_the_model(db, question):
    llm, sdk = gemini()  # an empty script: any call to the model fails the test
    answer, records, _ = ask(db, "All", question, llm=llm)
    assert records.refused and sdk.requests == []
    assert answer.tool_calls == [] and answer.evidence == [] and records.ran == ()
    assert records.incidents == [] and records.observations == [] and records.events == []
    assert "could not tell" in answer.text


def test_a_question_without_filters_leaves_the_choice_to_the_model_and_says_so(db):
    llm, _ = scripted(("get_alerts", {"severity": "medium"}))
    answer, records, _ = ask(db, "All", "What alerts were raised?", llm=llm)
    assert not records.enforced
    assert answers.applied_filters(answer, records.ran) == "severity medium"


def test_scenario_and_scope_still_hold_with_filters(db):
    llm, _ = scripted(("get_alerts", {"run_id": run_of("A")}))
    _, records, _ = ask(db, "All", "high and medium alerts in scenario B", llm=llm)
    assert {i.run_id for i in records.incidents} == {run_of("B")}
    llm, sdk = gemini()
    _, records, _ = ask(db, "A", "high alerts in scenario B", llm=llm)
    assert records.refused and sdk.requests == []


def test_playback_time_still_limits_filtered_results(db):
    times = playback_times(db, run_ids_for("B"))
    for at, expected in ((times[0], 0), (times[-1], 2)):
        llm, _ = scripted(("get_alerts", {"end": "2030-01-01"}), ("get_events", {}))
        answer, records, _ = ask(db, "B", "high and medium alerts", at=at, llm=llm)
        assert len(records.incidents) == expected
        assert all(s.at <= at for s in records.samples)
