"""``MockLLMClient``: a deterministic, offline stand-in for a language model.

WHAT IT IS: a rule-based planner. ``aeris.llm.intents`` turns the question into one intent and
its tool requests; the mock asks for them through the normal tool-call interface, reads the JSON
results, may ask for more (alert list -> alert evidence; summary -> sightings), and finally
renders the retrieved records as text. The conversation is the only state; the same messages
always give the same reply.

WHAT IT IS NOT: it does not understand language. It handles a fixed set of question kinds; any
other question gets a reply saying so, with no look-up, so it is never reported as "no records".
Its final text is a rendering of tool results (accurate by construction), not reasoning. It
exists to exercise the real tool-calling loop deterministically; a real provider replaces it
behind ``LLMClient`` without any orchestration change.
"""

import json
import re
from collections.abc import Sequence
from typing import Any

from aeris.llm import intents
from aeris.llm.models import LLMResponse, Message, ToolCall, ToolDefinition

_MAX_LINES = 10


class MockLLMClient:
    name = "mock-rule-based-v1"

    # ------------------------------------------------------------------------------ protocol
    def complete(self, messages: Sequence[Message], tools: Sequence[ToolDefinition]) -> LLMResponse:
        question = next((m.content for m in messages if m.role == "user"), "")
        available = {t.name for t in tools}
        executed = _executed(messages)
        intent = intents.classify(question, _today(messages))
        planned = [c for c in intents.plan(intent) if c[0] in available]
        if not executed and not planned:
            return LLMResponse(content=intents.unsupported_message(intent))
        done = [(c.name, c.arguments) for c, _ in executed]
        waiting = [c for c in planned if c not in done]
        if not waiting:
            waiting = [c for c in self._follow_up(intent, executed) if c[0] in available]
        if waiting:
            return LLMResponse(tool_calls=_calls(waiting, len(executed)))
        return LLMResponse(content=_compose(executed))

    # ----------------------------------------------------------------------------- planning
    def _follow_up(
        self, intent: intents.Intent, executed: list[tuple[ToolCall, dict[str, Any]]]
    ) -> list[tuple[str, dict[str, Any]]]:
        names = {c.name for c, _ in executed}
        if intent.kind == intents.ALERT_EXPLAIN and "get_alert_evidence" not in names:
            alerts = [
                r
                for c, out in executed
                if c.name == "get_alerts" and out.get("ok")
                for r in out.get("records", [])
            ]
            if intent.alert_id:
                alerts = [a for a in alerts if a["alert"]["alert_id"] == intent.alert_id]
            return [
                ("get_alert_evidence", {"run_id": a["run_id"], "alert_id": a["alert"]["alert_id"]})
                for a in alerts[:4]
            ]
        return []


def _today(messages: Sequence[Message]) -> str | None:
    """The property date the agent states in its system prompt."""
    for m in messages:
        if m.role == "system":
            found = re.search(r"Today at the property is (\d{4}-\d{2}-\d{2})", m.content)
            if found:
                return found.group(1)
    return None


def _calls(plan: list[tuple[str, dict[str, Any]]], already: int) -> list[ToolCall]:
    return [
        ToolCall(id=f"call_{already + i + 1}", name=name, arguments=args)
        for i, (name, args) in enumerate(plan[:4])
    ]


def _executed(messages: Sequence[Message]) -> list[tuple[ToolCall, dict[str, Any]]]:
    calls = {c.id: c for m in messages if m.role == "assistant" for c in m.tool_calls}
    out = []
    for m in messages:
        if m.role == "tool" and m.tool_call_id in calls:
            try:
                data = json.loads(m.content)
            except json.JSONDecodeError:
                data = {"ok": False, "tool": calls[m.tool_call_id].name, "message": "unreadable"}
            out.append((calls[m.tool_call_id], data))
    return out


# ------------------------------------------------------------------------------- rendering
def _lt(rec: dict[str, Any], key: str) -> str:
    value = rec.get(f"{key}_local") or rec.get(key) or "?"
    return str(value)[:19].replace("T", " ")


def _attrs(rec: dict[str, Any]) -> str:
    a = rec.get("attributes") or {}
    return " ".join(str(v) for v in a.values() if v)


def _compose(executed: list[tuple[ToolCall, dict[str, Any]]]) -> str:
    lines = ["Here is what the stored records show."]
    for call, out in executed:
        lines.append(f"\n[{call.name} {json.dumps(call.arguments, sort_keys=True)}]")
        if not out.get("ok"):
            lines.append(f"- The tool failed ({out.get('error')}): {out.get('message')}")
            continue
        if not out.get("found"):
            lines.append("- No matching records were found.")
            lines += [f"- {n}" for n in out.get("notes", [])]
            continue
        recs = out["records"] + out.get("unassociated", [])
        lines.append(
            f"- {out['total']} record(s) found" + (" (truncated)" if out["truncated"] else "")
        )
        for rec in recs[:_MAX_LINES]:
            lines += _render(rec)
        if len(recs) > _MAX_LINES:
            lines.append(f"- ... and {len(recs) - _MAX_LINES} more")
        lines += [f"- Note: {n}" for n in out.get("notes", [])]
    return "\n".join(lines)


