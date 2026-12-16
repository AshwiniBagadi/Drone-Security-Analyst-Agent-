"""Phase 9: evidence integrity - answers cite only retrieved records and keep the distinctions."""

import json
import re

import pytest

from aeris.agent.evidence import collect_evidence, compute_limitations, ungrounded_ids
from tests.unit.agent_builders import ScriptedLLM, agent_for, ask_tools, call, say
from tests.unit.storage_builders import (
    BLUE,
    EMPTY,
    MAYBE,
    ambiguous_frames,
    entry_frames,
    f,
    presence_frames,
)

ID = re.compile(r"\b(?:OBS|EV|ALR|CAND|ENT|GAP)-[A-Za-z0-9]+(?:[-_][A-Za-z0-9]+)*")
GAPPED = [
    f("W0", 0, "warehouse", EMPTY),
    f("W1", 600, "warehouse", EMPTY),
    f("W2", 3600, "warehouse", EMPTY),
]


def ask(frames, question, **kw):
    agent, q, p = agent_for(frames, **kw)
    return agent.ask(question), q, p


def test_every_id_in_the_answer_was_retrieved_and_exists_in_the_database():
    a, q, p = ask(entry_frames() + [f("G", 5, "garage", BLUE)], "What alerts and events happened?")
    cited = set(ID.findall(a.text))
    assert cited
    refs = {e.record_id for e in a.evidence}
    assert cited <= refs
    alert_ids = {x.item.alert.alert_id for x in q.get_alerts()}
    event_ids = {x.item.event_id for x in q.get_events()}
    for e in a.evidence:
        if e.kind == "alert":
            assert e.record_id in alert_ids
        if e.kind == "event":
            assert e.record_id in event_ids
        assert e.run_id == "r1"


def test_evidence_covers_frames_observations_events_alerts_and_run_ids():
    a, _, _ = ask(
        entry_frames(),
        "Show the evidence supporting the alert",
    )
    kinds = {e.kind for e in a.evidence}
    assert {"alert", "event", "observation", "frame", "entity", "finding"} <= kinds
    frames = {e.record_id for e in a.evidence if e.kind == "frame"}
    assert frames == {"E0", "W1"}  # the empty frame that establishes the entry, and the sighting
    assert all(e.run_id == "r1" for e in a.evidence)
    assert all("HYPOTHESIS" in (e.note or "") for e in a.evidence if e.kind == "entity")


def test_a_draft_citing_an_unretrieved_record_is_withheld():
    llm = ScriptedLLM(
        ask_tools(call("get_alerts")), say("Alert ALR-777 shows a break-in at EV-999.")
    )
    a, _, _ = ask(entry_frames(), "alerts?", llm=llm)
    assert (
        a.grounding_issues
        and "ALR-777" in a.grounding_issues[0]
        and "EV-999" in a.grounding_issues[0]
    )
    assert "ALR-777" not in a.text.replace("(ALR-777", "").split("not retrieved")[0]
    assert a.text.startswith("The drafted answer was withheld")
    assert a.evidence and a.status == "answered"


def test_a_draft_citing_only_retrieved_records_is_kept_verbatim():
    def cite(messages):
        out = json.loads(next(m.content for m in reversed(messages) if m.role == "tool"))
        return say(f"Alert {out['records'][0]['alert']['alert_id']} exists.")

    a, _, p = ask(entry_frames(), "alerts?", llm=ScriptedLLM(ask_tools(call("get_alerts")), cite))
    assert a.grounding_issues == [] and p.alerts.alerts[0].alert.alert_id in a.text


def test_frame_ids_in_scenario_style_are_checked_too():
    a = ungrounded_ids("seen at B-F020 and B-F099", [])
    assert a == ["B-F020", "B-F099"]


def test_no_matching_records_says_so_and_invents_nothing():
    a, _, _ = ask(entry_frames(), "Were there any trucks in the garage today?")
    assert "No matching records were found" in a.text
    assert a.evidence == []
    assert any("absence of a record is not proof of absence" in x for x in a.limitations)
    assert not ID.findall(a.text)


def test_candidates_are_never_presented_as_confirmed():
    frames = [f("E0", 0, "warehouse", EMPTY), f("U", 60, "warehouse", MAYBE)]
    a, q, p = ask(frames, "Were there any possible events in the warehouse?")
    assert p.reasoning.candidate_events
    assert "CANDIDATE, NOT CONFIRMED" in a.text and "CONFIRMED event" not in a.text.replace(
        "NOT CONFIRMED", ""
    )
    assert any("NOT confirmed events" in x for x in a.limitations)
    assert [c.call.name for c in a.tool_calls] == ["get_candidate_events"]
    cand_ids = {c.candidate_id for c in p.reasoning.candidate_events}
    assert cand_ids <= {e.record_id for e in a.evidence if e.kind == "candidate_event"}
    # asking for confirmed events must not surface candidates
    b, _, _ = ask(frames, "What events happened in the warehouse?")
    assert "CAND-" not in b.text and not any(e.kind == "candidate_event" for e in b.evidence)


