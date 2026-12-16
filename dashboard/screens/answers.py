"""Draw one analyst answer: short answer, findings, evidence, review advice, limits, method.

Tables are drawn from the records the tools returned, not from the model's wording. The offline
mock writes a record dump, so its short answer is composed here from those records; a language
model's wording is shown as written (after the agent's grounding check). Every string is escaped.
"""

from datetime import datetime

import streamlit as st

from aeris.agent.models import AgentAnswer
from aeris.alerts.models import AlertStatus
from aeris.app.answer_view import Incident, Records
from aeris.llm import intents
from aeris.models.alert import AlertSeverity
from dashboard import components as ui
from dashboard import labels

SHOWN = 8  # rows per findings table
STATUS = {
    "answered": ("Answered", "lavender"),
    "max_rounds": ("Stopped: too many look-ups", "amber"),
    "llm_error": ("Model error", "red"),
    "malformed_response": ("Unreadable model reply", "red"),
}
TOOL = {
    "search_frames": "Searched video samples",
    "search_observations": "Searched sightings",
    "get_events": "Looked up confirmed activity",
    "get_candidate_events": "Looked up unconfirmed activity",
    "get_vehicle_history": "Looked up vehicle history",
    "get_alerts": "Looked up security alerts",
    "get_alert_evidence": "Opened the evidence for an alert",
    "get_monitoring_gaps": "Checked for monitoring gaps",
    "get_location_status": "Checked a zone's status",
    "search_text": "Searched by keyword",
}
KIND = {"candidate_event": "unconfirmed activity", "entity": "likely match (not proof)"}
SOUGHT = {
    "search_frames": "video samples",
    "search_observations": "sightings",
    "get_events": "confirmed activity",
    "get_candidate_events": "unconfirmed activity",
    "get_vehicle_history": "vehicle history",
    "get_alerts": "security alerts",
    "get_alert_evidence": "alert evidence",
    "get_monitoring_gaps": "monitoring gaps",
    "get_location_status": "the zone status",
    "search_text": "the keyword search",
}
PART_TOOLS = {  # what each subject of a combined question is read from
    intents.SUMMARY: ("get_alerts", "get_events", "get_candidate_events", "get_monitoring_gaps"),
    intents.SUSPICIOUS: ("get_alerts", "get_candidate_events", "get_monitoring_gaps"),
    intents.ALERTS: ("get_alerts",),
    intents.EVENTS: ("get_events",),
    intents.GAPS: ("get_monitoring_gaps",),
    intents.CANDIDATES: ("get_candidate_events",),
    intents.VEHICLES: ("get_vehicle_history",),
    intents.OBSERVATIONS: ("search_observations",),
}


def message(label: str, text: str, tone: str) -> str:
    return (
        f'<div class="ae-msg t-{tone}"><span>{ui.escape(label)}</span>'
        f"<p>{ui.escape(text)}</p></div>"
    )


