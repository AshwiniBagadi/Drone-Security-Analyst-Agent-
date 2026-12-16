"""The state of a zone at the playback reference time, from the stored timelines.

One rule is added on top of ``ZoneTimeline.state_at``: in playback a later sample must never make
a zone look better. "Empty between samples" needs the closing sample, which lies in the future at
the reference time, so it is reported as unknown. A monitoring gap stays a gap (it claims only
that data is missing). Shared by the Overview and Monitoring pages so they cannot disagree.
"""

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime

from aeris.models.common import Zone
from aeris.reasoning.models import ZoneSample, ZoneStateKind, ZoneTimeline


@dataclass(frozen=True)
class ZoneState:
    kind: ZoneStateKind | None  # None: no timeline in scope
    last_sample: ZoneSample | None  # latest sample at or before the reference time
    run_id: str | None


def zone_state(
    zone: Zone, timelines: Sequence[tuple[str, ZoneTimeline]], reference: datetime | None
) -> ZoneState:
    """``timelines`` are ``(run_id, timeline)`` pairs; the run with the latest sample answers."""
    mine = [(run, tl) for run, tl in timelines if tl.zone is zone]
    if not mine:
        return ZoneState(None, None, None)
    seen = [
        (s, run, tl)
        for run, tl in mine
        for s in tl.samples
        if reference is None or s.timestamp <= reference
    ]
    if not seen:
        never = all(tl.never_observed for _, tl in mine)
        kind = ZoneStateKind.NEVER_OBSERVED if never else ZoneStateKind.UNKNOWN
        return ZoneState(kind, None, None)
    sample, run, timeline = max(seen, key=lambda x: (x[0].timestamp, x[1]))
    kind = timeline.state_at(reference if reference is not None else sample.timestamp).kind
    if kind is ZoneStateKind.EMPTY_BETWEEN_SAMPLES:
        kind = ZoneStateKind.UNKNOWN
    return ZoneState(kind, sample, run)
