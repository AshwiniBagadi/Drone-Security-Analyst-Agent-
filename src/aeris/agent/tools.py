"""Tool registry: explicit, validated, READ-ONLY wrappers around ``HistoryQueries``.

Every tool has a Pydantic argument model (the JSON-Schema the model sees is generated from it),
validates arguments BEFORE running, calls exactly one existing query method (no SQL here), and
returns a bounded, JSON-serialisable envelope. Nothing here can write, delete or change an
alert. Unknown tools, bad arguments and execution failures come back as structured errors; they
never raise into the agent loop and never expose paths or stack traces.
"""

import json
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from aeris.agent.models import ToolResult
from aeris.agent.timeparse import TimeRange, parse_instant, resolve_period, resolve_range
from aeris.alerts.models import AlertStatus
from aeris.llm.models import ToolCall, ToolDefinition
from aeris.models.alert import AlertSeverity
from aeris.models.common import ObjectType, Zone
from aeris.models.event import EventType
from aeris.models.observation import ObservationKind
from aeris.storage.codec import InRun
from aeris.storage.queries import HistoryQueries

DEFAULT_MAX_ITEMS = 25
DEFAULT_MAX_CHARS = 30_000
LOCAL_KEYS = {
    "timestamp", "start_time", "end_time", "first_seen", "last_seen", "time", "at",
    "trigger_time", "run_start_time", "first_occurrence", "last_occurrence",
    "condition_ended_at", "alert_timestamp",
}  # fmt: skip

TIME_HELP = (
    "Time filter (optional): either 'period' (today, yesterday, this_morning, last_7_days, "
    "last_week, or a YYYY-MM-DD date) or 'start'/'end' ISO values. Values without a UTC offset "
    "are PROPERTY-LOCAL time; a date-only 'end' means the end of that local day."
)


@dataclass(frozen=True)
class ToolContext:
    """Everything a tool may use. ``now`` is injected: tools never read the clock."""

    queries: HistoryQueries
    timezone: str
    now: datetime
    max_items: int = DEFAULT_MAX_ITEMS
    max_chars: int = DEFAULT_MAX_CHARS


class ToolArgs(BaseModel):
    model_config = ConfigDict(extra="forbid")


class TimeArgs(ToolArgs):
    period: str | None = Field(default=None, description="Named period or YYYY-MM-DD date.")
    start: str | None = Field(default=None, description="ISO start (naive = property time).")
    end: str | None = Field(default=None, description="ISO end (naive = property time).")


class FramesArgs(TimeArgs):
    text: str | None = Field(default=None, description="Keywords in the frame description.")
    zone: Zone | None = None
    frame_id: str | None = None
    run_id: str | None = None


class ObservationsArgs(TimeArgs):
    text: str | None = Field(default=None, description="Keywords (type, colour, action, zone).")
    zone: Zone | None = None
    object_type: ObjectType | None = None
    kind: ObservationKind | None = Field(
        default=None, description="'detection' (an object) or 'empty' (explicit empty frame)."
    )
    entity_id: str | None = Field(default=None, description="Entity hypothesis id (needs run_id).")
    frame_id: str | None = None
    min_confidence: float | None = Field(default=None, ge=0, le=1)
    run_id: str | None = None


class EventsArgs(TimeArgs):
    event_type: EventType | None = None
    zone: Zone | None = None
    entity_id: str | None = None
    text: str | None = None
    run_id: str | None = None


class CandidatesArgs(TimeArgs):
    zone: Zone | None = None
    entity_id: str | None = None
    text: str | None = None
    run_id: str | None = None


class VehicleArgs(TimeArgs):
    object_type: ObjectType | None = None
    color: str | None = None
    make: str | None = None
    model: str | None = None
    plate: str | None = None
    entity_id: str | None = None
    zone: Zone | None = None
    run_id: str | None = None


class AlertsArgs(TimeArgs):
    status: AlertStatus | None = None
    severity: AlertSeverity | None = None
    rule_id: str | None = Field(
        default=None,
        description="loitering, restricted_zone_entry or restricted_zone_presence.",
    )
    zone: Zone | None = None
    requires_manual_review: bool | None = None
    text: str | None = None
    run_id: str | None = None


class AlertEvidenceArgs(ToolArgs):
    run_id: str = Field(min_length=1, description="Run the alert belongs to (alert ids repeat).")
    alert_id: str = Field(min_length=1)


class GapsArgs(TimeArgs):
    zone: Zone | None = None
    include_drone_wide: bool = True
    run_id: str | None = None


