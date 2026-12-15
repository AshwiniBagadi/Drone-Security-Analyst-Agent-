"""Frame validation, duplicates, conflicts, ordering."""

import copy

from aeris.ingestion import IssueCode, ingest_raw
from tests.unit.ingestion_builders import config, frame, tel


def run(frames, telemetry=(), tolerance=None):
    return ingest_raw(frames, telemetry, config(tolerance))


def test_valid_frames_are_accepted_in_chronological_order():
    r = run([frame("F2", 100), frame("F1", 0), frame("F3", 200)])
    assert r.frame_ids() == ["F1", "F2", "F3"]
    assert r.summary.frames_accepted == 3
    assert r.gaps == [] and r.conflicts == [] and r.duplicates == []
    assert [i.arrival_index for i in r.ordered_frames] == [1, 0, 2]


def test_identical_duplicate_creates_one_record_and_keeps_evidence():
    f = frame("F1", 0)
    r = run([f, frame("F2", 10), copy.deepcopy(f), copy.deepcopy(f)])
    assert r.frame_ids() == ["F1", "F2"]
    (d,) = r.duplicates
    assert (d.record_id, d.first_arrival_index, d.duplicate_arrival_indexes) == ("F1", 0, [2, 3])
    assert r.conflicts == []
    assert r.summary.frame_duplicates == 2 and r.summary.frames_accepted == 2


def test_duplicate_delivered_late_at_other_position_is_still_a_duplicate():
    r = run([frame("F1", 0), frame("F2", 10), frame("F3", 20), frame("F1", 0)])
    assert r.frame_ids() == ["F1", "F2", "F3"]
    assert r.duplicates[0].duplicate_arrival_indexes == [3]
    assert r.late_records == []  # the duplicate is not a separate late record


def test_conflicting_duplicate_is_quarantined_not_overwritten():
    a = frame("F1", 0, desc="A person at the gate.")
    b = frame("F1", 0, desc="An empty gate.")
    r = run([a, b, frame("F2", 10)])
    assert r.frame_ids() == ["F2"]  # neither version trusted
    (c,) = r.conflicts
    assert c.record_id == "F1" and c.differing_fields == ["description"]
    assert [v.arrival_index for v in c.versions] == [0, 1]
    assert {v.content["description"] for v in c.versions} == {a["description"], b["description"]}
    assert any(i.code is IssueCode.CONFLICTING_FRAME for i in r.issues)
    assert r.duplicates == []


def test_conflict_on_timestamp_is_reported():
    r = run([frame("F1", 0), frame("F1", 60)])
    assert r.conflicts[0].differing_fields == ["timestamp"]


def test_out_of_order_arrival_is_reordered_and_reported():
    r = run([frame("F1", 0), frame("F3", 200), frame("F2", 100)])
    assert r.frame_ids() == ["F1", "F2", "F3"]
    (late,) = r.late_records
    assert (late.record_id, late.latest_prior_id, late.lateness_s) == ("F2", "F3", 100.0)
    assert {i.frame.frame_id: i.out_of_order for i in r.ordered_frames} == {
        "F1": False,
        "F2": True,
        "F3": False,
    }


def test_equal_timestamps_ordered_by_sequence_then_id():
    r = run([frame("B", 0, seq=2), frame("A", 0, seq=3), frame("C", 0, seq=1)])
    assert r.frame_ids() == ["C", "B", "A"]
    r2 = run([frame("B", 0), frame("A", 0)])
    assert r2.frame_ids() == ["A", "B"]


def test_invalid_frames_are_rejected_with_reasons_and_not_lost():
    bad = [
        {"frame_id": "X1", "timestamp": "2025-01-18T03:00:00Z", "zone": "garage", "drone_id": "D1"},
        frame("X2", 0, zone="roof"),
        {**frame("X3", 0), "timestamp": "2025-01-18T03:00:00"},  # naive
        {**frame("X4", 0), "mystery": 1},
        "not a dict",
    ]
    r = run([frame("OK", 5), *bad])
    assert r.frame_ids() == ["OK"]
    assert [x.index for x in r.rejected_frames] == [1, 2, 3, 4, 5]
    assert [x.record_id for x in r.rejected_frames] == ["X1", "X2", "X3", "X4", None]
    assert "description" in r.rejected_frames[0].errors[0]
    assert r.summary.frames_rejected == 5
    assert sum(i.code is IssueCode.REJECTED_FRAME for i in r.issues) == 5


def test_sequence_collision_and_order_mismatch_are_flagged_not_hidden():
    r = run([frame("F1", 0, seq=1), frame("F2", 100, seq=1)])
    assert any(i.code is IssueCode.SEQUENCE_COLLISION for i in r.issues)
    r = run([frame("F1", 0, seq=5), frame("F2", 100, seq=3)])
    assert any(i.code is IssueCode.SEQUENCE_ORDER_MISMATCH for i in r.issues)


def test_raw_inputs_are_not_modified():
    frames = [frame("F2", 100, seq=2), frame("F1", 0, seq=1), frame("F1", 0, seq=1)]
    tels = [tel("T1", 0), {"telemetry_id": "T2", "timestamp": "x", "drone_id": "D1"}]
    before = copy.deepcopy((frames, tels))
    run(frames, tels)
    assert (frames, tels) == before


def test_empty_input_is_handled():
    r = run([], [])
    assert r.ordered_frames == [] and r.gaps == []
    assert {c.frame_count for c in r.zone_coverage} == {0}
    assert sum(i.code is IssueCode.ZONE_NEVER_OBSERVED for i in r.issues) == 4
