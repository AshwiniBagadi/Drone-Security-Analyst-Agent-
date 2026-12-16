"""Phase 11I.2: filters are applied or refused, never dropped; a named scenario limits both
providers. The Gemini paths use the fake SDK: no network, no key."""

import pytest
from dashboard.screens import answers

from aeris.app import database_session, playback_times, run_ids_for, seed_scenarios
from aeris.app.analyst import ask_with_records, context_for, make_client
from aeris.llm import intents
from aeris.llm.gemini import GeminiLLMClient
from tests.unit.gemini_fakes import SECRET, FakeApiError, FakeSdk, fcall, interaction, text
from tests.unit.test_app_layer import CFG, settings

TZ = "Asia/Kolkata"
TODAY = "2025-01-17"


@pytest.fixture(scope="module")
def db(tmp_path_factory):
    s = settings(tmp_path_factory.mktemp("filters"))
    with database_session(s) as database:
        seed_scenarios(database, s, CFG)
        yield database


def gemini(*script):
    sdk = FakeSdk(*script)
    return GeminiLLMClient(SECRET, sdk_client=sdk, sleep=lambda _: None), sdk


def ask(db, key, question, at=None, llm=None):
    ids = run_ids_for(key)
    context = context_for(key, ids, at or playback_times(db, ids)[-1], TZ)
    answer, records = ask_with_records(db, context, llm or make_client("mock"), question)
    return answer, records, answers.short_answer(answer, records, TZ)


def arguments(answer):
    return [c.call.arguments for c in answer.tool_calls]


def looked_up(question):
    return [a for _, a in intents.plan(intents.classify(question, TODAY))]


# -------------------------------------------------------------------- several values, one filter
@pytest.mark.parametrize(
    ("question", "expected"),
    [
        ("Show high and medium severity alerts.", [{"severity": "high"}, {"severity": "medium"}]),
        ("high-priority or medium-priority alerts", [{"severity": "high"}, {"severity": "medium"}]),
        ("new and resolved alerts", [{"status": "new"}, {"status": "resolved"}]),
        ("Show cars and trucks.", [{"object_type": "car"}, {"object_type": "truck"}]),
        ("blue and white vehicles", [{"color": "blue"}, {"color": "white"}]),
        ("blue cars and red trucks",
         [{"color": "blue", "object_type": "car"}, {"color": "red", "object_type": "truck"}]),
        ("cars and trucks at the gate",
         [{"object_type": "car", "zone": "main_gate"},
          {"object_type": "truck", "zone": "main_gate"}]),
        ("unresolved alerts", [{"status": "new"}, {"status": "acknowledged"}]),
        ("open and new alerts", [{"status": "new"}, {"status": "acknowledged"}]),
        ("minor alerts", [{"severity": "low"}]),
        ("purple vehicles", [{"color": "purple"}]),
        ("arrivals and exits", [{"event_type": "zone_entry"}, {"event_type": "zone_exit"}]),
        ("who entered or left the warehouse?",
         [{"event_type": "zone_entry", "zone": "warehouse"},
          {"event_type": "zone_exit", "zone": "warehouse"}]),
    ],
)  # fmt: skip
def test_each_value_is_looked_up_and_nothing_else(question, expected):
    assert looked_up(question) == expected


def test_two_dimensions_give_every_combination_and_keep_time(db):
    question = "high and medium alerts at the gate and warehouse on 17 January"
    got = looked_up(question)
    assert {(a["severity"], a["zone"], a["period"]) for a in got} == {
        (s, z, "2025-01-17") for s in ("high", "medium") for z in ("main_gate", "warehouse")
    }
    assert len(got) == 4
    answer, records, shown = ask(db, "All", question)
    assert all(c.ok for c in answer.tool_calls) and shown.startswith("2 security alerts")
    assert {i.severity for i in records.incidents} == {"high", "medium"}


def test_two_places_in_a_summary_search_only_those_places(db):
    answer, records, _ = ask(db, "All", "Show activity in the parking lot and warehouse.")
    assert {a["zone"] for a in arguments(answer)} == {"parking_lot", "warehouse"}
    assert {o["zone"] for o in records.observations} == {"parking_lot", "warehouse"}


def test_a_union_returns_exactly_the_two_single_results(db):
    def types(question):
        _, records, _ = ask(db, "All", question)
        return {
            (v["run_id"], o["observation_id"]) for v in records.vehicles for o in v["observations"]
        }

    both = types("Show cars and trucks")
    assert both == types("Show cars") | types("Show trucks") and both != types("Show vehicles")


