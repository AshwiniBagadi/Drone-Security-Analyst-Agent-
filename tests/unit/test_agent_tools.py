"""Phase 9: the tool registry - registration, validation, delegation, bounds, read-only."""

import json
from unittest.mock import MagicMock

import pytest

from aeris.agent import ToolRegistry
from aeris.llm.models import ToolCall
from aeris.models.alert import AlertSeverity
from aeris.models.common import Zone
from tests.unit.agent_builders import NOW, TZ, call, tool_context
from tests.unit.storage_builders import (
    BLUE,
    EMPTY,
    ambiguous_frames,
    entry_frames,
    f,
    presence_frames,
    saved,
)

EXPECTED = {
    "search_frames", "search_observations", "get_events", "get_candidate_events",
    "get_vehicle_history", "get_alerts", "get_alert_evidence", "get_monitoring_gaps",
    "get_location_status", "search_text",
}  # fmt: skip
REG = ToolRegistry()


def run(q, name, call_id="c1", **args):
    return REG.execute(call(name, call_id, **args), tool_context(q))


# -- registration ------------------------------------------------------------------------------
def test_exactly_the_planned_read_only_tools_are_registered():
    assert set(REG.names()) == EXPECTED
    for d in REG.definitions():
        assert d.description and "Read-only" in d.description
        assert d.parameters.get("type") == "object" and "properties" in d.parameters
        assert d.parameters.get("additionalProperties") is False  # unknown arguments are refused
    forbidden = ("delete", "update", "acknowledge", "resolve", "save", "write", "replace", "drop")
    assert not [n for n in REG.names() if any(w in n for w in forbidden)]


def test_schemas_describe_real_arguments_and_enums():
    schema = {d.name: d.parameters for d in REG.definitions()}
    alerts = schema["get_alerts"]["properties"]
    assert {"status", "severity", "rule_id", "zone", "period", "start", "end", "run_id"} <= set(
        alerts
    )
    assert schema["get_alert_evidence"]["required"] == ["run_id", "alert_id"]
    assert schema["get_location_status"]["required"] == ["zone"]
    json.dumps(schema)  # serialisable for any provider


def test_duplicate_tool_names_are_refused():
    from aeris.agent.tools import DEFAULT_TOOLS

    with pytest.raises(ValueError):
        ToolRegistry((*DEFAULT_TOOLS, DEFAULT_TOOLS[0]))


# -- valid calls and serialisation -------------------------------------------------------------
def test_valid_call_returns_a_serialisable_envelope_with_ids_and_local_times():
    _, q, p = saved(entry_frames())
    r = run(q, "get_alerts", severity="high", zone="warehouse")
    assert r.ok and r.error_code is None
    out = json.loads(json.dumps(r.output))  # round-trips through JSON
    assert (out["tool"], out["ok"], out["found"], out["count"], out["total"]) == (
        "get_alerts", True, True, 1, 1,
    )  # fmt: skip
    (rec,) = out["records"]
    assert rec["record_class"] == "alert" and rec["run_id"] == "r1"
    assert rec["alert"]["alert_id"] == p.alerts.alerts[0].alert.alert_id
    assert rec["claim"].startswith("entry:") and rec["identity"] == "confirmed"
    assert rec["alert"]["timestamp"].endswith("Z") or "+00:00" in rec["alert"]["timestamp"]
    assert rec["alert"]["timestamp_local"].endswith("+05:30")  # property time next to UTC


def test_presence_alert_is_labelled_presence_only():
    _, q, _ = saved(presence_frames())
    (rec,) = run(q, "get_alerts").output["records"]
    assert rec["alert"]["rule_id"] == "restricted_zone_presence"
    assert "NOT established" in rec["claim"]


def test_ambiguous_identity_is_labelled_unconfirmed_with_hypotheses_unmerged():
    _, q, _ = saved(ambiguous_frames())
    (rec,) = run(q, "get_alerts", requires_manual_review=True).output["records"]
    assert rec["identity"].startswith("UNCONFIRMED") and rec["alert"]["entity_ids"] == []
    assert rec["compatible_entity_ids"] == ["ENT-001", "ENT-002"]


def test_candidate_and_confirmed_events_come_from_different_tools():
    _, q, _ = saved(
        [
            f("E0", 0, "warehouse", EMPTY),
            f("E1", 30, "warehouse", EMPTY),  # two empties: a confirmed empty period
            f("U", 60, "warehouse", "Something that may be a person is visible inside."),
        ]
    )
    cands = run(q, "get_candidate_events").output["records"]
    events = run(q, "get_events").output["records"]
    assert cands and all(c["record_class"] == "candidate_event" for c in cands)
    assert all("NOT CONFIRMED" in c["status"] for c in cands)
    assert events and all(e["record_class"] == "confirmed_event" for e in events)
    assert not {c["candidate_id"] for c in cands} & {e["event_id"] for e in events}


