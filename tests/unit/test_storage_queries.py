"""Phase 8: historical queries (time, zone, type, entity, alerts, gaps, location, vehicles)."""

from datetime import timedelta

import pytest

from aeris.alerts import AlertStatus, acknowledge
from aeris.models.alert import AlertSeverity
from aeris.models.common import ObjectType, Zone
from aeris.models.event import EventType
from aeris.models.observation import ObservationKind
from aeris.storage.queries import local_day_bounds
from tests.unit.ingestion_builders import T0
from tests.unit.storage_builders import (
    BLUE,
    EMPTY,
    WALK,
    ambiguous_frames,
    entry_frames,
    f,
    saved,
)


def ids(rows, attr="observation_id"):
    return [getattr(r.item, attr) for r in rows]


MIXED = [
    f("G1", 0, "garage", BLUE),
    f("W0", 60, "warehouse", EMPTY),
    f("W1", 120, "warehouse", WALK),
    f("P1", 600, "parking_lot", "A white van is parked."),
    f("P2", 1200, "parking_lot", EMPTY),
]


def test_time_range_filters_are_inclusive_and_timezone_agnostic():
    _, q, _ = saved(MIXED)
    got = q.search_observations(start=T0 + timedelta(seconds=60), end=T0 + timedelta(seconds=600))
    assert ids(got) == ["OBS-W0-01", "OBS-W1-01", "OBS-P1-01"]
    from datetime import timezone

    ist = timezone(timedelta(hours=5, minutes=30))
    same = q.search_observations(
        start=(T0 + timedelta(seconds=60)).astimezone(ist), end=(T0 + timedelta(seconds=600))
    )
    assert ids(same) == ids(got)
    assert [x.item.frame.frame_id for x in q.search_frames(end=T0 + timedelta(seconds=60))] == [
        "G1",
        "W0",
    ]


def test_zone_object_kind_entity_and_frame_filters():
    _, q, p = saved(MIXED)
    assert ids(q.search_observations(zone=Zone.WAREHOUSE)) == ["OBS-W0-01", "OBS-W1-01"]
    assert ids(q.search_observations(object_type=ObjectType.VAN)) == ["OBS-P1-01"]
    assert ids(q.search_observations(kind=ObservationKind.EMPTY)) == ["OBS-W0-01", "OBS-P2-01"]
    assert ids(q.search_observations(frame_id="G1")) == ["OBS-G1-01"]
    suv = next(o for o in p.reasoning.observations if o.observation_id == "OBS-G1-01")
    assert suv.entity_id
    assert ids(q.search_observations(entity_id=suv.entity_id)) == ["OBS-G1-01"]
    assert q.search_observations(zone=Zone.MAIN_GATE) == []
    assert ids(q.search_observations(zone=Zone.PARKING_LOT, kind=ObservationKind.EMPTY)) == [
        "OBS-P2-01"
    ]


def test_events_by_type_zone_entity_and_overlap():
    _, q, p = saved(entry_frames() + [f("W2", 90, "warehouse", WALK)])
    kinds = {e.item.type for e in q.get_events()}
    assert EventType.ZONE_ENTRY in kinds
    entry = q.get_events(event_type=EventType.ZONE_ENTRY, zone=Zone.WAREHOUSE)
    assert len(entry) == 1 and entry[0].item.entity_ids
    ent = entry[0].item.entity_ids[0]
    assert all(ent in e.item.entity_ids for e in q.get_events(entity_id=ent))
    assert q.get_events(zone=Zone.GARAGE) == []
    dwell = [e for e in p.reasoning.events if e.type is EventType.DWELL][0]
    inside = q.get_events(start=dwell.start_time, end=dwell.start_time)
    assert dwell.event_id in ids(inside, "event_id")  # overlap, not containment


def test_vehicle_history_groups_by_hypothesis_and_keeps_ambiguity_separate():
    _, q, p = saved(ambiguous_frames())
    h = q.get_vehicle_history(color="blue", object_type=ObjectType.SUV)
    assert [t.entity.entity_id for t in h.tracks] == ["ENT-001", "ENT-002"]  # NOT merged
    assert all(len(t.observations) == 1 for t in h.tracks)
    (loose,) = h.unassociated
    assert loose.association_outcome == "ambiguous"
    assert loose.compatible_entity_ids == ["ENT-001", "ENT-002"]
    assert loose.observation.entity_id is None and "not claimed" in h.note
    last = max(h.tracks, key=lambda t: t.last_seen)
    assert last.entity.entity_id in {"ENT-001", "ENT-002"}
    assert q.get_vehicle_history(color="green").tracks == []
    assert q.get_vehicle_history(object_type=ObjectType.PERSON).tracks == []  # vehicles only
    assert p.reasoning.entities  # the entities themselves exist unmerged


