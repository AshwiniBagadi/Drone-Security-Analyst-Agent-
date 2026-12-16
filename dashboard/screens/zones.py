"""The conceptual zone layout shared by the Overview and Zone Monitoring pages.

Four equal tiles in a 2 x 2 grid. It is not a map: no positions, distances, shapes or drone paths
are stored, so none are drawn. Each tile is built from the stored samples up to the reference time.
"""

from datetime import datetime

from aeris.app.monitoring import EntryKind, ZoneCard, build_zone_cards, build_zone_timeline
from aeris.config import PropertyConfig
from aeris.models.common import Zone
from aeris.storage import AerisDatabase
from dashboard import components as ui
from dashboard import labels

SHOWN = 16  # latest samples drawn on a tile
KIND = {
    EntryKind.OBJECT: ("Activity detected", "blue"),
    EntryKind.EMPTY: ("Confirmed empty sample", "green"),
    EntryKind.UNCERTAIN: ("Uncertain sighting", "amber"),
    EntryKind.INCONCLUSIVE: ("Unclear sample", "amber"),
    EntryKind.GAP: ("Monitoring gap", "red"),
    EntryKind.UNKNOWN: ("Unknown", "muted"),
}
LEGEND = [(kind.value, tone, label) for kind, (label, tone) in KIND.items()]


def layout(
    db: AerisDatabase,
    config: PropertyConfig,
    run_ids: list[str],
    reference: datetime | None,
    open_alerts: dict[Zone, int],
) -> str:
    cards = build_zone_cards(db, config, run_ids, reference)
    tiles = "".join(
        _tile(db, c, run_ids, reference, open_alerts.get(c.zone, 0), config.timezone) for c in cards
    )
    return ui.legend(LEGEND) + f'<div class="ae-grid ae-zones">{tiles}</div>'


def _tile(db, card: ZoneCard, run_ids, reference, alerts: int, tz: str) -> str:
    label, tone, _ = labels.STATE.get(card.state, labels.NO_DATA)
    chips = [(label, tone)]
    if alerts:
        chips.append((f"{alerts} open alert{'s' if alerts > 1 else ''}", "red"))
    missing = []
    if card.zone_gaps:
        missing.append(f"{card.zone_gaps} in this zone")
    if card.drone_wide_gaps:
        missing.append(f"{card.drone_wide_gaps} where the zone is unknown")
    if missing:
        chips.append(("Incomplete evidence", "amber"))

    latest = "No sample yet"
    if card.latest_sample_at is not None:
        latest = ui.local_time(card.latest_sample_at, tz)
    last = "None recorded"
    if card.last_object is not None:
        last = labels.describe(card.last_object)
        if card.last_object_uncertain:
            last += " (uncertain)"
        last += f" · {ui.local_time(card.last_object.timestamp, tz)}"
    rows = [("Latest sample", latest), ("Last activity", last), ("Samples", str(card.frames))]
    if missing:
        rows.append(("Missing video", "; ".join(missing)))

    entries = build_zone_timeline(db, run_ids, card.zone, reference)
    samples = []
    for e in entries[-SHOWN:]:
        kind_label, kind_tone = KIND[e.kind]
        when = "" if e.at is None else f" · {ui.local_time(e.at, tz)}"
        samples.append((e.kind.value, kind_tone, kind_label + when))
    return ui.zone_card(labels.name(card.zone), chips, rows, tone, samples)