def render(
    answer: AgentAnswer,
    records: Records,
    *,
    compose: bool,
    source: str,
    context: str,
    tz: str,
) -> None:
    label, tone = STATUS[answer.status]
    failed = _failed(answer)
    if records.refused:
        label, tone = "Not searched", "amber"
    elif answer.status == "answered" and compose and not answer.tool_calls:
        label, tone = "Question not understood", "amber"
    elif answer.status == "answered" and failed:
        everything = not any(c.ok for c in answer.tool_calls)
        label, tone = ("Could not retrieve", "red") if everything else ("Partial result", "amber")
    if answer.grounding_issues:
        label, tone = "Withheld: failed evidence check", "red"
    st.html(ui.chip(label, tone) + " " + ui.chip(source, "muted"))
    composed = compose and answer.status == "answered" and not answer.grounding_issues
    summary = records.intent is not None and records.intent.kind == intents.SUMMARY
    heading = "Overall summary" if summary and answer.tool_calls else "Short answer"
    text = short_answer(answer, records, tz) if composed else answer.text
    st.html(message(heading, text, tone))
    if compose:
        applied, who = applied_filters(answer), "Filters applied"
    else:
        applied = applied_filters(answer, records.ran)
        who = (
            "Filters from your question, enforced by AERIS"
            if records.enforced
            else "Filters chosen by the model, not enforced"
        )
    if applied:
        st.caption(f"{who}: {applied}")
    suffix = "" if compose or records.refused else ". Scope and time enforced by AERIS"
    st.caption(f"Context: {context}{suffix}")
    for issue in answer.grounding_issues:
        st.warning(f"Evidence check: {issue}")
    if failed:
        st.warning(
            f"Could not be retrieved: {', '.join(failed.values())}. The result is incomplete."
        )
    if any(c.truncated for c in answer.tool_calls):
        st.warning("Some look-ups were cut short: more matching records exist.")

    findings = _findings(records, tz)
    if findings:
        st.html("".join(findings))
    asked_for_proof = records.intent is not None and records.intent.kind in (
        intents.ALERT_EXPLAIN,
        intents.EVENT_EVIDENCE,
    )
    _evidence(records, tz, expanded=asked_for_proof or not findings)
    _advice(records)
    if answer.limitations:
        with st.expander(f"Limitations ({len(answer.limitations)})"):
            st.html(ui.subhead("Limitations") + ui.bullets(answer.limitations))
    _method(answer, composed)


FILTER = {  # tool argument -> the word shown for it
    "run_id": "scenario",
    "zone": "zone",
    "severity": "severity",
    "status": "status",
    "rule_id": "rule",
    "requires_manual_review": "manual review",
    "object_type": "type",
    "color": "colour",
    "event_type": "activity",
    "period": "period",
    "start": "from",
    "end": "until",
    "time_of_day": "time",
    "text": "words",
}


def applied_filters(answer: AgentAnswer, ran=None) -> str | None:
    """What the look-ups that ran were restricted to, read from their arguments (not from the
    question), so a filter that was not applied is never claimed. ``None``: nothing ran."""
    if ran is None:
        ran = [(c.call.name, c.call.arguments) for c in answer.tool_calls if c.ok]
    by_tool: dict[str, list[dict[str, str]]] = {}
    for name, arguments in ran:
        if name == "get_alert_evidence":
            continue
        used = {
            k: _value(k, v) for k, v in arguments.items() if k in FILTER and v not in (None, "")
        }
        if used not in by_tool.setdefault(name, []):
            by_tool[name].append(used)
    if not by_tool:
        return None
    groups: dict[str, list[str]] = {}
    for tool, combos in by_tool.items():
        groups.setdefault(_combined(combos), []).append(SOUGHT.get(tool, tool))
    if len(groups) == 1:
        return next(iter(groups))
    return "; ".join(f"{', '.join(tools)} ({text})" for text, tools in groups.items())


def _value(key: str, value) -> str:
    if key == "rule_id":
        return labels.RULE_LABEL.get(value, str(value))
    if key == "run_id":
        return labels.scenario(str(value))
    if key == "requires_manual_review":
        return "yes" if value else "no"
    return labels.name(str(value)) if key in ("zone", "object_type", "event_type") else str(value)


def _combined(combos: list[dict[str, str]]) -> str:
    """ "severity high or medium · zone Garage" when every pairing was looked up; otherwise each
    pairing is written out, so "blue car or red truck" never reads as all four."""
    keys = list(dict.fromkeys(k for c in combos for k in c))
    if not keys:
        return "none beyond the context below"
    values = {k: list(dict.fromkeys(c[k] for c in combos if k in c)) for k in keys}
    every = 1
    for k in keys:
        every *= len(values[k])
    if all(set(c) == set(keys) for c in combos) and len(combos) == every:
        return " · ".join(f"{FILTER[k]} {' or '.join(values[k])}" for k in keys)
    return " or ".join(
        "(" + ", ".join(f"{FILTER[k]} {v}" for k, v in c.items()) + ")" for c in combos
    )


