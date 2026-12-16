"""Security Alerts: list, filters, investigation view and confirmed operator actions.

Data and status changes go through ``aeris.app.alerts``; this module only draws. The plain-language
text is composed from stored fields; the stored record is shown in full under technical details.
"""

from datetime import UTC, datetime
from zoneinfo import ZoneInfo

import streamlit as st

from aeris.alerts.models import AlertStatus
from aeris.app.alerts import (
    MAX_NOTE,
    AlertDetail,
    AlertFilter,
    AlertRow,
    alert_detail,
    allowed_actions,
    change_alert_status,
    list_alerts,
)
from aeris.app.session import is_read_only
from aeris.config import PropertyConfig
from aeris.models.alert import AlertSeverity
from aeris.models.common import Zone
from aeris.storage import AerisDatabase
from dashboard import components as ui
from dashboard import labels

SELECTED, PENDING, FLASH = "alert_selected", "alert_pending", "alert_flash"
FILTER_KEYS = ("f_severity", "f_status", "f_rule", "f_zone", "f_review", "f_from", "f_to")
ANY = "Any"


def render(
    db: AerisDatabase,
    config: PropertyConfig,
    run_ids: list[str],
    reference: datetime | None,
) -> None:
    for key in FILTER_KEYS:  # keep filter values while the detail view is shown
        if key in st.session_state:
            st.session_state[key] = st.session_state[key]
    st.html(
        ui.hero(
            "Security alerts",
            "Open an alert to see what happened, why it was flagged and the evidence."
            if is_read_only(db)
            else "Open an alert to see the evidence and record your decision. Incident times are "
            "scenario time; your actions use your own clock.",
        )
    )
    selected = st.session_state.get(SELECTED)
    if selected:
        view = list_alerts(db, run_ids, None, reference)
        row = next((r for r in view.rows if (r.run_id, r.record.alert.alert_id) == selected), None)
        if row:
            _detail(db, row, config.timezone)
            return
        st.session_state.pop(SELECTED, None)
        st.session_state.pop(PENDING, None)
    _show_flash()  # e.g. the selected alert left the scope after an action
    _list(db, config.timezone, run_ids, reference)


def _show_flash() -> None:
    """The result of the last operator action, shown once, where the operator is looking."""
    flash = st.session_state.pop(FLASH, None)
    if flash:
        (st.success if flash[0] else st.warning)(flash[1])


# ---------------------------------------------------------------------------------- list
def _filters(tz: str) -> AlertFilter:
    def pick(column, label, key, options, fmt):
        value = column.selectbox(
            label, [ANY, *options], key=key, format_func=lambda v: v if v == ANY else fmt(v)
        )
        return None if value == ANY else value

    with st.expander("Filter alerts"):
        a, b, c = st.columns(3)
        severity = pick(a, "Severity", "f_severity", list(AlertSeverity), lambda s: s.value.title())
        status = pick(b, "Review status", "f_status", list(AlertStatus), labels.STATUS_LABEL.get)
        rule = pick(c, "Kind of incident", "f_rule", list(labels.RULE_LABEL), labels.RULE_LABEL.get)
        a, b = st.columns(2)
        zone = pick(a, "Location", "f_zone", list(Zone), labels.name)
        review = pick(
            b,
            "Manual review",
            "f_review",
            ["required", "not"],
            {"required": "Required", "not": "Not required"}.get,
        )
        a, b = st.columns(2)
        local = ZoneInfo(tz)
        start = a.datetime_input("From", value=None, key="f_from")
        end = b.datetime_input("To", value=None, key="f_to")
        st.caption(f"Times are property time ({tz}). Leave empty for no limit.")
    return AlertFilter(
        severity=severity,
        status=status,
        rule_id=rule,
        zone=zone,
        manual_review=None if review is None else review == "required",
        start=None if start is None else start.replace(tzinfo=local),
        end=None if end is None else end.replace(tzinfo=local, second=59),
    )


def _list(db, tz: str, run_ids, reference) -> None:
    totals = list_alerts(db, run_ids, None, reference)
    counts = totals.status_counts
    st.html(
        ui.kpi_row(
            [
                ("Active", totals.active, "red", "new or acknowledged"),
                ("New", counts[AlertStatus.NEW], "yellow", "not yet reviewed"),
                ("Acknowledged", counts[AlertStatus.ACKNOWLEDGED], "blue", "being handled"),
                ("Resolved", counts[AlertStatus.RESOLVED], "green", "closed"),
            ]
        )
    )
    filters = _filters(tz)
    if filters.start and filters.end and filters.start > filters.end:
        st.warning("'From' is later than 'To', so nothing can match.")
    view = list_alerts(db, run_ids, filters, reference)
    st.html(ui.section("Alerts", f"{len(view.rows)} of {view.total} match, newest first"))
    if not view.rows:
        st.html(ui.empty("No alerts match this scenario, playback time and filters."))
        return
    for row in view.rows:
        _row(row, tz)


