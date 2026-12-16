"""Plain-language wording shared by every screen. Presentation only: it renames stored values and
composes sentences from stored fields; it decides nothing about security.

The claims stay as narrow as the records: only a ``restricted_zone_entry`` alert says "entered".
"""

from aeris.alerts.models import AlertStatus
from aeris.models.alert import AlertSeverity
from aeris.models.observation import Observation, ObservationKind

SEVERITY_TONE = {
    AlertSeverity.HIGH: "red",
    AlertSeverity.MEDIUM: "amber",
    AlertSeverity.LOW: "blue",
}
STATUS_TONE = {
    AlertStatus.NEW: "yellow",
    AlertStatus.ACKNOWLEDGED: "blue",
    AlertStatus.RESOLVED: "green",
}
STATUS_LABEL = {
    AlertStatus.NEW: "New",
    AlertStatus.ACKNOWLEDGED: "Acknowledged",
    AlertStatus.RESOLVED: "Resolved",
}
RULE_LABEL = {
    "loitering": "Loitering",
    "restricted_zone_entry": "Restricted zone: entry",
    "restricted_zone_presence": "Restricted zone: presence only",
}
EVENT_LABEL = {
    "zone_entry": "First seen in zone",
    "zone_exit": "Exit confirmed",
    "dwell": "Stayed in view",
    "zone_empty_period": "Recorded empty",
    "zone_presence": "Seen, identity unclear",
}
# Wording keeps the four states apart: seen, explicitly empty, unclear, not monitored/unknown.
STATE = {
    "objects_observed": ("Activity detected", "blue", "object"),
    "observed_empty": ("Confirmed empty sample", "green", "empty"),
    "empty_between_samples": ("Empty between samples", "green", "empty"),
    "uncertain": ("Uncertain sighting", "amber", "uncertain"),
    "inconclusive": ("Unclear sample", "amber", "inconclusive"),
    "monitoring_gap": ("Monitoring gap", "red", "gap"),
    "unknown": ("Unknown", "muted", "unknown"),
    "never_observed": ("Never observed", "muted", "unknown"),
}
NO_DATA = ("No data in scope", "muted", "unknown")
UNCONFIRMED = "Unconfirmed — not a confirmed event"


def name(value: str) -> str:
    return value.replace("_", " ").title()


def scenario(run_id: str) -> str:
    parts = run_id.split("_")
    return f"Scenario {parts[1].upper()}" if len(parts) > 1 else run_id


def describe(o: Observation) -> str:
    """Stated type and attributes only; nothing is filled in."""
    if o.kind is ObservationKind.EMPTY:
        return "nothing: the sample states the zone is empty"
    a = o.attributes
    words = [v for v in (a.color, a.make, a.model, o.object_type) if v]
    text = " ".join(str(w) for w in words) or "unspecified object"
    extras = [f"plate {a.plate}" if a.plate else None, o.action and f"action: {o.action}"]
    if o.confidence is not None:
        extras.append(f"confidence {o.confidence:.2f}")
    return ", ".join([text, *[e for e in extras if e]])


def subject(object_type: str | None) -> str:
    return "An unidentified object" if not object_type else f"A {object_type.replace('_', ' ')}"


def headline(rule_id: str, zone: str | None, object_type: str | None) -> str:
    who = subject(object_type)
    where = name(zone) if zone else "an unspecified zone"
    if rule_id == "loitering":
        return f"{who} stayed too long at the {where}"
    if rule_id == "restricted_zone_entry":
        return f"{who} entered the restricted {where}"
    if rule_id == "restricted_zone_presence":
        return f"{who} was seen inside the restricted {where}"
    return f"{name(rule_id)} at the {where}"


def duration(seconds: float) -> str:
    minutes, rest = divmod(int(round(seconds)), 60)
    parts = []
    if minutes:
        parts.append(f"{minutes} minute{'s' if minutes != 1 else ''}")
    if rest or not minutes:
        parts.append(f"{rest} seconds")
    return " ".join(parts)


def event_title(event_type: str, zone: str, who: str | None = None) -> str:
    """A sentence about one confirmed event. ``who``: the object type seen, if stored."""
    where = name(zone)
    thing = who.replace("_", " ").capitalize() if who else "Something"
    return {
        "zone_entry": f"{thing} first seen at {where}",
        "zone_exit": f"{thing} left {where}",
        "dwell": f"{thing} stayed in view at {where}",
        "zone_empty_period": f"{where} recorded empty",
        "zone_presence": f"{thing} seen at {where}; identity unclear",
    }.get(event_type, f"{name(event_type)} at {where}")


def possible(candidate_type: str, zone: str) -> str:
    """Wording for unconfirmed activity."""
    what = {
        "zone_entry": "arrival at",
        "zone_exit": "departure from",
        "dwell": "stay at",
        "zone_presence": "presence at",
    }.get(candidate_type, f"{name(candidate_type).lower()} at")
    return f"Possible {what} {name(zone)}"