def test_gap_and_location_tools_never_say_empty_for_missing_data():
    frames = [f("W0", 0, "warehouse", EMPTY), f("W1", 600, "warehouse", EMPTY),
              f("W2", 3600, "warehouse", EMPTY)]  # fmt: skip
    _, q, _ = saved(frames)
    gaps = run(q, "get_monitoring_gaps", zone="warehouse").output["records"]
    assert gaps and "UNKNOWN, not empty" in gaps[0]["meaning"]
    inside = run(q, "get_location_status", zone="warehouse", at="2025-01-18T09:03:00").output
    (status,) = inside["records"]  # 09:03 IST = 03:33 UTC, inside the 600..3600 s gap
    assert status["state"]["kind"] == "monitoring_gap" and status["confirmed_empty"] is False
    sampled = run(q, "get_location_status", zone="warehouse", time_of_day="08:40").output
    assert sampled["records"][0]["confirmed_empty"] is True  # 03:10 UTC: between two empty samples


# -- invalid arguments -------------------------------------------------------------------------
@pytest.mark.parametrize(
    ("name", "args"),
    [
        ("get_alerts", {"zone": "basement"}),
        ("get_alerts", {"severity": "critical"}),
        ("get_alerts", {"nonsense": 1}),
        ("get_alerts", {"limit": 0}),
        ("get_alerts", {"limit": 1000}),
        ("get_alerts", {"requires_manual_review": "perhaps"}),
        ("search_observations", {"min_confidence": 7}),
        ("search_observations", {"object_type": "dragon"}),
        ("get_alert_evidence", {"alert_id": "ALR-001"}),
        ("get_alert_evidence", {"run_id": "", "alert_id": "x"}),
        ("get_location_status", {}),
        ("search_text", {"text": ""}),
        ("search_text", {"text": "a", "kinds": ["table"]}),
        ("get_events", {"event_type": "teleport"}),
    ],
)
def test_invalid_arguments_are_rejected_before_any_query(name, args):
    spy = MagicMock()
    r = REG.execute(call(name, **args), tool_context(spy))
    assert not r.ok and r.error_code == "invalid_arguments" and r.error_message
    assert spy.method_calls == []  # nothing reached the query layer
    assert r.output["ok"] is False and r.output["error"] == "invalid_arguments"


@pytest.mark.parametrize(
    "args",
    [
        {"period": "tomorrow"},
        {"period": "today", "start": "2025-01-01"},
        {"start": "garbage"},
        {"start": "2025-01-02", "end": "2025-01-01"},
    ],
)
def test_uninterpretable_time_is_rejected_not_guessed(args):
    spy = MagicMock()
    r = REG.execute(call("get_events", **args), tool_context(spy))
    assert r.error_code == "invalid_arguments" and spy.method_calls == []


def test_location_status_needs_exactly_one_way_to_say_when():
    _, q, _ = saved(entry_frames())
    both = run(
        q, "get_location_status", zone="warehouse", at="2025-01-18T09:00", time_of_day="09:00"
    )
    neither = run(q, "get_location_status", zone="warehouse")
    clash = run(q, "get_location_status", zone="warehouse", at="2025-01-18T09:00", period="today")
    bad = run(q, "get_location_status", zone="warehouse", time_of_day="9 o'clock")
    assert [r.error_code for r in (both, neither, clash, bad)] == ["invalid_arguments"] * 4


def test_unknown_tool_is_rejected_and_nothing_runs():
    spy = MagicMock()
    for name in ("os.system", "delete_run", "get_alerts; DROP TABLE alerts", "GET_ALERTS"):
        r = REG.execute(
            ToolCall(id="x", name=name, arguments={"cmd": "rm -rf /"}), tool_context(spy)
        )
        assert not r.ok and r.error_code == "unknown_tool"
    assert spy.method_calls == []


# -- delegation to HistoryQueries --------------------------------------------------------------
def test_arguments_are_passed_to_the_matching_query_method():
    _, q, _ = saved(entry_frames())
    spy = MagicMock(wraps=q)
    r = REG.execute(
        call("get_alerts", severity="high", zone="warehouse", period="2025-01-18", run_id="r1"),
        tool_context(spy),
    )
    assert r.ok
    (c,) = spy.get_alerts.call_args_list
    assert c.kwargs["severity"] is AlertSeverity.HIGH and c.kwargs["zone"] is Zone.WAREHOUSE
    assert c.kwargs["run_id"] == "r1" and c.kwargs["status"] is None
    # 2025-01-18 property day -> UTC bounds
    assert c.kwargs["start"].isoformat() == "2025-01-18T00:00:00+05:30"
    assert c.kwargs["end"].utcoffset().total_seconds() == 5.5 * 3600
    assert len(spy.method_calls) == 1  # exactly one query, no extra reads or writes