def _line(run: str, *parts: object) -> str:
    return f"- [{run}] " + " ".join(str(p) for p in parts)


def _render(r: dict[str, Any]) -> list[str]:
    run, cls = r.get("run_id", "?"), r.get("record_class")
    if cls == "observation":
        if r["kind"] == "empty":
            what = "explicit EMPTY observation"
        else:
            what = (
                f"{r['object_type']} {_attrs(r)}".strip()
                + f" ({r.get('action') or 'action unknown'})"
            )
        ent = f", entity hypothesis {r['entity_id']}" if r.get("entity_id") else ""
        where = f"in {r['zone']} at {_lt(r, 'timestamp')}"
        tail = f"(frame {r['frame_id']}, confidence {r.get('confidence')}){ent}"
        return [_line(run, f"{r['observation_id']}:", what, where, tail)]
    if cls == "confirmed_event":
        span = f"{_lt(r, 'start_time')} to {_lt(r, 'end_time')} ({r['timing']})"
        return [_line(run, f"{r['event_id']}: CONFIRMED {r['type']} in {r['zone']},", span,
                      f"- {r['meaning']}")]  # fmt: skip
    if cls == "candidate_event":
        head = (
            f"{r['candidate_id']}: CANDIDATE, NOT CONFIRMED ({r['candidate_type']}) in {r['zone']}:"
        )
        return [
            _line(run, head, r["summary"], "Not confirmed because:", r["not_confirmed_because"])
        ]
    if cls == "alert":
        a = r["alert"]
        if r["identity_confirmed"]:
            who = f"entity hypothesis {a['entity_ids']}"
        else:
            who = (
                "identity UNCONFIRMED, manual review required "
                f"(compatible hypotheses {r['compatible_entity_ids']}, none assigned)"
            )
        head = f"{a['alert_id']}: {a['severity']} alert, {r['claim']}; status {r['status']};"
        return [_line(run, head, f"zone {a['zone']}; at {_lt(a, 'timestamp')};", who + ".",
                      a["message"])]  # fmt: skip
    if cls == "monitoring_gap":
        head = f"{r['gap_id']}: MONITORING GAP ({r['zone'] or 'drone-wide'})"
        return [_line(run, head, f"{_lt(r, 'start_time')} to {_lt(r, 'end_time')}:", r["meaning"])]
    if cls == "location_status":
        s = r["state"]
        return [_line(run, f"{s['zone']} at {_lt(s, 'at')}: {s['kind']}",
                      f"(confirmed empty: {r['confirmed_empty']}).", r["explanation"],
                      f"Frames: {s['frame_ids']}")]  # fmt: skip
    if cls == "vehicle_track":
        e = r["entity"]
        ids = [o["observation_id"] for o in r["observations"]]
        head = f"entity HYPOTHESIS {e['entity_id']} ({e['object_type']} {_attrs(e)}):"
        return [_line(run, head, f"{len(ids)} sighting(s), first {_lt(r, 'first_seen')},",
                      f"last {_lt(r, 'last_seen')}, observations {ids}.",
                      "Not proof of one vehicle.")]  # fmt: skip
    if cls == "unassociated_sighting":
        o = r["observation"]
        who = f"{o['observation_id']}: {o['object_type']} {_attrs(o)}"
        why = f"({r['association_outcome']}; compatible {r['compatible_entity_ids']})"
        where = f"at {_lt(o, 'timestamp')} in {o['zone']} NOT tied to any entity"
        return [_line(run, who, where, why)]
    if cls == "frame":
        head = f"frame {r['frame_id']} at {_lt(r, 'timestamp')} in {r['zone']}:"
        return [_line(run, head, r["description"])]
    if cls == "text_hit":
        return [_line(run, f"{r['kind']} {r['record_id']}: {r['snippet']}", "(keyword match only)")]
    if cls == "alert_evidence":
        lines = _render(r["alert"])
        f = r.get("restricted_zone_finding")
        if f:
            lines.append(
                f"  finding {f['finding_id']}: entry established: {f['entry_established']}; "
                f"basis: {f['entry_basis']}; identity ambiguous: {f['identity_ambiguous']}"
            )
        for key in ("events", "observations"):
            for item in r[key][:5]:
                lines += ["  " + x for x in _render(item)]
        lines.append(f"  frames: {[x['frame_id'] for x in r['frames']]}")
        return lines
    return [_line(run, json.dumps(r, default=str)[:200])]