def test_entry_and_presence_are_described_correctly():
    entry, _, _ = ask(entry_frames(), "What alerts were generated?")
    assert "entry: a transition into the restricted zone is established" in entry.text
    assert "presence only" not in entry.text
    assert not any("PRESENCE" in x for x in entry.limitations)
    presence, _, _ = ask(presence_frames(), "What alerts were generated?")
    assert "presence only: observed inside; entry NOT established" in presence.text
    assert "entry: a transition" not in presence.text and "entered" not in presence.text.lower()
    assert any("PRESENCE" in x and "not established" in x for x in presence.limitations)


def test_ambiguous_identity_and_manual_review_are_preserved():
    a, _, p = ask(ambiguous_frames(), "Which alerts need manual review?")
    assert "identity UNCONFIRMED, manual review required" in a.text
    assert "none assigned" in a.text and "['ENT-001', 'ENT-002']" in a.text
    assert any("Identity is unconfirmed" in x for x in a.limitations)
    assert p.alerts.alerts[0].alert.entity_ids == []
    assert "entity hypothesis []" not in a.text  # no made-up identity phrasing for the alert


def test_vehicle_history_does_not_merge_ambiguous_sightings():
    a, _, _ = ask(ambiguous_frames(), "When was a blue SUV last seen?")
    assert "ENT-001" in a.text and "ENT-002" in a.text and "NOT tied to any entity" in a.text
    assert "Not proof of one vehicle" in a.text
    assert any("could not be tied to one entity" in x for x in a.limitations)


def test_a_monitoring_gap_is_never_reported_as_an_empty_observation():
    a, _, _ = ask(GAPPED, "Is the warehouse empty at 09:03 on 2025-01-18?")  # 03:33 UTC: in the gap
    assert "monitoring_gap" in a.text and "confirmed empty: False" in a.text
    assert "confirmed empty: True" not in a.text
    g, _, _ = ask(GAPPED, "Were there any monitoring gaps in the warehouse?")
    assert "UNKNOWN, not empty" in g.text
    assert any("state there is unknown" in x for x in g.limitations)


def test_explicit_empty_evidence_is_reported_as_empty_only_when_it_exists():
    a, _, _ = ask(GAPPED, "Is the warehouse empty at 08:35 on 2025-01-18?")  # between two empties
    assert "empty_between_samples" in a.text and "confirmed empty: True" in a.text


def test_sampled_data_is_never_described_as_continuous_monitoring():
    a, _, _ = ask(entry_frames(), "Was a person observed in the warehouse?")
    assert any("not continuous monitoring" in x for x in a.limitations)
    assert "continuously" not in a.text.lower()


def test_keyword_search_is_marked_as_a_lead_not_identity_proof():
    a, _, _ = ask([f("G1", 0, "garage", BLUE)], "Search for blue")
    assert [c.call.name for c in a.tool_calls] == ["search_text"]
    assert any("not proof" in x for x in a.limitations)


def test_truncation_is_disclosed():
    frames = [f(f"G{i}", i * 60, "garage", BLUE) for i in range(8)]
    a, _, _ = ask(frames, "Show the frames in the garage", max_items=3)
    assert any("truncated" in x for x in a.limitations) and "(truncated)" in a.text
    assert len([e for e in a.evidence if e.kind == "frame"]) == 3


def test_collect_evidence_reads_only_ids_present_in_outputs():
    refs = collect_evidence([{"records": [{"run_id": "r", "frame_id": "F1", "entity_ids": ["E"]}]}])
    assert [(r.kind, r.record_id, r.run_id) for r in refs] == [
        ("frame", "F1", "r"),
        ("entity", "E", "r"),
    ]
    assert compute_limitations([], 0)[0].startswith("No stored records")


@pytest.mark.parametrize("question", ["What alerts were generated?", "frames in warehouse"])
def test_full_text_contains_answer_evidence_and_limitations(question):
    a, _, _ = ask(entry_frames(), question)
    text = a.full_text()
    assert a.text in text and "Evidence:" in text
    assert ("Limitations:" in text) == bool(a.limitations)