def test_one_vehicle_seen_in_two_places_keeps_both_sets_of_sightings(db):
    _, records, _ = ask(db, "A", "vehicles at the gate and parking lot")
    zones = {o["zone"] for v in records.vehicles for o in v["observations"]}
    assert zones == {"main_gate", "parking_lot"}


@pytest.mark.parametrize(
    ("question", "reason"),
    [
        ("blue cars and trucks", "filters"),
        ("alerts and high alerts", "filters"),
        ("show high vehicles", "unused"),
        ("alerts for a person", "unused"),
        ("red alerts", "unused"),
        ("low confidence alerts", "unused"),
        ("suspicious person", "unused"),
        ("any serious incidents", "unused"),
        ("search for a forklift in the garage", "unused"),
        ("search for a forklift yesterday", "unused"),
        ("high, medium and low new, acknowledged and resolved alerts at the gate, garage "
         "and warehouse", "combination"),
    ],
)  # fmt: skip
def test_a_filter_that_cannot_be_applied_refuses_the_question(db, question, reason):
    assert intents.classify(question, TODAY).reason == reason
    answer, _, shown = ask(db, "All", question)
    assert answer.tool_calls == [] and "could not tell" in shown


def test_one_failed_value_is_a_partial_result(db, monkeypatch):
    from aeris.app.scoped_history import ScopedHistory

    real = ScopedHistory.get_alerts

    def flaky(self, *a, **k):
        if str(k.get("severity")) == "medium":
            raise RuntimeError("boom")
        return real(self, *a, **k)

    monkeypatch.setattr(ScopedHistory, "get_alerts", flaky)
    _, records, shown = ask(db, "All", "high and medium alerts")
    assert [i.severity for i in records.incidents] == ["high"] and "partial result" in shown


# ------------------------------------------------------------------ named scenario, both providers
def run_of(letter):
    return run_ids_for(letter)[0]


def every_tool():
    return interaction(
        fcall("g1", "get_events"),
        fcall("g2", "search_observations"),
        fcall("g3", "get_alerts"),
        fcall("g4", "get_alert_evidence", run_id=run_of("B"), alert_id="ALR-001"),
    )


@pytest.mark.parametrize("letter", ["A", "B", "C"])
@pytest.mark.parametrize("provider", ["mock", "gemini"])
def test_a_named_scenario_limits_every_record(db, letter, provider):
    llm = gemini(every_tool(), interaction(text("Done.")))[0] if provider == "gemini" else None
    question = f"What happened in scenario {letter}?"
    answer, records, _ = ask(db, "All", question, llm=llm)
    run = run_of(letter)
    assert answer.status == "answered" and answer.evidence
    assert {e.run_id for e in answer.evidence if e.run_id} == {run}
    assert {r["run_id"] for r in records.events + records.observations} == {run}
    assert {s.run_id for s in records.samples} <= {run}
    assert records.run_ids == (run,)
    assert any(f"only scenario {letter}" in x for x in answer.limitations)


def test_gemini_cannot_reach_another_scenario_even_by_asking_for_it(db):
    llm, sdk = gemini(
        interaction(
            fcall("g1", "get_alerts", run_id=run_of("B")),
            fcall("g2", "get_alert_evidence", run_id=run_of("B"), alert_id="ALR-002"),
            fcall("g3", "search_frames", run_id=run_of("C")),
        ),
        interaction(text("Nothing there.")),
    )
    answer, records, _ = ask(db, "All", "alerts in scenario A", llm=llm)
    assert [c.total for c in answer.tool_calls] == [0, 0, 0]
    assert answer.evidence == [] and records.incidents == []
    assert "limited to scenario A" in str(sdk.requests)


def test_all_scope_without_a_name_stays_all(db):
    llm, _ = gemini(interaction(fcall("g1", "get_events")), interaction(text("Listed.")))
    answer, records, _ = ask(db, "All", "What happened?", llm=llm)
    assert records.run_ids == tuple(run_ids_for("All"))
    assert len({e.run_id for e in answer.evidence if e.run_id}) == 3


@pytest.mark.parametrize(
    ("scope", "question"),
    [
        ("A", "What alerts were raised in scenario B?"),
        ("B", "show scenarios A and B"),
        ("All", "alerts in scenarios a to c"),
        ("All", "alerts, but not in scenario B"),
        ("All", "what happened in the second scenario"),
    ],
)
@pytest.mark.parametrize("provider", ["mock", "gemini"])
def test_an_outside_or_unclear_scenario_is_refused_before_any_model(db, scope, question, provider):
    llm, sdk = gemini() if provider == "gemini" else (None, None)  # an empty script: any call fails
    answer, records, shown = ask(db, scope, question, llm=llm)
    assert records.refused and answer.tool_calls == [] and answer.evidence == []
    assert answer.status == "answered" and "could not tell" in shown