def test_time_arguments_reach_the_query_as_property_local_instants():
    _, q, _ = saved(entry_frames())
    spy = MagicMock(wraps=q)
    REG.execute(
        call("search_observations", start="2025-01-18T08:00", end="2025-01-18T09:00"),
        tool_context(spy),
    )
    kw = spy.search_observations.call_args.kwargs
    assert kw["start"].isoformat() == "2025-01-18T08:00:00+05:30"
    assert kw["end"].isoformat() == "2025-01-18T09:00:00+05:30"


# -- missing records, errors, bounds, read-only ------------------------------------------------
def test_missing_alert_is_a_clean_not_found_not_an_error():
    _, q, _ = saved(entry_frames())
    out = run(q, "get_alert_evidence", run_id="r1", alert_id="ALR-404").output
    assert out["ok"] and out["found"] is False and out["records"] == []
    assert "no alert ALR-404" in out["notes"][0]
    assert run(q, "get_alerts", zone="garage").output["found"] is False


def test_alert_evidence_resolves_events_observations_frames_and_finding():
    _, q, p = saved(entry_frames())
    alert_id = p.alerts.alerts[0].alert.alert_id
    (rec,) = run(q, "get_alert_evidence", run_id="r1", alert_id=alert_id).output["records"]
    assert [fr["frame_id"] for fr in rec["frames"]] == ["E0", "W1"]
    assert rec["restricted_zone_finding"]["entry_established"] is True
    assert rec["events"][0]["record_class"] == "confirmed_event"
    assert rec["candidate_events"] == [] and rec["alert"]["run_id"] == "r1"


def test_a_failing_query_becomes_a_tool_error_without_leaking_details():
    spy = MagicMock()
    spy.get_alerts.side_effect = RuntimeError("disk I/O error at C:/secret/aeris.db")
    r = REG.execute(call("get_alerts"), tool_context(spy))
    assert not r.ok and r.error_code == "tool_error"
    assert "secret" not in json.dumps(r.output) and "aeris.db" not in json.dumps(r.output)
    assert "RuntimeError" in r.error_message


def test_output_is_bounded_by_count_and_by_size():
    frames = [f(f"G{i}", i * 60, "garage", BLUE) for i in range(12)]
    _, q, _ = saved(frames)
    small = REG.execute(call("search_frames"), tool_context(q, max_items=5)).output
    assert (small["count"], small["total"], small["truncated"]) == (5, 12, True)
    asked = run(q, "search_frames", limit=3).output
    assert (asked["count"], asked["total"], asked["truncated"]) == (3, 12, True)
    tiny = REG.execute(call("search_frames"), tool_context(q, max_chars=900)).output
    assert tiny["truncated"] and tiny["count"] < 12 and len(json.dumps(tiny)) < 4000
    full = run(q, "search_frames").output
    assert (full["count"], full["truncated"]) == (12, False)


def test_every_tool_is_read_only():
    db, q, _ = saved(ambiguous_frames())
    before = db.runs.counts("r1")
    snapshot = db.conn.execute("SELECT COUNT(*) FROM alert_history").fetchone()[0]
    for name in REG.names():
        args = {"zone": "warehouse"} if name == "get_location_status" else {}
        if name == "get_location_status":
            args["time_of_day"] = "09:00"
        if name == "get_alert_evidence":
            args = {"run_id": "r1", "alert_id": "ALR-001"}
        if name == "search_text":
            args = {"text": "blue"}
        assert REG.execute(call(name, **args), tool_context(q)).ok, name
    assert db.runs.counts("r1") == before
    assert db.conn.execute("SELECT COUNT(*) FROM alert_history").fetchone()[0] == snapshot
    assert not db.conn.in_transaction


def test_search_text_is_marked_as_leads_only_and_survives_hostile_input():
    _, q, _ = saved([f("G1", 0, "garage", BLUE)])
    out = run(q, "search_text", text='blue"; DROP TABLE frames; --').output
    assert out["ok"] and "not proof" in out["notes"][0]
    assert run(q, "search_text", text="blue").output["records"][0]["record_class"] == "text_hit"


def test_vehicle_history_keeps_unassociated_sightings_separate():
    _, q, _ = saved(ambiguous_frames())
    out = run(q, "get_vehicle_history", color="blue").output
    assert [t["entity"]["entity_id"] for t in out["records"]] == ["ENT-001", "ENT-002"]
    assert out["unassociated"][0]["association_outcome"] == "ambiguous"
    assert "not claimed" in out["note"]


def test_context_uses_the_injected_time_not_the_clock():
    _, q, _ = saved(entry_frames())
    a = REG.execute(call("get_events", period="today"), tool_context(q, NOW)).output["range"]
    assert a["start_local"].startswith("2025-01-18T00:00:00") and a["timezone"] == TZ