def test_vehicle_history_for_one_vehicle_over_time():
    frames = [
        f("G1", 0, "garage", BLUE),
        f("G2", 120, "garage", BLUE),
        f("E", 240, "garage", EMPTY),
    ]
    _, q, _ = saved(frames)
    (track,) = q.get_vehicle_history(color="BLUE").tracks  # attribute match ignores case
    assert [o.observation_id for o in track.observations] == ["OBS-G1-01", "OBS-G2-01"]
    assert track.last_seen - track.first_seen == timedelta(seconds=120)


def test_alert_filters_by_status_severity_rule_zone_review_and_time():
    db, q, _ = saved(entry_frames())
    (rec,) = [r.item for r in q.get_alerts()]
    assert ids(q.get_alerts(severity=AlertSeverity.HIGH), "alert") == [rec.alert]
    assert q.get_alerts(severity=AlertSeverity.LOW) == []
    assert len(q.get_alerts(status=AlertStatus.NEW)) == 1
    db.update_alert("r1", acknowledge(rec, T0 + timedelta(hours=1)))
    assert q.get_alerts(status=AlertStatus.NEW) == []
    assert len(q.get_alerts(status=AlertStatus.ACKNOWLEDGED)) == 1
    assert len(q.get_alerts(rule_id="restricted_zone_entry", zone=Zone.WAREHOUSE)) == 1
    assert q.get_alerts(rule_id="loitering") == []
    assert q.get_alerts(requires_manual_review=True) == []
    assert q.get_alerts(start=rec.alert.timestamp + timedelta(seconds=1)) == []


def test_review_required_alerts_are_found_and_presence_is_distinct_from_entry():
    _, q, _ = saved(ambiguous_frames())
    (alert,) = [r.item for r in q.get_alerts(requires_manual_review=True)]
    assert alert.alert.severity is AlertSeverity.MEDIUM and not alert.identity_confirmed
    _, q2, _ = saved([f("W1", 0, "warehouse", WALK)])
    assert [r.item.alert.rule_id for r in q2.get_alerts()] == ["restricted_zone_presence"]


def test_alert_evidence_resolves_every_reference():
    _, q, p = saved(entry_frames())
    ev = q.get_alert_evidence("r1", p.alerts.alerts[0].alert.alert_id)
    assert ev is not None
    assert [fr.frame.frame_id for fr in ev.frames] == ["E0", "W1"]
    assert [o.observation_id for o in ev.observations] == ["OBS-E0-01", "OBS-W1-01"]
    assert ev.events and ev.event_evidence and ev.entities and ev.restricted_zone_finding
    assert ev.restricted_zone_finding.entry_established and ev.loitering_finding is None
    assert q.get_alert_evidence("r1", "NOPE") is None and q.get_alert_evidence("x", "A") is None


def test_ambiguous_alert_evidence_keeps_hypotheses_unmerged():
    _, q, p = saved(ambiguous_frames())
    ev = q.get_alert_evidence("r1", p.alerts.alerts[0].alert.alert_id)
    assert ev.entities == []  # no invented identity
    assert [e.entity_id for e in ev.compatible_entities] == ["ENT-001", "ENT-002"]
    assert ev.events[0].type is EventType.ZONE_PRESENCE
    assert ev.restricted_zone_finding.identity_ambiguous


GAPPED = [
    f("W0", 0, "warehouse", EMPTY),
    f("W1", 600, "warehouse", EMPTY),
    f("W2", 3600, "warehouse", EMPTY),  # 3000 s of silence: a gap, not an empty period
    f("G1", 100, "garage", BLUE),
]