@pytest.mark.parametrize("provider", ["mock", "gemini"])
def test_alert_evidence_of_a_named_scenario_respects_the_playback_time(db, provider):
    times = playback_times(db, run_ids_for("B"))
    for at, visible in ((times[len(times) // 2], False), (times[-1], True)):
        llm = None
        if provider == "gemini":
            llm = gemini(every_tool(), interaction(text("Done.")))[0]
        answer, records, _ = ask(db, "All", "explain ALR-001 in scenario B", at=at, llm=llm)
        assert any(e.record_id == "ALR-001" for e in answer.evidence) is visible
        assert {e.run_id for e in answer.evidence if e.run_id} <= {run_of("B")}
        assert all(s.at <= at for s in records.samples)


def test_a_provider_error_in_a_named_scenario_shows_no_records_and_no_secret(db):
    llm, _ = gemini(FakeApiError(401, "bad key"))
    answer, records, _ = ask(db, "All", "alerts in scenario B", llm=llm)
    assert answer.status == "llm_error" and answer.evidence == [] and records.nothing
    assert SECRET not in answer.model_dump_json()


# ----------------------------------------------------------------- the applied filters are shown
@pytest.mark.parametrize(
    ("question", "label"),
    [
        ("Show high and medium severity alerts.", "severity high or medium"),
        ("Show cars and trucks.", "type Car or Truck"),
        ("Show activity in the warehouse and garage.", "zone Warehouse or Garage"),
        ("high alerts at the gate on 17 January",
         "zone Main Gate · severity high · period 2025-01-17"),
        ("blue cars and red trucks", "(colour blue, type Car) or (colour red, type Truck)"),
        ("What alerts were raised?", "none beyond the context below"),
    ],
)  # fmt: skip
def test_the_answer_states_the_filters_that_were_applied(db, question, label):
    answer, _, _ = ask(db, "All", question)
    got = answers.applied_filters(answer)
    assert sorted(got.split(" · ")) == sorted(label.split(" · "))


def test_filters_shown_for_a_model_are_the_ones_it_used_not_the_ones_asked(db):
    llm, _ = gemini(interaction(fcall("g1", "get_alerts")), interaction(text("Done.")))
    answer, _, _ = ask(db, "All", "high alerts", llm=llm)
    assert answers.applied_filters(answer) == "none beyond the context below"


# -------------------------------------------------------------------------------- scenario lists
@pytest.mark.parametrize(
    "question",
    [
        "What happened in Scenarios B and C?",
        "alerts in scenarios B as well as C",
        "alerts in scenarios B, and also C",
        "compare alerts in scenario B vs scenario C",
    ],
)
def test_every_way_of_listing_two_scenarios_searches_both(question):
    assert set(intents.classify(question, TODAY).scenarios) == {"B", "C"}
    assert intents.classify(question, TODAY).reason is None


@pytest.mark.parametrize("letters", [("A", "C"), ("B", "C")])
@pytest.mark.parametrize("provider", ["mock", "gemini"])
def test_two_named_scenarios_leak_nothing_from_the_third(db, provider, letters):
    llm = gemini(every_tool(), interaction(text("Done.")))[0] if provider == "gemini" else None
    question = f"What happened in scenarios {letters[0]} and {letters[1]}?"
    answer, records, _ = ask(db, "All", question, llm=llm)
    allowed = {run_of(x) for x in letters}
    assert set(records.run_ids) == allowed
    assert answer.evidence and {e.run_id for e in answer.evidence if e.run_id} <= allowed
    assert {r["run_id"] for r in records.events + records.observations} <= allowed
    assert {s.run_id for s in records.samples} <= allowed


@pytest.mark.parametrize(
    "question",
    [
        "alerts in scenarios B and D",
        "alerts in scenario A, then D",
        "alerts in scenario D",
        "alerts in scenario 2",
        "scenario B alerts and scenario A vehicles",
    ],
)
@pytest.mark.parametrize("provider", ["mock", "gemini"])
def test_an_invalid_or_split_scenario_list_is_refused_not_shortened(db, question, provider):
    llm = gemini()[0] if provider == "gemini" else None
    answer, records, _ = ask(db, "All", question, llm=llm)
    assert records.refused and answer.tool_calls == [] and answer.evidence == []


@pytest.mark.parametrize(
    "question",
    ["show the latest alert", "first event at the gate", "vehicles with plate KA01", "ford cars"],
)
def test_an_ask_no_look_up_can_express_is_refused(db, question):
    answer, _, shown = ask(db, "All", question)
    assert answer.tool_calls == [] and "could not tell" in shown


def test_last_week_is_still_a_time(db):
    assert intents.classify("alerts last week", TODAY).reason is None
