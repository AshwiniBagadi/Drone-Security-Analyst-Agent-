"""Reference definitions of the time-based rules, used ONLY by tests.

These small pure functions are an executable specification of the semantics the future gap
detector and alert engine must reproduce. They live under ``tests/`` on purpose: the product
code does not implement these rules yet. They are used to (a) pin the boundary behaviour with
tests and (b) prove the hand-written scenario annotations obey the same rules.
When the real implementations exist they should be run against the same cases.
"""

from datetime import datetime

from aeris.config import RestrictedZoneRule
from aeris.models import ObjectType, Zone


def spacings_s(times: list[datetime]) -> list[float]:
    ordered = sorted(set(times))  # repeated identical timestamps add no information
    return [(b - a).total_seconds() for a, b in zip(ordered, ordered[1:], strict=False)]


def span_timing(times: list[datetime], max_spacing_s: int) -> str:
    """'sampled_span' if every consecutive sighting is within tolerance, else 'estimated_span'."""
    return (
        "sampled_span"
        if all(gap <= max_spacing_s for gap in spacings_s(times))
        else "estimated_span"
    )


def loitering_triggers(times: list[datetime], threshold_s: int, max_spacing_s: int) -> list[int]:
    """Indices (into the sorted, de-duplicated times) at which a loitering alert fires.

    A *run* is a chain of sightings each no more than ``max_spacing_s`` after the previous one.
    Duration is measured first->current sighting inside the run (never extrapolated). A run fires
    once, at the first sighting whose duration is >= ``threshold_s`` (inclusive). Sightings that are
    too sparse to prove continuous presence start a new run, so they can never fire by themselves.
    """
    ordered = sorted(set(times))
    triggers: list[int] = []
    run_start = fired = None
    for i, t in enumerate(ordered):
        if run_start is None or (t - ordered[i - 1]).total_seconds() > max_spacing_s:
            run_start, fired = t, False
        if not fired and (t - run_start).total_seconds() >= threshold_s:
            triggers.append(i)
            fired = True
    return triggers


def zone_gaps(
    times: list[datetime], interval_s: int, grace_s: int
) -> list[tuple[datetime, datetime]]:
    """Consecutive frames in one zone further apart than interval + grace (strictly greater)."""
    ordered = sorted(set(times))
    limit = interval_s + grace_s
    return [
        (a, b)
        for a, b in zip(ordered, ordered[1:], strict=False)
        if (b - a).total_seconds() > limit
    ]


def missing_sequences(sequences: list[int]) -> list[int]:
    seen = set(sequences)
    return sorted(set(range(min(seen), max(seen) + 1)) - seen)


def restricted_zone_applies(
    rule: RestrictedZoneRule, zone: Zone, object_type: ObjectType, confidence: float | None
) -> bool:
    """Definitive restricted-zone alert? Unscored (None) confidence is not treated as uncertain."""
    if zone not in rule.zones or object_type not in rule.object_types:
        return False
    return confidence is None or confidence >= rule.min_confidence
