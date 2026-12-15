"""Telemetry validation and frame<->telemetry linking."""

from aeris.ingestion import IssueCode, LinkMethod, LinkReason, ingest_raw
from tests.unit.ingestion_builders import config, frame, tel


def link(frames, telemetry, tolerance=None, frame_id=None):
    r = ingest_raw(frames, telemetry, config(tolerance))
    return r, r.link_for(frame_id or frames[0]["frame_id"])


def test_reference_match_exact():
    r, lk = link([frame("F", 0, tel="T")], [tel("T", 0)])
    assert (lk.method, lk.telemetry_id, lk.delta_s) == (LinkMethod.REFERENCE, "T", 0.0)


def test_reference_within_tolerance_inclusive_and_outside():
    _, ok = link([frame("F", 0, tel="T")], [tel("T", 5)], tolerance=5)
    assert ok.method is LinkMethod.REFERENCE and ok.delta_s == 5.0
    _, bad = link([frame("F", 0, tel="T")], [tel("T", 6)], tolerance=5)
    assert bad.method is LinkMethod.NONE and bad.reason is LinkReason.REFERENCE_INCONSISTENT


def test_reference_to_other_drone_is_not_linked():
    _, lk = link([frame("F", 0, tel="T")], [tel("T", 0, drone="D2")])
    assert lk.reason is LinkReason.REFERENCE_INCONSISTENT


def test_timestamp_match_without_reference():
    _, exact = link([frame("F", 100)], [tel("T", 100)], tolerance=0)
    assert exact.method is LinkMethod.TIMESTAMP and exact.telemetry_id == "T"
    _, near = link([frame("F", 100)], [tel("T", 103)], tolerance=5)
    assert near.method is LinkMethod.TIMESTAMP and near.delta_s == 3.0


def test_tolerance_zero_requires_exact_timestamp():
    _, lk = link([frame("F", 100)], [tel("T", 101)], tolerance=0)
    assert lk.reason is LinkReason.NO_REFERENCE_NO_CANDIDATE


def test_nearest_of_several_candidates_is_chosen():
    _, lk = link([frame("F", 100)], [tel("T1", 95), tel("T2", 102), tel("T3", 106)], tolerance=10)
    assert lk.telemetry_id == "T2"


def test_equidistant_candidates_are_ambiguous_and_not_linked():
    _, lk = link([frame("F", 100)], [tel("T1", 98), tel("T2", 102)], tolerance=5)
    assert lk.method is LinkMethod.NONE and lk.reason is LinkReason.AMBIGUOUS
    assert lk.candidate_ids == ["T1", "T2"] and lk.telemetry_id is None


def test_other_drones_telemetry_is_never_a_candidate():
    _, lk = link([frame("F", 100)], [tel("T", 100, drone="D2")])
    assert lk.reason is LinkReason.NO_REFERENCE_NO_CANDIDATE


def test_missing_referenced_telemetry_does_not_fall_back_to_a_guess():
    _, lk = link([frame("F", 100, tel="GONE")], [tel("T", 100)])
    assert lk.method is LinkMethod.NONE and lk.reason is LinkReason.REFERENCE_MISSING


def test_rejected_referenced_telemetry_is_not_linked_but_explained():
    bad = tel("T", 100, latitude=123.4, longitude=10.0)
    r, lk = link([frame("F", 100, tel="T")], [bad])
    assert lk.reason is LinkReason.REFERENCE_REJECTED
    assert [x.record_id for x in r.rejected_telemetry] == ["T"]
    assert any(i.code is IssueCode.REJECTED_TELEMETRY for i in r.issues)
    assert r.telemetry == []


def test_invalid_telemetry_values_are_rejected():
    bad = [
        tel("B1", 0, battery_pct=140),
        tel("B2", 0, altitude_m=-3),
        tel("B3", 0, latitude=10.0),  # longitude missing
        {"telemetry_id": "B4", "drone_id": "D1"},  # no timestamp
    ]
    r = ingest_raw([], [*bad, tel("OK", 0)], config())
    assert [t.telemetry_id for t in r.telemetry] == ["OK"]
    assert len(r.rejected_telemetry) == 4


def test_late_telemetry_still_links():
    frames = [frame("F1", 0, tel="T1"), frame("F2", 600, tel="T2")]
    r = ingest_raw(frames, [tel("T2", 600), tel("T1", 0)], config())
    assert [lk.telemetry_id for lk in r.telemetry_links] == ["T1", "T2"]
    assert [x.record_id for x in r.late_records if x.record_type == "telemetry"] == ["T1"]


def test_identical_duplicate_telemetry_counts_once_and_still_links():
    r = ingest_raw([frame("F", 0, tel="T")], [tel("T", 0), tel("T", 0)], config())
    assert len(r.telemetry) == 1 and r.duplicates[0].record_type == "telemetry"
    assert r.link_for("F").method is LinkMethod.REFERENCE


def test_conflicting_telemetry_is_quarantined_and_not_linked():
    r = ingest_raw(
        [frame("F", 0, tel="T")],
        [tel("T", 0, battery_pct=50), tel("T", 0, battery_pct=60)],
        config(),
    )
    assert r.telemetry == []
    assert r.conflicts[0].record_type == "telemetry"
    assert r.link_for("F").reason is LinkReason.REFERENCE_CONFLICTED


def test_valid_and_rejected_copies_of_one_id_are_a_conflict():
    r = ingest_raw([frame("F", 0, tel="T")], [tel("T", 0), tel("T", 0, battery_pct=999)], config())
    assert r.link_for("F").reason is LinkReason.REFERENCE_CONFLICTED
    assert r.telemetry == []


def test_one_telemetry_sample_may_serve_two_close_frames():
    r = ingest_raw([frame("F1", 0), frame("F2", 2, zone="garage")], [tel("T", 1)], config(5))
    assert [lk.telemetry_id for lk in r.telemetry_links] == ["T", "T"]
    assert not any(i.code is IssueCode.TELEMETRY_NOT_LINKED for i in r.issues)


def test_every_ordered_frame_gets_exactly_one_link_in_order():
    frames = [frame("F2", 600), frame("F1", 0), frame("F3", 1200)]
    r = ingest_raw(frames, [tel("T", 600)], config(0))
    assert [lk.frame_id for lk in r.telemetry_links] == r.frame_ids()
    assert [lk.method for lk in r.telemetry_links] == [
        LinkMethod.NONE,
        LinkMethod.TIMESTAMP,
        LinkMethod.NONE,
    ]
