"""Holds a language model to the filters the user asked for.

A model chooses its own tool arguments, so a prompt cannot guarantee that "high and medium alerts"
is what gets looked up. Here the application decides: for a question with filters, a tool the model
asks for runs with the arguments read from the QUESTION (one run per value, results combined), the
model's own arguments are discarded, and a tool that cannot honour the filters is blocked. A
question whose filters cannot be read reliably is refused before the model is called.

Scenario scope and playback time are enforced separately, below this, by ``ScopedHistory``.
The offline mock does not use this: it plans from the same reading of the question itself.
"""

import json
from typing import Any

from aeris.agent.models import ToolResult
from aeris.agent.tools import ToolContext, ToolRegistry
from aeris.llm import intents
from aeris.llm.models import ToolCall

BLOCKED = "blocked_by_filters"


SUPPORTED = (
    "zone, severity, alert status, alert type, vehicle type, colour, entry or exit, a day or "
    "time range, and scenario"
)


def refusal(intent: intents.Intent, question: str) -> str | None:
    """Why a model must not be asked this, or ``None`` if nothing in it would go unenforced."""
    problem = None
    if words := intents.unrecognised_words(question, intent):
        named = ", ".join(f"'{w}'" for w in words[:4])
        problem = f"I could not tell how to apply {named}: that condition is not supported"
    elif intent.kind == intents.UNSUPPORTED:
        if intent.reason == "unused":
            problem = f"I could not tell how to apply {intent.detail}"
        elif intent.reason not in (None, "action") or intents.mentions_filter(question):
            problem = "I could not tell which filters your question asks for"
    elif intent.kind == intents.MULTI and len({_key(p.variants) for p in intent.parts}) > 1:
        problem = "I could not tell how to keep different filters apart for several subjects"
    if problem is None:
        return None
    return (
        f"{problem}, so nothing was sent to the language model and no records were searched. "
        f"Supported filters are {SUPPORTED}, for example 'high and medium alerts at the gate'. "
        "You can also ask without the condition, or switch to Mock."
    )


def wants_filters(intent: intents.Intent) -> bool:
    if intent.kind == intents.UNSUPPORTED:
        return False
    parts = intent.parts or (intent,)
    stated = any(k != "kind" for p in parts for v in p.variants for k in v)
    return stated or bool(intent.time or any(p.words for p in parts))


class FilterGuard(ToolRegistry):
    """The same read-only tools. ``ran`` records what actually ran, for the disclosure."""

    def __init__(self, intent: intents.Intent) -> None:
        super().__init__()
        self.required: list[tuple[str, dict[str, Any]]] = (
            intents.plan(intent) if wants_filters(intent) else []
        )
        self.ran: list[tuple[str, dict[str, Any]]] = []

    @property
    def enforcing(self) -> bool:
        return bool(self.required)

    def not_looked_up(self) -> list[str]:
        done = {name for name, _ in self.ran}
        return list(dict.fromkeys(name for name, _ in self.required if name not in done))

    def execute(self, call: ToolCall, ctx: ToolContext) -> ToolResult:
        if not self.enforcing:
            result = super().execute(call, ctx)
            if result.ok:
                self.ran.append((call.name, dict(call.arguments)))
            return result
        if call.name == "get_alert_evidence":
            return self._evidence(call, ctx)
        planned = [args for name, args in self.required if name == call.name]
        if not planned:
            return _blocked(call, "this look-up cannot apply the filters the user asked for")
        outputs = []
        for args in planned:
            result = super().execute(call.model_copy(update={"arguments": args}), ctx)
            if not result.ok:  # part of a union must never pass for the whole
                return result
            outputs.append(result.output)
        self.ran += [(call.name, args) for args in planned]
        return ToolResult(tool_call_id=call.id, name=call.name, ok=True, output=_union(outputs))

    def _evidence(self, call: ToolCall, ctx: ToolContext) -> ToolResult:
        """Evidence only for an alert that the required alert look-ups return."""
        matching = set()
        for name, args in self.required:
            if name != "get_alerts":
                continue
            found = super().execute(ToolCall(id=call.id, name=name, arguments=args), ctx)
            if found.ok:
                matching |= {(r["run_id"], r["alert"]["alert_id"]) for r in found.output["records"]}
        wanted = (call.arguments.get("run_id"), call.arguments.get("alert_id"))
        if wanted not in matching:
            return _blocked(call, "that alert does not match the filters the user asked for")
        result = super().execute(call, ctx)
        if result.ok:  # the alert look-ups above ran too, and are what allowed this one
            self.ran += [(n, a) for n, a in self.required if n == "get_alerts"]
            self.ran.append((call.name, dict(call.arguments)))
        return result


def _key(value: Any) -> str:
    return json.dumps(value, sort_keys=True, default=str)


def _blocked(call: ToolCall, message: str) -> ToolResult:
    return ToolResult(
        tool_call_id=call.id,
        name=call.name,
        ok=False,
        error_code=BLOCKED,
        error_message=message,
        output={"tool": call.name, "ok": False, "error": BLOCKED, "message": message},
    )


def _union(outputs: list[dict[str, Any]]) -> dict[str, Any]:
    """One envelope holding every record of the runs, without repeats."""
    out = dict(outputs[0])
    if len(outputs) == 1:
        return out
    for field in ("records", "unassociated"):
        if field in out:
            unique = {_key(r): r for o in outputs for r in o[field]}
            out[field] = list(unique.values())
    out["count"] = len(out["records"]) + len(out.get("unassociated", []))
    out["truncated"] = any(o.get("truncated") for o in outputs)
    out["total"] = sum(o["total"] for o in outputs) if out["truncated"] else out["count"]
    out["found"] = any(o.get("found") for o in outputs)
    return out