def _failed(answer: AgentAnswer) -> dict[str, str]:
    """Look-ups that did not run, as plain words (tool name -> what was being fetched). One
    blocked for not fitting the question's filters is not a failure to retrieve."""
    return {
        c.call.name: SOUGHT.get(c.call.name, "some records")
        for c in answer.tool_calls
        if not c.ok and c.error_code != "blocked_by_filters"
    }


def short_answer(answer: AgentAnswer, r: Records, tz: str) -> str:
    """Composed only from retrieved records; says no more than they do."""
    return _short_answer(answer, r, tz) + _shared_id(r)


def _shared_id(r: Records) -> str:
    """Record ids restart in every scenario: say so rather than pick one."""
    if r.intent is None:
        return ""
    if r.intent.event_id:
        wanted, runs = r.intent.event_id, sorted({e["run_id"] for e in r.events})
    elif r.intent.alert_id:
        wanted, runs = r.intent.alert_id, sorted({i.run_id for i in r.incidents})
    else:
        return ""
    if len(runs) < 2:
        return ""
    names = ", ".join(labels.scenario(x) for x in runs)
    return (
        f" The id {wanted} is used separately in {names}; these are different records, each "
        f"labelled below. To see one, add for example 'in scenario {labels.scenario(runs[0])[-1]}'."
    )


def _multi_answer(r: Records, failed: dict[str, str], lost: set[str]) -> str:
    """One labelled statement per subject asked about, each limited to the places it named.
    ``lost``: look-ups of which no call succeeded."""
    sentences, nothing = [], False
    for part in r.intent.parts:
        where = ", ".join(labels.name(z) for z in part.zones) or "all zones"
        title = intents.SUBJECT[part.kind]
        title = "Summary" if part.kind == intents.SUMMARY else title[:1].upper() + title[1:]
        tools = PART_TOOLS[part.kind]
        missing = [SOUGHT[t] for t in tools if t in failed]
        if all(t in lost for t in tools):
            sentences.append(f"{title} ({where}): could not be retrieved, which is not 'none'.")
            continue
        counts = _part_counts(part, r, lost)
        found = [f"{n} {word}{_s(n) if word[-1] != 'y' else ''}" for word, n in counts if n]
        nothing = nothing or not found
        text = ", ".join(found) if found else "none recorded"
        if missing:
            text += f" (incomplete: {', '.join(missing)} could not be retrieved)"
        sentences.append(f"{title} ({where}): {text}.")
    if nothing:
        sentences.append("'None recorded' does not prove that nothing happened.")
    return " ".join(sentences)


def _part_counts(part: intents.Intent, r: Records, lost: set[str]) -> list[tuple[str, int]]:
    """Records of this subject. Look-ups are shared between subjects, so each one is matched
    against the subject's own filter combinations."""

    def matches(**record) -> bool:
        return any(
            all(
                record.get(k) == v or (k == "zone" and record.get(k) is None)
                for k, v in variant.items()
                if k in record
            )
            for variant in part.variants or ({},)
        )

    alerts = sum(
        matches(
            zone=i.zone,
            severity=i.severity,
            status=i.status,
            rule_id=i.rule_id,
            requires_manual_review=i.manual_review,
        )
        for i in r.incidents
    )
    groups = {
        "get_alerts": ("alert", alerts),
        "get_events": (
            "confirmed event",
            sum(matches(zone=e["zone"], event_type=e["type"]) for e in r.events),
        ),
        "get_candidate_events": (
            "unconfirmed reading",
            sum(matches(zone=c["zone"]) for c in r.candidates),
        ),
        "get_monitoring_gaps": (
            "monitoring gap",
            sum(matches(zone=g.get("zone")) for g in r.gaps),
        ),
        # only a vehicle subject looks vehicles up, so all of them are its own
        "get_vehicle_history": ("vehicle record", len(r.vehicles)),
        "search_observations": (
            "sighting",
            sum(
                o["kind"] == "detection" and matches(zone=o["zone"], object_type=o["object_type"])
                for o in r.observations
            ),
        ),
    }
    return [groups[t] for t in PART_TOOLS[part.kind] if t not in lost]