class LocationArgs(TimeArgs):
    zone: Zone
    at: str | None = Field(default=None, description="ISO instant (naive = property time).")
    time_of_day: str | None = Field(default=None, description="HH:MM property time; day = period.")
    run_id: str | None = None


class TextArgs(ToolArgs):
    text: str = Field(min_length=1)
    kinds: list[Literal["frame", "observation", "event", "candidate_event", "alert"]] | None = None
    run_id: str | None = None


class Limit(ToolArgs):
    limit: int | None = Field(default=None, ge=1, le=200, description="Maximum records returned.")


def _with_limit(base: type[ToolArgs]) -> type[ToolArgs]:
    return type(base.__name__, (base, Limit), {})


# ------------------------------------------------------------------------------ serialisation
def _add_local(value: Any, tz: str) -> Any:
    """Add ``<key>_local`` next to UTC timestamps so answers can quote property time."""
    from zoneinfo import ZoneInfo

    if isinstance(value, dict):
        out: dict[str, Any] = {}
        for k, v in value.items():
            out[k] = _add_local(v, tz)
            if k in LOCAL_KEYS and isinstance(v, str):
                try:
                    out[f"{k}_local"] = (
                        datetime.fromisoformat(v).astimezone(ZoneInfo(tz)).isoformat()
                    )
                except ValueError:
                    pass
        return out
    if isinstance(value, list):
        return [_add_local(v, tz) for v in value]
    return value


def _dump(model: BaseModel) -> dict[str, Any]:
    return model.model_dump(mode="json")


def _rec(run_id: str, record_class: str, model: BaseModel, **extra: Any) -> dict[str, Any]:
    return {"record_class": record_class, "run_id": run_id, **_dump(model), **extra}


_ALERT_CLAIMS = {
    "restricted_zone_entry": "entry: a transition into the restricted zone is established",
    "restricted_zone_presence": "presence only: observed inside; entry NOT established",
    "loitering": "loitering: dwell at or above the configured threshold",
}


def _frame(r: InRun) -> dict[str, Any]:
    return {
        "record_class": "frame",
        "run_id": r.run_id,
        **_dump(r.item.frame),
        "arrival_index": r.item.arrival_index,
        "out_of_order": r.item.out_of_order,
    }


def _observation(r: InRun) -> dict[str, Any]:
    meaning = (
        "explicit empty observation: a frame arrived and showed nothing relevant"
        if r.item.kind.value == "empty"
        else "detection of one object in a received frame (entity_id is only a hypothesis)"
    )
    return _rec(r.run_id, "observation", r.item, meaning=meaning)


def _event(r: InRun) -> dict[str, Any]:
    t = r.item.type.value
    meaning = {
        "zone_entry": "first observed in the zone; entry was no later than this (not a transition)",
        "zone_presence": "observed inside the zone; identity unresolved; not an entry/exit/dwell",
        "zone_exit": "exit somewhere within the window; confirmed by a later explicit empty frame",
        "dwell": "observed in the zone across several samples (see timing)",
        "zone_empty_period": "explicitly observed empty at consecutive samples, no gap between",
    }[t]
    return _rec(r.run_id, "confirmed_event", r.item, meaning=meaning)


def _candidate(r: InRun) -> dict[str, Any]:
    return _rec(
        r.run_id, "candidate_event", r.item, status="NOT CONFIRMED: a possible interpretation only"
    )


def _alert(r: InRun) -> dict[str, Any]:
    rec = r.item
    return _rec(
        r.run_id,
        "alert",
        rec,
        claim=_ALERT_CLAIMS.get(rec.alert.rule_id, rec.alert.rule_id),
        identity="confirmed" if rec.identity_confirmed else "UNCONFIRMED: manual review required",
    )


def _gap(r: InRun, now: datetime) -> dict[str, Any]:
    scope = "drone-wide (zone unknown)" if r.item.gap.zone is None else r.item.gap.zone.value
    out = {
        "record_class": "monitoring_gap",
        "run_id": r.run_id,
        **_dump(r.item.gap),
        "after_frame_id": r.item.after_frame_id,
        "before_frame_id": r.item.before_frame_id,
        "meaning": f"data was not received ({scope}); the state in between is UNKNOWN, not empty",
    }
    if r.item.gap.end_time > now:  # as of ``now`` it has not ended: say nothing about how it did
        out.update(end_time=None, before_frame_id=None, missing_sequences=[], still_open=True)
    return out


