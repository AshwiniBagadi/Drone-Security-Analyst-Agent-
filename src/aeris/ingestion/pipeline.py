"""Ingestion entry points: raw scenario input -> ``IngestionReport``.

Pure and deterministic: no clock, no randomness, no I/O, inputs never modified. The same set of
records yields the same ordered frames, gaps and links regardless of arrival order; only the
recorded arrival positions (and therefore the lateness evidence) depend on arrival order.
"""

from collections.abc import Iterable, Sequence

from aeris.config import PropertyConfig
from aeris.ingestion.frames import process_frames
from aeris.ingestion.gaps import detect_sequence_gaps, detect_zone_gaps, zone_coverage
from aeris.ingestion.models import (
    IngestionParameters,
    IngestionReport,
    IngestionSummary,
    LinkMethod,
)
from aeris.ingestion.telemetry import link_telemetry, process_telemetry
from aeris.ingestion.validation import RejectedRecord, parse_frames, parse_telemetry
from aeris.models.frame import Frame
from aeris.models.telemetry import TelemetrySample


def ingest_raw(
    raw_frames: Iterable[object], raw_telemetry: Iterable[object], config: PropertyConfig
) -> IngestionReport:
    """Validate untrusted records (dicts), then ingest. Rejects are reported, never raised."""
    frames, bad_frames = parse_frames(raw_frames)
    telemetry, bad_telemetry = parse_telemetry(raw_telemetry)
    return _run(frames, telemetry, bad_frames, bad_telemetry, config)


def ingest(
    frames: Sequence[Frame],
    telemetry: Sequence[TelemetrySample],
    config: PropertyConfig,
    rejected: Sequence[RejectedRecord] = (),
) -> IngestionReport:
    """Ingest already-validated models. ``rejected`` carries rejects found earlier (e.g. loader).

    ``arrival_index`` is the position within the sequence passed in.
    """
    return _run(
        list(enumerate(frames)),
        list(enumerate(telemetry)),
        [r for r in rejected if r.record_type == "frame"],
        [r for r in rejected if r.record_type == "telemetry"],
        config,
    )


def _run(frame_items, telemetry_items, bad_frames, bad_telemetry, config: PropertyConfig):
    rules = config.monitoring
    settings = config.ingestion

    fstage = process_frames(frame_items, bad_frames)
    tstage = process_telemetry(telemetry_items, bad_telemetry)
    ordered_frames = [item.frame for item in fstage.ordered]

    links, link_issues = link_telemetry(
        ordered_frames, tstage, settings.telemetry_match_tolerance_s
    )

    quarantined_sequences: dict[str, set[int]] = {}
    for c in fstage.conflicts:
        for v in c.versions:
            seq, drone = v.content.get("sequence"), v.content.get("drone_id")
            if isinstance(seq, int) and isinstance(drone, str):
                quarantined_sequences.setdefault(drone, set()).add(seq)

    zone_gaps = detect_zone_gaps(ordered_frames, rules.gap_limit_s)
    seq_gaps, seq_issues = detect_sequence_gaps(ordered_frames, quarantined_sequences)
    gaps = sorted(
        [*zone_gaps, *seq_gaps],
        key=lambda g: (g.gap.start_time, g.gap.end_time, g.gap.gap_id),
    )
    coverage, coverage_issues = zone_coverage(ordered_frames)

    issues = [
        *fstage.issues,
        *tstage.issues,
        *link_issues,
        *seq_issues,
        *coverage_issues,
    ]
    summary = IngestionSummary(
        frames_received=len(frame_items),
        frames_rejected=len(bad_frames),
        frames_accepted=len(fstage.ordered),
        frame_duplicates=sum(len(d.duplicate_arrival_indexes) for d in fstage.duplicates),
        frame_conflicts=len(fstage.conflicts),
        frames_out_of_order=len(fstage.late),
        telemetry_received=len(telemetry_items),
        telemetry_rejected=len(bad_telemetry),
        telemetry_accepted=len(tstage.samples),
        telemetry_links=sum(1 for link in links if link.method is not LinkMethod.NONE),
        telemetry_unlinked=sum(1 for link in links if link.method is LinkMethod.NONE),
        zone_gaps=len(zone_gaps),
        sequence_gaps=len(seq_gaps),
        issues=len(issues),
    )
    return IngestionReport(
        parameters=IngestionParameters(
            expected_frame_interval_s=rules.expected_frame_interval_s,
            gap_grace_period_s=rules.gap_grace_period_s,
            gap_limit_s=rules.gap_limit_s,
            telemetry_match_tolerance_s=settings.telemetry_match_tolerance_s,
        ),
        summary=summary,
        ordered_frames=fstage.ordered,
        duplicates=[*fstage.duplicates, *tstage.duplicates],
        conflicts=[*fstage.conflicts, *tstage.conflicts],
        late_records=[*fstage.late, *tstage.late],
        rejected_frames=list(bad_frames),
        rejected_telemetry=list(bad_telemetry),
        telemetry=tstage.samples,
        telemetry_links=links,
        gaps=gaps,
        zone_coverage=coverage,
        issues=issues,
    )