def _short_answer(answer: AgentAnswer, r: Records, tz: str) -> str:
    if not answer.tool_calls:
        return answer.text  # nothing was looked up: a question the mock does not understand
    failed = _failed(answer)
    if failed and not any(c.ok for c in answer.tool_calls):
        return (
            f"The information could not be retrieved ({', '.join(failed.values())}). This is "
            "not an empty result: there may be matching records."
        )
    missing = (
        f" This is a partial result: {', '.join(failed.values())} could not be retrieved."
        if failed
        else ""
    )
    kind = r.intent.kind if r.intent else None
    if kind == intents.MULTI:
        worked = {c.call.name for c in answer.tool_calls if c.ok}
        return _multi_answer(r, failed, {t for t in failed if t not in worked})
    if r.nothing:
        where = "within the selected scope and playback time"
        if failed:
            return "Nothing matched in the records that could be read." + missing
        text = f"No matching records were found {where}. That does not prove nothing happened."
        if kind == intents.GAPS:
            text = (
                f"No monitoring gap is recorded {where}. Gaps are only detected between received "
                "samples, so this does not show that monitoring was continuous."
            )
        if r.intent and r.intent.time.get("start"):
            text += _searched(answer, tz)
        if kind == intents.ZONE_STATUS:
            text += " The zone's state is unknown, not empty."
        return text
    if kind == intents.ZONE_STATUS and not r.locations:
        return _zone_answer(r, tz) + missing
    if kind == intents.GAPS:
        n = len(r.gaps)
        return f"{n} period{_s(n)} with no video sample; what happened then is unknown." + missing
    if kind == intents.VEHICLES:
        n = len(r.vehicles)
        return f"{n} vehicle record{_s(n)} found. Grouping is a likely match, not proof." + missing
    if kind in (intents.EVENTS, intents.EVENT_EVIDENCE):
        n = len(r.events)
        text = f"{n} confirmed activit{'y' if n == 1 else 'ies'} found."
        if kind == intents.EVENT_EVIDENCE and r.sample_total:
            text += f" The supporting video samples are listed under evidence ({r.sample_total})."
        return text + missing

    parts = []
    if kind == intents.SUSPICIOUS:
        parts.append("AERIS does not judge intent; this is what its security rules recorded.")
    if r.incidents:
        n = len(r.incidents)
        items = [
            f"{labels.headline(i.rule_id, i.zone, i.object_type)} "
            f"({_tag(i.run_id, r)}{ui.local_time(i.at, tz)}, {i.severity} severity)"
            for i in r.incidents[:3]
        ]
        more = f"; and {n - 3} more" if n > 3 else ""
        parts.append(f"{n} security alert{_s(n)}: " + "; ".join(items) + more + ".")
    elif kind in (intents.SUMMARY, intents.SUSPICIOUS):
        parts.append(
            "No alert records match. That does not mean that no incident occurred."
            if "get_alerts" not in failed
            else "Alerts are not known."
        )
    for loc in r.locations:
        parts.append(f"{labels.name(loc['zone'] or 'zone')}: {loc['explanation']}")
    wide = kind in (intents.SUMMARY, intents.SUSPICIOUS)
    if wide or (not r.incidents and not r.locations):
        if r.vehicles:
            n = len(r.vehicles)
            parts.append(f"{n} vehicle record{_s(n)} found.")
        if r.events:
            n = len(r.events)
            parts.append(f"{n} confirmed activit{'y' if n == 1 else 'ies'} recorded.")
        elif r.empty_observations and not r.detections:
            n = r.empty_observations
            parts.append(
                f"{n} sample{_s(n)} recorded an empty zone. This describes those moments only, "
                "not the zone now."
            )
        elif r.sample_total and not r.vehicles and not wide:
            n = r.sample_total
            parts.append(f"{n} matching video sample{_s(n)} found.")
    if r.candidates:
        n = len(r.candidates)
        parts.append(f"{n} unconfirmed reading{_s(n)}, not to be treated as fact.")
    if r.gaps:
        n = len(r.gaps)
        parts.append(f"{n} period{_s(n)} with no video sample; what happened then is unknown.")
    return (" ".join(parts) or answer.text) + missing