# --------------------------------------------------------------------------------------- bound
def _bound(
    records: list[dict[str, Any]], ctx: ToolContext, limit: int | None
) -> tuple[list[dict[str, Any]], bool]:
    cap = min(limit or ctx.max_items, ctx.max_items)
    kept = records[:cap]
    while kept and len(json.dumps(kept, default=str)) > ctx.max_chars:
        kept = kept[: max(1, len(kept) // 2)] if len(kept) > 1 else []
    return kept, len(kept) < len(records)


def _envelope(
    tool: str,
    ctx: ToolContext,
    records: list[dict[str, Any]],
    time_range: TimeRange | None,
    limit: int | None = None,
    **extra: Any,
) -> dict[str, Any]:
    kept, truncated = _bound(records, ctx, limit)
    out = {
        "tool": tool,
        "ok": True,
        "found": bool(records),
        "count": len(kept),
        "total": len(records),
        "truncated": truncated,
        "range": None if time_range is None else time_range.describe(ctx.timezone),
        "records": kept,
        **extra,
    }
    return _add_local(out, ctx.timezone)


class ToolArgumentError(ValueError):
    """Arguments were well-formed but cannot be interpreted (e.g. an unreadable date)."""


def _range(ctx: ToolContext, a: TimeArgs) -> TimeRange | None:
    try:
        return resolve_range(a.period, a.start, a.end, ctx.now, ctx.timezone)
    except ValueError as exc:
        raise ToolArgumentError(str(exc)) from exc


def _bounds(r: TimeRange | None) -> dict[str, datetime | None]:
    return {"start": r and r.start, "end": r and r.end}


# --------------------------------------------------------------------------------------- tools
def _search_frames(ctx: ToolContext, a: Any) -> dict[str, Any]:
    r = _range(ctx, a)
    rows = ctx.queries.search_frames(
        a.text, zone=a.zone, frame_id=a.frame_id, run_id=a.run_id, **_bounds(r)
    )
    return _envelope("search_frames", ctx, [_frame(x) for x in rows], r, a.limit)


def _search_observations(ctx: ToolContext, a: Any) -> dict[str, Any]:
    r = _range(ctx, a)
    rows = ctx.queries.search_observations(
        a.text,
        zone=a.zone,
        object_type=a.object_type,
        kind=a.kind,
        entity_id=a.entity_id,
        frame_id=a.frame_id,
        min_confidence=a.min_confidence,
        run_id=a.run_id,
        **_bounds(r),
    )
    return _envelope("search_observations", ctx, [_observation(x) for x in rows], r, a.limit)


def _get_events(ctx: ToolContext, a: Any) -> dict[str, Any]:
    r = _range(ctx, a)
    rows = ctx.queries.get_events(
        event_type=a.event_type,
        zone=a.zone,
        entity_id=a.entity_id,
        text=a.text,
        run_id=a.run_id,
        **_bounds(r),
    )
    return _envelope("get_events", ctx, [_event(x) for x in rows], r, a.limit)


def _get_candidates(ctx: ToolContext, a: Any) -> dict[str, Any]:
    r = _range(ctx, a)
    rows = ctx.queries.get_candidate_events(
        zone=a.zone, entity_id=a.entity_id, text=a.text, run_id=a.run_id, **_bounds(r)
    )
    return _envelope("get_candidate_events", ctx, [_candidate(x) for x in rows], r, a.limit)


def _get_vehicle_history(ctx: ToolContext, a: Any) -> dict[str, Any]:
    r = _range(ctx, a)
    h = ctx.queries.get_vehicle_history(
        object_type=a.object_type,
        color=a.color,
        make=a.make,
        model=a.model,
        plate=a.plate,
        entity_id=a.entity_id,
        zone=a.zone,
        run_id=a.run_id,
        **_bounds(r),
    )
    tracks = [{"record_class": "vehicle_track", **_dump(t)} for t in h.tracks]
    loose = [{"record_class": "unassociated_sighting", **_dump(u)} for u in h.unassociated]
    kept, truncated = _bound(tracks, ctx, None)
    kept_loose, truncated_loose = _bound(loose, ctx, None)
    out = {
        "tool": "get_vehicle_history",
        "ok": True,
        "found": bool(tracks or loose),
        "count": len(kept) + len(kept_loose),
        "total": len(tracks) + len(loose),
        "truncated": truncated or truncated_loose,
        "range": None if r is None else r.describe(ctx.timezone),
        "records": kept,
        "unassociated": kept_loose,
        "note": h.note,
    }
    return _add_local(out, ctx.timezone)


def _get_alerts(ctx: ToolContext, a: Any) -> dict[str, Any]:
    r = _range(ctx, a)
    rows = ctx.queries.get_alerts(
        status=a.status,
        severity=a.severity,
        rule_id=a.rule_id,
        zone=a.zone,
        requires_manual_review=a.requires_manual_review,
        text=a.text,
        run_id=a.run_id,
        **_bounds(r),
    )
    return _envelope("get_alerts", ctx, [_alert(x) for x in rows], r, a.limit)


def _get_alert_evidence(ctx: ToolContext, a: Any) -> dict[str, Any]:
    ev = ctx.queries.get_alert_evidence(a.run_id, a.alert_id)
    if ev is None:
        return _envelope(
            "get_alert_evidence", ctx, [], None, notes=[f"no alert {a.alert_id} in run {a.run_id}"]
        )
    d = _dump(ev)
    rec = {
        "record_class": "alert_evidence",
        "run_id": ev.run_id,
        "alert": _alert(InRun(run_id=ev.run_id, item=ev.alert)),
        "events": [_event(InRun(run_id=ev.run_id, item=e)) for e in ev.events],
        "event_evidence": d["event_evidence"],
        "observations": [_observation(InRun(run_id=ev.run_id, item=o)) for o in ev.observations],
        "frames": [{"run_id": ev.run_id, **_dump(f.frame)} for f in ev.frames],
        "gaps": d["gaps"],
        "entities": d["entities"],
        "compatible_entities": d["compatible_entities"],
        "candidate_events": [
            _candidate(InRun(run_id=ev.run_id, item=c)) for c in ev.candidate_events
        ],
        "loitering_finding": d["loitering_finding"],
        "restricted_zone_finding": d["restricted_zone_finding"],
    }
    return _envelope("get_alert_evidence", ctx, [rec], None)


def _get_gaps(ctx: ToolContext, a: Any) -> dict[str, Any]:
    r = _range(ctx, a)
    rows = ctx.queries.get_monitoring_gaps(
        zone=a.zone, include_drone_wide=a.include_drone_wide, run_id=a.run_id, **_bounds(r)
    )
    return _envelope("get_monitoring_gaps", ctx, [_gap(x, ctx.now) for x in rows], r)


def _get_location_status(ctx: ToolContext, a: Any) -> dict[str, Any]:
    if (a.at is None) == (a.time_of_day is None):
        raise ToolArgumentError("give exactly one of 'at' or 'time_of_day'")
    if a.at is not None:
        if a.period or a.start or a.end:
            raise ToolArgumentError("'at' cannot be combined with a period or start/end")
        try:
            moment = parse_instant(a.at, ctx.timezone)
        except ValueError as exc:
            raise ToolArgumentError(str(exc)) from exc
    else:
        try:
            hh, mm = (int(x) for x in a.time_of_day.split(":"))
            day = resolve_period(a.period or "today", ctx.now, ctx.timezone)
            moment = day.start.replace(hour=hh, minute=mm)
        except ValueError as exc:
            raise ToolArgumentError(
                "time_of_day must be HH:MM and period a single day (today, yesterday, YYYY-MM-DD)"
            ) from exc
    rows = ctx.queries.get_location_status(a.zone, moment, run_id=a.run_id)
    records = [{"record_class": "location_status", "run_id": s.run_id, **_dump(s)} for s in rows]
    extra = {"asked_at": moment.isoformat(), "zone": a.zone.value}
    if not records:
        extra["notes"] = ["no stored timeline for this zone: nothing is known about it"]
    return _envelope("get_location_status", ctx, records, None, **extra)


def _search_text(ctx: ToolContext, a: Any) -> dict[str, Any]:
    kinds = tuple(a.kinds) if a.kinds else None
    hits = ctx.queries.search_text(a.text, kinds=kinds, run_id=a.run_id, limit=200)
    records = [{"record_class": "text_hit", **_dump(h)} for h in hits]
    return _envelope(
        "search_text",
        ctx,
        records,
        None,
        notes=["keyword matches only: a match is not proof of identity or of an event"],
    )


@dataclass(frozen=True)
class Tool:
    name: str
    description: str
    args_model: type[BaseModel]
    handler: Callable[[ToolContext, Any], dict[str, Any]]

    def definition(self) -> ToolDefinition:
        return ToolDefinition(
            name=self.name,
            description=self.description,
            parameters=self.args_model.model_json_schema(),
        )


_READ_ONLY = " Read-only."
DEFAULT_TOOLS: tuple[Tool, ...] = (
    Tool(
        "search_frames",
        "Find received video frames by description keywords, zone, frame id and time. "
        "A frame is a sampled snapshot, not continuous video." + _READ_ONLY + " " + TIME_HELP,
        _with_limit(FramesArgs),
        _search_frames,
    ),
    Tool(
        "search_observations",
        "Find observations (detections of objects, or explicit empty observations) by keywords, "
        "zone, object type, kind, entity hypothesis, frame, confidence and time."
        + _READ_ONLY
        + " "
        + TIME_HELP,
        _with_limit(ObservationsArgs),
        _search_observations,
    ),
    Tool(
        "get_events",
        "List CONFIRMED events (zone_entry = first observed in zone, zone_exit, dwell, "
        "zone_empty_period, zone_presence = observed inside with unresolved identity)."
        + _READ_ONLY
        + " "
        + TIME_HELP,
        _with_limit(EventsArgs),
        _get_events,
    ),
    Tool(
        "get_candidate_events",
        "List CANDIDATE events: possible interpretations of uncertain evidence. They are NOT "
        "confirmed events and must never be reported as such." + _READ_ONLY + " " + TIME_HELP,
        _with_limit(CandidatesArgs),
        _get_candidates,
    ),
    Tool(
        "get_vehicle_history",
        "Vehicle sightings grouped by entity HYPOTHESIS (not proof of one vehicle), with "
        "unassociated/ambiguous sightings listed separately. Filter by type, colour, make, "
        "model, plate, zone and time." + _READ_ONLY + " " + TIME_HELP,
        VehicleArgs,
        _get_vehicle_history,
    ),
    Tool(
        "get_alerts",
        "List security alerts (rules: loitering, restricted_zone_entry = entry established, "
        "restricted_zone_presence = observed inside, entry not established). Filter by status, "
        "severity, rule, zone, manual review and time." + _READ_ONLY + " " + TIME_HELP,
        _with_limit(AlertsArgs),
        _get_alerts,
    ),
    Tool(
        "get_alert_evidence",
        "Everything one alert rests on: its events, observations, frames, gaps, entity "
        "hypotheses and the finding. Needs run_id and alert_id (from get_alerts)." + _READ_ONLY,
        AlertEvidenceArgs,
        _get_alert_evidence,
    ),
    Tool(
        "get_monitoring_gaps",
        "List monitoring gaps: periods where expected data was NOT received. A gap is unknown "
        "territory, never evidence of an empty zone." + _READ_ONLY + " " + TIME_HELP,
        GapsArgs,
        _get_gaps,
    ),
    Tool(
        "get_location_status",
        "What the stored evidence establishes about one zone at one moment: observed empty, "
        "objects observed, monitoring gap, or unknown. Give 'at', or 'time_of_day' (HH:MM) with "
        "a single-day 'period' (default today)." + _READ_ONLY,
        LocationArgs,
        _get_location_status,
    ),
    Tool(
        "search_text",
        "Ranked keyword search across frames, observations, events, candidate events and "
        "alerts. Matches are leads, not proof." + _READ_ONLY,
        TextArgs,
        _search_text,
    ),
)


class ToolRegistry:
    """The only way the agent runs anything: a closed set of named, validated tools."""

    def __init__(self, tools: tuple[Tool, ...] = DEFAULT_TOOLS) -> None:
        self._tools = {t.name: t for t in tools}
        if len(self._tools) != len(tools):
            raise ValueError("duplicate tool names")

    def names(self) -> list[str]:
        return sorted(self._tools)

    def definitions(self) -> list[ToolDefinition]:
        return [self._tools[n].definition() for n in sorted(self._tools)]

    def execute(self, call: ToolCall, ctx: ToolContext) -> ToolResult:
        def fail(code: str, message: str) -> ToolResult:
            return ToolResult(
                tool_call_id=call.id,
                name=call.name,
                ok=False,
                error_code=code,
                error_message=message,
                output={"tool": call.name, "ok": False, "error": code, "message": message},
            )

        tool = self._tools.get(call.name)
        if tool is None:
            return fail("unknown_tool", f"no tool named '{call.name}'; available: {self.names()}")
        try:
            args = tool.args_model.model_validate(call.arguments)
        except ValidationError as exc:
            issues = "; ".join(
                f"{'.'.join(str(p) for p in e['loc']) or 'arguments'}: {e['msg']}"
                for e in exc.errors()
            )
            return fail("invalid_arguments", issues[:500])
        try:
            output = tool.handler(ctx, args)
        except ToolArgumentError as exc:
            return fail("invalid_arguments", str(exc)[:500])
        except Exception as exc:  # noqa: BLE001 - tool failures must not crash the loop
            return fail("tool_error", f"{type(exc).__name__} while running {call.name}")
        return ToolResult(tool_call_id=call.id, name=call.name, ok=True, output=output)