def _chips(rec) -> list[tuple[str, str]]:
    a = rec.alert
    chips = [
        (f"{a.severity.value.title()} severity", labels.SEVERITY_TONE[a.severity]),
        (labels.STATUS_LABEL[rec.status], labels.STATUS_TONE[rec.status]),
    ]
    if rec.requires_manual_review:
        chips.append(("Needs manual review", "amber"))
    return chips


def _headline(row: AlertRow) -> str:
    a = row.record.alert
    return labels.headline(a.rule_id, a.zone, row.object_type)


def _row(row: AlertRow, tz: str) -> None:
    rec = row.record
    a = rec.alert
    where = labels.name(a.zone) if a.zone else "Not recorded"
    identity = "" if rec.identity_confirmed else " Identity NOT CONFIRMED."
    st.html(
        ui.feed_item(
            _headline(row),
            _chips(rec),
            f"Location: {where} · Observed: {ui.local_time(a.timestamp, tz)}.{identity}",
            f"{labels.RULE_LABEL.get(a.rule_id, a.rule_id)} · {labels.scenario(row.run_id)}",
            labels.SEVERITY_TONE[a.severity],
        )
    )
    if st.button(
        "View details",
        key=f"open_{row.run_id}_{a.alert_id}",
        help=f"{_headline(row)} ({a.alert_id}, {labels.scenario(row.run_id)})",
    ):
        st.session_state[SELECTED] = (row.run_id, a.alert_id)
        st.session_state.pop(PENDING, None)
        st.rerun()


# ---------------------------------------------------------------------------------- detail
def _detail(db: AerisDatabase, row: AlertRow, tz: str) -> None:
    run_id, alert_id = row.run_id, row.record.alert.alert_id
    if st.button("← Back to all alerts", key="back"):
        st.session_state.pop(SELECTED, None)
        st.session_state.pop(PENDING, None)
        st.rerun()
    detail = alert_detail(db, run_id, alert_id)
    if detail is None:
        st.html(ui.empty("That alert is no longer stored."))
        return
    rec = detail.evidence.alert
    a = rec.alert
    st.html(
        ui.feed_item(
            _headline(row),
            _chips(rec),
            f"{labels.name(a.zone) if a.zone else 'Location not recorded'} · "
            f"{ui.local_time(a.timestamp, tz)}",
            f"{labels.RULE_LABEL.get(a.rule_id, a.rule_id)} · {labels.scenario(run_id)}",
            labels.SEVERITY_TONE[a.severity],
        )
    )
    if detail.missing:
        st.warning("Referenced but not found in the store: " + ", ".join(detail.missing))

    st.html(ui.section("What happened"))
    st.html(ui.facts([("Summary", what_happened(detail))], stacked=True))
    st.html(ui.section("Why AERIS flagged it"))
    st.html(ui.bullets(why_flagged(detail)))
    st.html(ui.section("Where and when"))
    st.html(
        ui.facts(
            [
                ("Location", labels.name(a.zone) if a.zone else "not recorded"),
                ("First evidence", ui.local_time(rec.first_occurrence, tz)),
                ("Latest evidence", ui.local_time(rec.last_occurrence, tz)),
            ]
        )
    )
    _evidence(detail, tz)
    st.html(ui.section("Recommended action", "suggested by the system, not a confirmed finding"))
    st.html(ui.facts([("Action", a.recommendation or "none recorded")], stacked=True))
    st.html(ui.section("Current status"))
    st.html(ui.chip(labels.STATUS_LABEL[rec.status], labels.STATUS_TONE[rec.status]))
    _actions(db, run_id, rec)
    _history(rec, tz)
    with st.expander("Technical details and record IDs"):
        _technical(detail, run_id, tz)


def what_happened(detail: AlertDetail) -> str:
    ev = detail.evidence
    a = ev.alert.alert
    text = labels.headline(a.rule_id, a.zone, detail.object_type) + "."
    if ev.loitering_finding:
        f = ev.loitering_finding
        text += f" They were seen there for {labels.duration(f.duration_s)}."
    if not ev.alert.identity_confirmed:
        text += " Who or what it was is not confirmed."
    return text