def test_monitoring_gaps_are_returned_and_never_read_as_empty():
    _, q, _ = saved(GAPPED)
    gaps = q.get_monitoring_gaps(zone=Zone.WAREHOUSE)
    assert len(gaps) == 1 and gaps[0].item.gap.zone is Zone.WAREHOUSE
    assert q.get_monitoring_gaps(zone=Zone.GARAGE, include_drone_wide=False) == []
    assert q.get_monitoring_gaps(start=T0 + timedelta(seconds=4000)) == []
    inside = q.get_location_status(Zone.WAREHOUSE, T0 + timedelta(seconds=2000))[0]
    assert inside.state.kind.value == "monitoring_gap" and not inside.confirmed_empty
    sampled = q.get_location_status(Zone.WAREHOUSE, T0 + timedelta(seconds=600))[0]
    assert sampled.confirmed_empty and sampled.state.kind.value == "observed_empty"
    between = q.get_location_status(Zone.WAREHOUSE, T0 + timedelta(seconds=300))[0]
    assert between.confirmed_empty and between.state.kind.value == "empty_between_samples"


def test_location_status_never_treats_missing_data_as_empty():
    _, q, _ = saved(GAPPED)
    after = q.get_location_status(Zone.WAREHOUSE, T0 + timedelta(seconds=9000))[0]
    assert after.state.kind.value == "unknown" and not after.confirmed_empty
    never = q.get_location_status(Zone.MAIN_GATE, T0 + timedelta(seconds=100))
    assert all(not s.confirmed_empty for s in never)  # no timeline rows or never observed
    busy = q.get_location_status(Zone.GARAGE, T0 + timedelta(seconds=100))[0]
    assert busy.state.kind.value == "objects_observed" and not busy.confirmed_empty


def test_local_day_bounds_use_the_property_timezone():
    from datetime import date

    start, end = local_day_bounds(date(2025, 1, 18), "Asia/Kolkata")
    assert start.isoformat() == "2025-01-18T00:00:00+05:30"
    assert (end - start) == timedelta(days=1) - timedelta(microseconds=1)
    _, q, _ = saved(MIXED)
    assert len(q.search_observations(start=start, end=end)) == 5  # all of T0's local day
    prev = local_day_bounds(date(2025, 1, 17), "Asia/Kolkata")
    assert q.search_observations(start=prev[0], end=prev[1]) == []


def test_results_are_deterministically_ordered_and_limited():
    _, q, _ = saved(MIXED)
    first = ids(q.search_observations())
    assert first == ids(q.search_observations())
    assert first == sorted(
        first,
        key=lambda i: next(
            o.item.timestamp for o in q.search_observations() if o.item.observation_id == i
        ),
    )
    assert len(q.search_observations(limit=2)) == 2


def test_run_scoping_separates_runs_with_identical_ids():
    db, q, p = saved(entry_frames(), run_id="a")
    db.save_run("b", p.ingestion, p.reasoning, p.alerts)
    assert len(q.get_alerts()) == 2 and len(q.get_alerts(run_id="a")) == 1
    assert {r.run_id for r in q.get_alerts()} == {"a", "b"}


@pytest.mark.parametrize("zone", list(Zone))
def test_every_zone_can_be_queried_on_an_empty_database(zone):
    from aeris.storage import AerisDatabase, HistoryQueries

    q = HistoryQueries(AerisDatabase().conn)
    assert q.search_observations(zone=zone) == [] and q.get_location_status(zone, T0) == []


def test_drone_wide_gaps_are_kept_for_a_zone_query_but_can_be_excluded():
    frames = [
        f("G1", 0, "garage", BLUE, seq=1),
        f("W1", 60, "warehouse", EMPTY, seq=2),
        f("G2", 120, "garage", BLUE, seq=5),  # sequence 3 and 4 never arrived
        f("G3", 3000, "garage", BLUE, seq=6),  # and the garage went quiet for too long
    ]
    _, q, p = saved(frames)
    (wide,) = [g for g in p.ingestion.gaps if g.gap.zone is None]
    assert wide.gap.missing_sequences == [3, 4]
    with_wide = q.get_monitoring_gaps(zone=Zone.WAREHOUSE)
    assert [g.item.gap.gap_id for g in with_wide] == [wide.gap.gap_id]  # zone unknown: kept
    assert q.get_monitoring_gaps(zone=Zone.WAREHOUSE, include_drone_wide=False) == []
    assert len(q.get_monitoring_gaps()) == 2  # drone-wide + the garage's own gap
    only_zone = q.get_monitoring_gaps(include_drone_wide=False)
    assert [g.item.gap.zone for g in only_zone] == [Zone.GARAGE]
    assert with_wide[0].item.gap.zone is None  # never assigned to a zone it was not shown for
