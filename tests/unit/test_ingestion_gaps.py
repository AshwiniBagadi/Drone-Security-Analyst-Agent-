"""Monitoring-gap rules: zone gaps, sequence gaps, boundaries, first/last-frame policy."""

import pytest

from aeris.ingestion import IssueCode, ingest_raw
from aeris.models.gap import GapReason
from tests.unit.ingestion_builders import config, frame, ts

LIMIT = 1500  # 1200 expected interval + 300 grace, from config/property.json


def run(frames):
    return ingest_raw(frames, [], config())


def test_limit_comes_from_config():
    assert run([]).parameters.gap_limit_s == LIMIT


@pytest.mark.parametrize(
    ("delta", "is_gap"), [(LIMIT - 1, False), (LIMIT, False), (LIMIT + 1, True), (1200, False)]
)
def test_zone_gap_boundary_is_strictly_greater(delta, is_gap):
    r = run([frame("A", 0, zone="warehouse"), frame("B", delta, zone="warehouse")])
    assert [g.gap.reason for g in r.gaps] == ([GapReason.NO_FRAMES_IN_INTERVAL] if is_gap else [])


def test_zone_gap_carries_evidence_and_zone():
    r = run([frame("A", 0, zone="warehouse", seq=1), frame("B", 2000, zone="warehouse", seq=2)])
    (g,) = r.gaps
    assert g.gap.zone.value == "warehouse" and g.gap.missing_sequences == []
    assert (g.after_frame_id, g.before_frame_id) == ("A", "B")
    assert (g.after_sequence, g.before_sequence) == (1, 2)
    assert g.gap.start_time.strftime("%H:%M:%S") == "03:00:00"
    assert g.gap.end_time.strftime("%H:%M:%S") == "03:33:20"


def test_gaps_are_per_zone_other_zones_do_not_fill_them():
    frames = [frame("W1", 0, zone="warehouse")]
    frames += [frame(f"P{i}", i * 600, zone="parking_lot") for i in range(1, 6)]
    frames += [frame("W2", 3000, zone="warehouse")]
    r = run(frames)
    assert [g.gap.zone.value for g in r.gaps] == ["warehouse"]


def test_empty_frames_are_coverage_not_gaps():
    desc = "No people or vehicles visible."
    r = run([frame(f"E{i}", i * 1200, zone="garage", desc=desc) for i in range(5)])
    assert r.gaps == []
    cov = next(c for c in r.zone_coverage if c.zone.value == "garage")
    assert cov.frame_count == 5


def test_first_frame_late_creates_no_gap_and_invents_no_start():
    # garage is first seen 5000 s after the others began: nothing is known before it.
    frames = [frame(f"P{i}", i * 1200, zone="parking_lot") for i in range(5)]
    frames.append(frame("G1", 5000, zone="garage"))
    r = run(frames)
    assert r.gaps == []
    cov = next(c for c in r.zone_coverage if c.zone.value == "garage")
    assert cov.first_frame_id == "G1" and cov.first_time.strftime("%H:%M:%S") == "04:23:20"
    assert not any(g.gap.start_time < cov.first_time and g.gap.zone == cov.zone for g in r.gaps)


def test_silence_after_last_frame_is_not_a_gap():
    r = run([frame("A", 0), frame("B", 600), frame("Z", 50000, zone="garage")])
    assert r.gaps == []  # parking_lot's later silence is unknown, not a bounded gap


def test_single_frame_zone_has_no_gap():
    assert run([frame("A", 0)]).gaps == []


def test_sequence_gap_is_drone_wide_with_no_zone_and_bounds():
    frames = [
        frame("A", 0, zone="parking_lot", seq=1),
        frame("B", 600, zone="warehouse", seq=2),
        frame("C", 1800, zone="garage", seq=5),
    ]
    r = run(frames)
    (g,) = r.gaps
    assert g.gap.zone is None and g.gap.reason is GapReason.MISSING_SEQUENCE
    assert g.gap.missing_sequences == [3, 4]  # one consecutive run -> one gap
    assert (g.after_frame_id, g.before_frame_id) == ("B", "C")
    assert any(i.code is IssueCode.MISSING_SEQUENCE for i in r.issues)


def test_separate_missing_runs_make_separate_gaps():
    frames = [frame(f"F{n}", n * 100, seq=n) for n in (1, 2, 4, 5, 8)]
    r = run(frames)
    assert [g.gap.missing_sequences for g in r.gaps] == [[3], [6, 7]]


def test_sequence_gap_never_infers_a_zone_even_if_neighbours_share_one():
    frames = [frame("A", 0, zone="garage", seq=1), frame("B", 600, zone="garage", seq=3)]
    (g,) = run(frames).gaps
    assert g.gap.zone is None


def test_numbers_before_first_or_after_last_received_are_not_counted_missing():
    frames = [frame("A", 0, seq=7), frame("B", 600, seq=8)]
    assert run(frames).gaps == []


def test_sequences_are_tracked_per_drone():
    frames = [
        frame("A", 0, seq=1, drone="D1"),
        frame("B", 100, seq=1, drone="D2"),
        frame("C", 200, seq=2, drone="D1"),
        frame("D", 300, seq=2, drone="D2"),
    ]
    assert run(frames).gaps == []


def test_frames_without_sequence_never_imply_missing_numbers():
    assert run([frame("A", 0), frame("B", 600)]).gaps == []


def test_quarantined_frame_sequence_is_not_reported_missing():
    frames = [
        frame("A", 0, seq=1),
        frame("B", 100, seq=2, desc="x"),
        frame("B", 100, seq=2, desc="y"),  # conflict
        frame("C", 200, seq=3),
    ]
    r = run(frames)
    assert r.gaps == [] and len(r.conflicts) == 1


def test_gap_time_bounds_use_trusted_received_frames_only():
    # conflicting copy of the middle frame must not shorten the zone gap
    frames = [
        frame("A", 0, zone="warehouse"),
        frame("M", 1000, zone="warehouse", desc="x"),
        frame("M", 1000, zone="warehouse", desc="y"),
        frame("B", 2000, zone="warehouse"),
    ]
    (g,) = run(frames).gaps
    assert (g.after_frame_id, g.before_frame_id) == ("A", "B")
    assert g.gap.end_time.strftime("%H:%M:%S") == ts(2000)[11:19]
