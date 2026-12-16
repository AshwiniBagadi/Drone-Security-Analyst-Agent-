"""Read-only view model of the Security Overview.

Everything comes from ``HistoryQueries`` and the repositories, restricted to the selected runs.
Counting and ordering happen here; detection, reasoning and alert rules do not.

Playback: with a reference time T, records are those whose evidence is complete at or before T
(gaps: those that had started by T). This is a retrospective view of stored analysis, not a
re-run of the pipeline at T, and alert status is the current operator status.
"""

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime

from aeris.alerts.models import AlertRecord, AlertStatus
from aeris.app.zone_state import zone_state
from aeris.ingestion.models import DetectedGap
from aeris.models.alert import AlertSeverity
from aeris.models.common import Zone
from aeris.models.event import Event
from aeris.reasoning.models import CandidateEvent, SampleState, ZoneStateKind
from aeris.storage import AerisDatabase, HistoryQueries, InRun


@dataclass(frozen=True)
class ZoneSummary:
    zone: Zone
    frames: int
    objects_samples: int
    empty_samples: int  # explicit empty observations only
    unclear_samples: int  # uncertain or inconclusive
    zone_gaps: int
    open_alerts: int
    last_sample_at: datetime | None
    last_sample_state: SampleState | None
    last_sample_run: str | None
    state_at_reference: ZoneStateKind | None  # None: the zone has no timeline in scope


@dataclass(frozen=True)
class OverviewView:
    run_ids: tuple[str, ...]
    reference_time: datetime | None
    frame_count: int
    alerts: list[InRun[AlertRecord]]  # newest first
    status_counts: dict[AlertStatus, int]
    severity_counts: dict[AlertSeverity, int]
    events: list[InRun[Event]]  # confirmed only, newest first
    candidates: list[InRun[CandidateEvent]]  # never mixed with events
    gaps: list[InRun[DetectedGap]]
    zones: list[ZoneSummary]

    @property
    def total_alerts(self) -> int:
        return len(self.alerts)

    @property
    def active_alerts(self) -> int:
        return self.status_counts[AlertStatus.NEW] + self.status_counts[AlertStatus.ACKNOWLEDGED]


def playback_times(db: AerisDatabase, run_ids: Sequence[str]) -> list[datetime]:
    """The distinct frame timestamps in scope: the instants the playback can stop at."""
    q = HistoryQueries(db.conn)
    return sorted({r.item.frame.timestamp for run in run_ids for r in q.search_frames(run_id=run)})


def observed_types(db: AerisDatabase, run_ids: Sequence[str]) -> dict[tuple[str, str], str]:
    """``(run_id, observation_id) -> stored object type``, for wording only."""
    q = HistoryQueries(db.conn)
    return {
        (run, o.item.observation_id): o.item.object_type
        for run in run_ids
        for o in q.search_observations(run_id=run)
        if o.item.object_type
    }


def build_overview(
    db: AerisDatabase, run_ids: Sequence[str], reference_time: datetime | None = None
) -> OverviewView:
    q = HistoryQueries(db.conn)
    t = reference_time

    def seen(moment: datetime) -> bool:
        return t is None or moment <= t

    frames = [r for run in run_ids for r in q.search_frames(run_id=run, end=t)]
    alerts = [r for run in run_ids for r in q.get_alerts(run_id=run, end=t)]
    events = [r for run in run_ids for r in q.get_events(run_id=run) if seen(r.item.end_time)]
    candidates = [
        r for run in run_ids for r in q.get_candidate_events(run_id=run) if seen(r.item.end_time)
    ]
    gaps = [
        r
        for run in run_ids
        for r in q.get_monitoring_gaps(run_id=run)
        if seen(r.item.gap.start_time)
    ]
    alerts.sort(
        key=lambda r: (r.item.alert.timestamp, r.run_id, r.item.alert.alert_id), reverse=True
    )
    events.sort(key=lambda r: (r.item.end_time, r.run_id, r.item.event_id), reverse=True)
    candidates.sort(key=lambda r: (r.item.end_time, r.run_id), reverse=True)
    gaps.sort(key=lambda r: (r.item.gap.start_time, r.run_id), reverse=True)

    timelines = [(run, tl) for run in run_ids for tl in db.reasoning.timelines(run)]
    return OverviewView(
        run_ids=tuple(run_ids),
        reference_time=t,
        frame_count=len(frames),
        alerts=alerts,
        status_counts={s: sum(r.item.status is s for r in alerts) for s in AlertStatus},
        severity_counts={s: sum(r.item.alert.severity is s for r in alerts) for s in AlertSeverity},
        events=events,
        candidates=candidates,
        gaps=gaps,
        zones=[_zone_summary(zone, timelines, frames, gaps, alerts, t) for zone in Zone],
    )


def _zone_summary(zone, timelines, frames, gaps, alerts, t: datetime | None) -> ZoneSummary:
    mine = [(run, tl) for run, tl in timelines if tl.zone is zone]
    states = [s.state for _, tl in mine for s in tl.samples if t is None or s.timestamp <= t]
    state = zone_state(zone, timelines, t)
    last = state.last_sample

    return ZoneSummary(
        zone=zone,
        frames=sum(f.item.frame.zone is zone for f in frames),
        objects_samples=states.count(SampleState.OBJECTS_OBSERVED),
        empty_samples=states.count(SampleState.OBSERVED_EMPTY),
        unclear_samples=states.count(SampleState.UNCERTAIN)
        + states.count(SampleState.INCONCLUSIVE),
        zone_gaps=sum(g.item.gap.zone is zone for g in gaps),
        open_alerts=sum(
            a.item.alert.zone is zone and a.item.status is not AlertStatus.RESOLVED for a in alerts
        ),
        last_sample_at=None if last is None else last.timestamp,
        last_sample_state=None if last is None else last.state,
        last_sample_run=state.run_id,
        state_at_reference=state.kind,
    )