def _searched(answer: AgentAnswer, tz: str) -> str:
    """Says which dates a clock-only time was taken to mean."""
    for span in answer.interpreted_ranges:
        start, end = (datetime.fromisoformat(span[k]) for k in ("start_local", "end_local"))
        return f" Searched {ui.local_time(start, tz)} to {ui.local_time(end, tz)}."
    return ""


def _zone_answer(r: Records, tz: str) -> str:
    """'Is it empty?' answered from the latest readable sample of each zone, never from a gap."""
    latest: dict[tuple[str, str], list[dict]] = {}
    for o in r.observations:  # oldest first, so the last group per zone wins
        key = (o["run_id"], o["zone"])
        if latest.get(key) and latest[key][0]["timestamp"] != o["timestamp"]:
            latest[key] = []
        latest.setdefault(key, []).append(o)
    if not latest:
        return "No readable sample of this zone is available, so its state is unknown, not empty."
    parts = []
    for (run, zone), seen in sorted(latest.items()):
        when = ui.local_time(datetime.fromisoformat(seen[0]["timestamp"]), tz)
        types = [o["object_type"] for o in seen if o["kind"] == "detection"]
        what = (
            "showed " + ", ".join(labels.subject(t).lower() for t in types)
            if types
            else "recorded it empty"
        )
        parts.append(
            f"{_tag(run, r)}the latest readable sample of {labels.name(zone)} ({when}) {what}."
        )
    asked = r.intent.zones if r.intent else ()
    unread = [z for z in asked if z not in {zone for _, zone in latest}]
    parts = parts[:12] + [
        f"No readable sample of {labels.name(z)} is available, so its state is unknown."
        for z in unread
    ]
    text = " ".join(parts)
    return (
        text[:1].upper()
        + text[1:]
        + " This describes those moments only, not the zone now."
        + (" There are monitoring gaps, during which the state is unknown." if r.gaps else "")
    )


def _tag(run_id: str, r: Records) -> str:
    """Names the scenario when more than one was searched."""
    return f"{labels.scenario(run_id)}, " if len(r.run_ids) > 1 else ""


def _s(n: int) -> str:
    return "" if n == 1 else "s"


def _capped(title: str, headers: list[str], rows: list[list[str]], shown: int = SHOWN) -> str:
    more = ""
    if len(rows) > shown:
        more = ui.empty(f"{len(rows) - shown} more not shown. See Activity History.")
    return ui.subhead(title) + ui.table(headers, rows[:shown]) + more


def _incident_row(i: Incident, tz: str) -> list[str]:
    return [
        ui.local_time(i.at, tz),
        labels.name(i.zone) if i.zone else "not recorded",
        labels.headline(i.rule_id, i.zone, i.object_type),
        AlertSeverity(i.severity).value.title(),
        labels.STATUS_LABEL[AlertStatus(i.status)],
    ]


def _when(value: str | None, tz: str) -> str:
    return "still open" if value is None else ui.local_time(datetime.fromisoformat(value), tz)