def why_flagged(detail: AlertDetail) -> list[str]:
    ev = detail.evidence
    rec = ev.alert
    where = labels.name(rec.alert.zone) if rec.alert.zone else "zone"
    out = []
    loiter, zone = ev.loitering_finding, ev.restricted_zone_finding
    if loiter:
        out += [
            f"Rule: staying at the {where} for {labels.duration(loiter.threshold_s)} or more.",
            f"Measured: {labels.duration(loiter.duration_s)}, from samples close enough together "
            "to count as one continuous stay.",
        ]
    if zone:
        out.append(f"Rule: people and vehicles should not be in the {where}.")
        out.append(
            "There is evidence of a move into the zone (it was recorded empty just before, or "
            "the same subject was last seen elsewhere), so this counts as an entry."
            if zone.entry_established
            else "The moment of arrival was not observed, so this is reported as presence only, "
            "not as an entry."
        )
    out.append(
        f"{rec.alert.severity.value.title()} severity is a fixed setting for this kind of "
        "alert, not a risk score."
    )
    if not rec.identity_confirmed:
        out.append("It is unclear which earlier sighting this is, so a person needs to check it.")
    elif len(ev.observations) > 1:
        out.append("Linked sightings are a likely match, not proof of identity.")
    return out


def _evidence(detail: AlertDetail, tz: str) -> None:
    ev = detail.evidence
    st.html(ui.section("Supporting evidence", "simulated text descriptions, not images"))
    by_frame: dict[str, list] = {}
    for o in ev.observations:
        by_frame.setdefault(o.frame_id, []).append(o)
    rows = []
    for f in ev.frames:
        frame = f.frame
        seen = by_frame.get(frame.frame_id, [])
        rows.append(
            [
                ui.local_time(frame.timestamp, tz),
                labels.name(frame.zone),
                "; ".join(labels.describe(o) for o in seen) or "not read",
                frame.description,
                frame.frame_id,
            ]
        )
    if rows:
        st.html(
            ui.table(
                ["Evidence time", "Zone", "Observed object", "Observation", "Source frame"],
                rows,
                wide=True,
            )
        )
    else:
        st.html(ui.empty("No stored frame was found for this alert."))
    for g in ev.gaps:
        st.html(
            ui.feed_item(
                "Monitoring gap",
                [("No video sample", "red")],
                "No sample in this period; nothing can be concluded about it.",
                f"{ui.local_time(g.gap.start_time, tz)} – {ui.local_time(g.gap.end_time, tz)}",
                "red",
            )
        )


def _identity(rec) -> str:
    if not rec.identity_confirmed:
        return "Identity NOT CONFIRMED (ambiguous)"
    ids = ", ".join(rec.alert.entity_ids) or "no entity recorded"
    return f"Linked across samples ({ids}); a likely match, not proof"


