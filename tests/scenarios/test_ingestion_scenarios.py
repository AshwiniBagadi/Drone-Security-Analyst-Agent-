"""Run the ingestion pipeline on the three scenarios and compare with ground truth."""

import json

import pytest

from aeris.config import load_config
from aeris.datasets.loader import load_ground_truth, load_raw_scenario
from aeris.ingestion import LinkMethod, ingest, ingest_raw
from tests.conftest import ROOT, SCENARIOS

CONFIG = load_config(ROOT / "config" / "property.json")


def _run(name, data_dir):
    raw = load_raw_scenario(data_dir / "raw" / f"{name}.json")
    truth = load_ground_truth(data_dir / "annotations" / f"{name}.json")
    return raw, truth, ingest(raw.frames, raw.telemetry, CONFIG, raw.rejected)


@pytest.mark.parametrize("name", SCENARIOS)
def test_gaps_match_ground_truth(name, data_dir):
    _, truth, report = _run(name, data_dir)

    def key(t):
        return (t[1], t[2], str(t[0]))

    actual = sorted(
        (
            (g.gap.zone, g.gap.start_time, g.gap.end_time, g.gap.reason, g.after_frame_id)
            + (g.before_frame_id, tuple(g.gap.missing_sequences))
            for g in report.gaps
        ),
        key=key,
    )
    expected = sorted(
        (
            (g.zone, g.start_time, g.end_time, g.reason, g.after_frame_id)
            + (g.before_frame_id, tuple(g.missing_sequences))
            for g in truth.expected_gaps
        ),
        key=key,
    )
    assert actual == expected


@pytest.mark.parametrize("name", SCENARIOS)
def test_ingestion_issues_match_ground_truth(name, data_dir):
    _, truth, report = _run(name, data_dir)
    exp = truth.ingestion_issues
    assert sorted(d.record_id for d in report.duplicates if d.record_type == "frame") == sorted(
        exp.duplicate_frame_ids
    )
    assert sorted(r.record_id for r in report.late_records if r.record_type == "frame") == sorted(
        exp.out_of_order_frame_ids
    )
    missing = sorted(n for g in report.gaps for n in g.gap.missing_sequences)
    assert missing == sorted(exp.missing_sequence_numbers)
    assert sorted(r.record_id for r in report.rejected_telemetry) == sorted(
        exp.rejected_telemetry_ids
    )
    unlinked = {link.frame_id for link in report.telemetry_links if link.method is LinkMethod.NONE}
    # frames with no ref have no candidate within tolerance; frames with a bad ref are unlinked.
    assert unlinked == set(exp.frames_without_telemetry_ref) | set(
        exp.frames_with_unusable_telemetry_ref
    )


@pytest.mark.parametrize("name", SCENARIOS)
def test_no_conflicts_and_no_rejected_frames_in_scenarios(name, data_dir):
    _, _, report = _run(name, data_dir)
    assert report.conflicts == []
    assert report.rejected_frames == []


@pytest.mark.parametrize("name", SCENARIOS)
def test_every_unique_frame_is_ordered_exactly_once(name, data_dir):
    raw, _, report = _run(name, data_dir)
    ids = report.frame_ids()
    assert len(ids) == len(set(ids)) == len({f.frame_id for f in raw.frames})
    times = [i.frame.timestamp for i in report.ordered_frames]
    assert times == sorted(times)
    assert len(report.telemetry_links) == len(ids)


def test_scenario_a_and_b_are_clean(data_dir):
    for name in ("scenario_a_normal", "scenario_b_security"):
        _, _, report = _run(name, data_dir)
        assert report.issues == []
        assert report.gaps == []
        assert report.summary.telemetry_unlinked == 0
        assert all(link.method is LinkMethod.REFERENCE for link in report.telemetry_links)


def test_scenario_c_details(data_dir):
    raw, _, report = _run("scenario_c_edge_cases", data_dir)
    s = report.summary
    assert (s.frames_received, s.frames_accepted, s.frame_duplicates) == (13, 12, 1)
    assert s.frames_out_of_order == 1 and s.zone_gaps == 1 and s.sequence_gaps == 1
    dup = report.duplicates[0]
    assert dup.record_id == "C-F005" and len(dup.duplicate_arrival_indexes) == 1
    # arrival order is preserved as evidence: the late frame sits after its successors on arrival
    late = next(r for r in report.late_records if r.record_id == "C-F009")
    assert late.lateness_s > 0
    by_id = {i.frame.frame_id: i for i in report.ordered_frames}
    assert by_id["C-F009"].out_of_order and not by_id["C-F004"].out_of_order
    # telemetry reasons
    reasons = {
        link.frame_id: link.reason.value
        for link in report.telemetry_links
        if link.method is LinkMethod.NONE
    }
    assert reasons == {
        "C-F007": "no_reference_no_candidate",
        "C-F008": "reference_rejected",
        "C-F011": "reference_missing",
    }


def test_scenario_c_empty_frames_are_not_gaps(data_dir):
    """The warehouse frames at both ends of the gap are 'empty' frames; only silence is a gap."""
    _, _, report = _run("scenario_c_edge_cases", data_dir)
    assert [g.gap.zone.value for g in report.gaps if g.gap.zone] == ["warehouse"]
    assert all(c.frame_count > 0 for c in report.zone_coverage)


@pytest.mark.parametrize("name", SCENARIOS)
def test_loader_and_raw_paths_agree_and_files_untouched(name, data_dir):
    path = data_dir / "raw" / f"{name}.json"
    before = path.read_bytes()
    doc = json.loads(before)
    via_raw = ingest_raw(doc["frames"], doc["telemetry"], CONFIG)
    raw, _, via_models = _run(name, data_dir)
    assert via_raw == via_models
    assert path.read_bytes() == before


@pytest.mark.parametrize("name", SCENARIOS)
def test_repeated_and_reversed_processing_is_deterministic(name, data_dir):
    raw, _, first = _run(name, data_dir)
    assert ingest(raw.frames, raw.telemetry, CONFIG, raw.rejected) == first
    rev = ingest(raw.frames[::-1], raw.telemetry[::-1], CONFIG, raw.rejected)
    assert rev.frame_ids() == first.frame_ids()
    assert [g.gap.gap_id for g in rev.gaps] == [g.gap.gap_id for g in first.gaps]
    assert [(link.frame_id, link.telemetry_id) for link in rev.telemetry_links] == [
        (link.frame_id, link.telemetry_id) for link in first.telemetry_links
    ]