def _findings(r: Records, tz: str) -> list[str]:
    out = []
    many = len(r.run_ids) > 1
    kind = r.intent.kind if r.intent else None
    kinds = {p.kind for p in r.intent.parts} if kind == intents.MULTI else {kind}

    def table(
        title: str, headers: list[str], rows: list[tuple[str, list[str]]], shown: int = SHOWN
    ) -> str:
        """``rows``: (run id, cells). A scenario column appears when several were searched."""
        if many:
            headers = ["Scenario", *headers]
            cells = [[labels.scenario(run), *row] for run, row in rows]
        else:
            cells = [row for _, row in rows]
        return _capped(title, headers, cells, shown)

    counts = [
        ("Alerts", len(r.incidents), "red"),
        ("Confirmed activity", len(r.events), "lavender"),
        ("Unconfirmed", len(r.candidates), "amber"),
        ("Monitoring gaps", len(r.gaps), "amber"),
    ]
    present = [(label, n, tone, "") for label, n, tone in counts if n]
    if len(present) > 1:
        out.append(ui.kpi_row(present))
    if many and kind == intents.SUMMARY:  # only a summary looks up every column
        out.append(_by_scenario(r))
    if r.incidents:
        out.append(
            table(
                "Security alerts",
                ["Time", "Zone", "Activity", "Severity", "Status"],
                [(i.run_id, _incident_row(i, tz)) for i in r.incidents],
            )
        )
        review = [i for i in r.incidents if i.manual_review or not i.identity_confirmed]
        if review:
            n = len(review)
            out.append(ui.empty(f"Identity is not confirmed for {n} alert{_s(n)}: review needed."))
    if r.events:
        out.append(
            table(
                "Important activity",
                ["Time", "Zone", "Activity", "Status"],
                [
                    (
                        e["run_id"],
                        [
                            _when(e["end_time"], tz),
                            labels.name(e["zone"]),
                            labels.event_title(e["type"], e["zone"], e.get("object_type")),
                            "Confirmed",
                        ],
                    )
                    for e in r.events
                ],
            )
        )
    if r.candidates:
        out.append(
            table(
                "Unconfirmed activity",
                ["Time", "Zone", "Activity", "Status"],
                [
                    (
                        c["run_id"],
                        [
                            _when(c["end_time"], tz),
                            labels.name(c["zone"]),
                            labels.possible(c["candidate_type"], c["zone"]),
                            labels.UNCONFIRMED,
                        ],
                    )
                    for c in r.candidates
                ],
            )
        )
    if r.vehicles:
        rows = []
        for v in r.vehicles:
            seen = v["observations"] if "observations" in v else [v["observation"]]
            described = dict.fromkeys(_vehicle_words(o) for o in seen)
            rows.append(
                (
                    v["run_id"],
                    [
                        "; ".join(described),
                        f"Likely one vehicle, not proof ({len(seen)})"
                        if "entity" in v
                        else "Not grouped",
                        _when(seen[0]["timestamp"], tz),
                        _when(seen[-1]["timestamp"], tz),
                        ", ".join(dict.fromkeys(labels.name(o["zone"]) for o in seen)),
                    ],
                )
            )
        out.append(
            table("Vehicles", ["Vehicle", "Grouping", "First seen", "Last seen", "Zones"], rows)
        )
    if r.observations and kinds & {intents.SUMMARY, intents.ZONE_STATUS}:
        rows = _zone_rows(r, tz)  # at most one row per zone and scenario: never cut
        out.append(table("Zone activity in samples", _ZONE_HEADERS, rows, shown=len(rows)))
    elif r.observations and intents.OBSERVATIONS in kinds:
        out.append(
            table(
                "Sightings",
                ["Time", "Zone", "Activity", "Status"],
                [
                    (
                        o["run_id"],
                        [
                            _when(o["timestamp"], tz),
                            labels.name(o["zone"]),
                            "Nothing seen" if o["kind"] == "empty" else _sighting_words(o),
                            "Empty sample" if o["kind"] == "empty" else "Seen in a sample",
                        ],
                    )
                    for o in reversed(r.observations)
                ],
            )
        )
    if r.gaps:
        out.append(
            table(
                "Monitoring status: periods with no video sample",
                ["Zone", "From", "To", "Status"],
                [
                    (
                        g["run_id"],
                        [
                            labels.name(g["zone"]) if g.get("zone") else "Zone unknown",
                            _when(g["start_time"], tz),
                            _when(g.get("end_time"), tz),
                            "Unknown, not empty",
                        ],
                    )
                    for g in r.gaps
                ],
            )
        )
    return out


_ZONE_HEADERS = ["Zone", "Samples with objects", "Seen", "Empty samples", "Latest sample"]