def _technical(detail: AlertDetail, run_id: str, tz: str) -> None:
    ev = detail.evidence
    rec = ev.alert
    a = rec.alert
    rows = [
        ("Alert ID", a.alert_id),
        ("Run ID", run_id),
        ("Incident ID", rec.incident_id),
        ("Stored message", a.message),
        ("Object type", labels.name(detail.object_type) if detail.object_type else "unknown"),
        ("Identity", _identity(rec)),
        ("Manual review", "Required" if rec.requires_manual_review else "Not required"),
        ("Findings merged", str(rec.occurrence_count)),
        ("Reason", rec.reason),
        ("Severity rationale", rec.severity_rationale),
        ("New incident because", rec.new_incident_because),
    ]
    if rec.review_reason:
        rows.append(("Review reason", rec.review_reason))
    rows += [("Caveat", c) for c in rec.evidence_caveats]
    loiter, zone = ev.loitering_finding, ev.restricted_zone_finding
    if loiter:
        rows += [
            ("Finding", loiter.finding_id),
            ("Measured duration", f"{loiter.duration_s:.0f} s (threshold {loiter.threshold_s} s)"),
        ]
    if zone:
        rows += [("Finding", zone.finding_id), ("Finding reason", zone.reason)]
        if zone.entry_established:
            basis = ", ".join(zone.entry_basis_observation_ids) or "none listed"
            rows += [
                ("Entry", "Established: a transition into the zone is evidenced"),
                ("Entry basis", f"{zone.entry_basis or 'not recorded'} ({basis})"),
            ]
        else:
            rows.append(("Entry", "NOT established: presence observed only"))
    st.html(ui.facts(rows, stacked=True))

    st.html(ui.subhead("Confirmed events this alert rests on"))
    if not ev.events:
        st.html(ui.empty("No stored event was found for this alert."))
    how = {e.event_id: e for e in ev.event_evidence}
    for e in ev.events:
        x = how.get(e.event_id)
        meta = f"{e.event_id} · {ui.local_time(e.start_time, tz)} – {ui.local_time(e.end_time, tz)}"
        if x:
            meta += f" · rule {x.rule} · {x.timing_note}"
            meta += "".join(f" · caveat: {c}" for c in x.caveats)
        st.html(
            ui.feed_item(
                labels.EVENT_LABEL.get(e.type, labels.name(e.type)),
                [(labels.name(e.zone), "muted")],
                e.summary or "No summary recorded.",
                meta,
            )
        )
    if ev.observations:
        st.html(ui.subhead("Observation records"))
        st.html(
            ui.table(
                ["Observation", "Frame", "Confidence"],
                [
                    [
                        o.observation_id
                        + (" (trigger)" if o.observation_id == rec.trigger_observation_id else ""),
                        o.frame_id,
                        "not scored" if o.confidence is None else f"{o.confidence:.2f}",
                    ]
                    for o in ev.observations
                ],
            )
        )
    ambiguous = not rec.identity_confirmed
    entities = ev.compatible_entities if ambiguous else ev.entities
    st.html(ui.subhead("Linked subjects (likely matches, not proof of identity)"))
    if not entities:
        st.html(ui.empty("No linked subject is stored for this alert."))
    for e in entities:
        attrs = ", ".join(v for v in (e.attributes.color, e.attributes.make) if v)
        st.html(
            ui.feed_item(
                e.entity_id,
                [("Possible match — not confirmed", "amber")]
                if ambiguous
                else [("Likely match", "lavender")],
                f"{labels.name(e.object_type)}{f' ({attrs})' if attrs else ''}, "
                f"last seen at {labels.name(e.last_zone)}",
                f"Seen {ui.local_time(e.first_seen, tz)} – {ui.local_time(e.last_seen, tz)}",
                "amber" if ambiguous else "lavender",
            )
        )
    for c in ev.candidate_events:
        st.html(
            ui.feed_item(
                c.candidate_id,
                [(labels.UNCONFIRMED, "amber")],
                c.summary,
                f"Context only · {c.not_confirmed_because}",
                "amber",
                "ae-candidate",
            )
        )


def _history(rec, tz: str) -> None:
    st.html(ui.subhead("History (nothing can be edited or deleted)"))
    for i, h in enumerate(rec.history):
        source = "Raised by rule · scenario time" if i == 0 else "Operator action · your clock"
        st.html(
            ui.feed_item(
                labels.STATUS_LABEL[h.status],
                [],
                h.note,
                f"{source}: {ui.local_time(h.at, tz)}",
                labels.STATUS_TONE[h.status],
            )
        )


# ---------------------------------------------------------------------------------- actions
def _actions(db: AerisDatabase, run_id: str, rec) -> None:
    alert_id = rec.alert.alert_id
    if is_read_only(db):
        st.html(ui.empty("Read-only public demo: alerts cannot be acknowledged or resolved."))
        return
    _show_flash()
    actions = allowed_actions(rec.status)
    if not actions:
        st.html(ui.empty("This alert is resolved. Its history cannot be changed or deleted."))
        return
    pending = st.session_state.get(PENDING)
    if not pending or pending[:2] != (run_id, alert_id):
        columns = st.columns([1, 1, 4])
        for column, action in zip(columns, actions, strict=False):
            if column.button(f"{action.title()}…", key=f"ask_{action}"):
                st.session_state[PENDING] = (run_id, alert_id, action, len(rec.history))
                st.rerun()
        return

    _, _, action, expected = pending
    with st.container(border=True):
        st.markdown(f"**Confirm: {action} alert {alert_id}** — this is added to its history.")
        label = "Operator note (required)" if action == "resolve" else "Operator note (optional)"
        note = st.text_area(label, max_chars=MAX_NOTE, key=f"note_{run_id}_{alert_id}_{action}")
        yes, no, _ = st.columns([1, 1, 3])
        if yes.button(f"Confirm {action}", key="confirm", type="primary"):
            result = change_alert_status(
                db, run_id, alert_id, action, note, datetime.now(UTC), expected
            )
            if result.outcome == "invalid":
                st.warning(result.message)
                return
            st.session_state.pop(PENDING, None)
            st.session_state[FLASH] = (result.ok, result.message)
            st.rerun()
        if no.button("Cancel", key="cancel"):
            st.session_state.pop(PENDING, None)
            st.rerun()