def _zone_rows(r: Records, tz: str) -> list[tuple[str, list[str]]]:
    zones: dict[tuple[str, str], list[dict]] = {}
    for o in r.observations:
        zones.setdefault((o["run_id"], o["zone"]), []).append(o)
    rows = []
    for (run, zone), seen in sorted(zones.items()):
        hits = [o for o in seen if o["kind"] == "detection"]
        rows.append(
            (
                run,
                [
                    labels.name(zone),
                    str(len({o["frame_id"] for o in hits})),
                    ", ".join(sorted({o["object_type"] for o in hits})) or "-",
                    str(sum(o["kind"] == "empty" for o in seen)),
                    _when(seen[-1]["timestamp"], tz),
                ],
            )
        )
    return rows


def _by_scenario(r: Records) -> str:
    rows = []
    for run in r.run_ids:
        rows.append(
            [
                labels.scenario(run),
                str(sum(i.run_id == run for i in r.incidents)),
                *(
                    str(sum(x["run_id"] == run for x in group))
                    for group in (r.events, r.candidates, r.gaps)
                ),
            ]
        )
    return ui.subhead("Key findings by scenario") + ui.table(
        ["Scenario", "Alerts", "Confirmed", "Unconfirmed", "Gaps"], rows
    )


def _sighting_words(o: dict) -> str:
    text = _vehicle_words(o) if o["object_type"] != "person" else "person"
    return f"{text}, {o['action']}" if o.get("action") else text


def _vehicle_words(o: dict) -> str:
    a = o.get("attributes") or {}
    words = [a.get("color"), a.get("make"), a.get("model"), o.get("object_type")]
    return " ".join(w for w in words if w) or "unspecified vehicle"


def _evidence(r: Records, tz: str, expanded: bool) -> None:
    if not r.sample_total:
        return
    with st.expander(f"Supporting evidence: {r.sample_total} video sample(s)", expanded=expanded):
        rows = [
            [
                ui.local_time(s.at, tz),
                labels.name(s.zone),
                "; ".join(labels.describe(o) for o in s.observations) or "not read",
                s.description,
                s.frame_id,
            ]
            for s in r.samples
        ]
        headers = ["Time", "Zone", "Object", "Observation", "Source frame"]
        if len(r.run_ids) > 1:  # frame and record ids can repeat between scenarios
            headers = ["Scenario", *headers]
            rows = [
                [labels.scenario(s.run_id), *row] for s, row in zip(r.samples, rows, strict=True)
            ]
        st.html(ui.table(headers, rows, wide=True))
        if r.sample_total > len(r.samples):
            st.caption(f"Showing the first {len(r.samples)}. Activity History has the rest.")


def _advice(r: Records) -> None:
    advice = list(dict.fromkeys(i.recommendation for i in r.incidents if i.recommendation))
    if advice:
        st.html(
            ui.subhead("Recommended review")
            + ui.bullets(advice)
            + ui.empty("Suggested by the system from the alert record; not a confirmed finding.")
        )


def _method(answer: AgentAnswer, composed: bool) -> None:
    with st.expander("How AERIS investigated"):
        steps = [
            f"{TOOL.get(c.call.name, 'Looked something up')}: "
            + (f"{c.total} record(s)" if c.ok else "could not be run")
            for c in answer.tool_calls
        ]
        st.html(ui.bullets(steps) if steps else ui.empty("No records were looked up."))
        for r in answer.interpreted_ranges:
            st.caption(f"Time read as {r['label']}; nothing after the playback time is included.")
        st.caption(
            "The short answer was assembled from the records below."
            if composed
            else "The short answer is the model's wording; the tables come from the records."
        )
        st.html(ui.subhead(f"Records cited: {len(answer.evidence)}"))
        if answer.evidence:
            st.html(
                ui.table(
                    ["Kind", "Record", "Scenario"],
                    [
                        [
                            KIND.get(e.kind, e.kind),
                            e.record_id,
                            labels.scenario(e.run_id) if e.run_id else "",
                        ]
                        for e in answer.evidence
                    ],
                )
            )
