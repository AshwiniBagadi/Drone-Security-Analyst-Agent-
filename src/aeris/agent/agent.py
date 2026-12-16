"""The agent loop: question -> model -> tool calls -> tool results -> model -> ... -> answer.

Explicit, plain Python. The loop never executes anything the model writes: it only looks tool
names up in the registry, validates arguments and runs the registered read-only handler.
Rounds are capped. The evidence list and limitations are computed here from real tool results,
and an answer citing records no tool returned is withheld.
"""

import json
from collections.abc import Callable
from datetime import datetime
from typing import Any

from pydantic import ValidationError

from aeris.agent.evidence import collect_evidence, compute_limitations, ungrounded_ids
from aeris.agent.models import AgentAnswer, AnswerStatus, ToolCallRecord, ToolResult
from aeris.agent.timeparse import property_today
from aeris.agent.tools import ToolContext, ToolRegistry
from aeris.llm.client import LLMClient
from aeris.llm.models import LLMResponse, Message
from aeris.storage.queries import HistoryQueries

SYSTEM_PROMPT = """You are AERIS, a read-only security analyst assistant for a drone-monitored \
property with four zones: parking_lot, main_gate, warehouse, garage.
Property timezone: {tz}. Today at the property is {today}.
Rules:
- Answer ONLY from tool results. Never invent observations, events, alerts, entities or times. \
If nothing was found, say so.
- Cite record ids (run id, frame, observation, event, alert) exactly as returned.
- Confirmed events and candidate events are different: never present a candidate as confirmed.
- restricted_zone_entry means a transition into the zone is established; \
restricted_zone_presence means only that the object was observed inside.
- An entity id is a hypothesis. If identity is unconfirmed or manual review is required, say so \
and do not name an entity.
- A monitoring gap or missing data is unknown, never an empty zone. Frames are samples, not \
continuous monitoring.
- Keyword matches are leads, not proof.
- Quote times in property time unless asked otherwise."""


class Agent:
    def __init__(
        self,
        llm: LLMClient,
        queries: HistoryQueries,
        timezone: str,
        clock: Callable[[], datetime],
        registry: ToolRegistry | None = None,
        *,
        max_rounds: int = 5,
        max_calls_per_round: int = 4,
        max_items: int = 25,
        max_output_chars: int = 30_000,
        context: str | None = None,
    ) -> None:
        if max_rounds < 1 or max_calls_per_round < 1:
            raise ValueError("max_rounds and max_calls_per_round must be at least 1")
        self.llm = llm
        self.queries = queries
        self.timezone = timezone
        self.clock = clock  # injected: tests pass a fixed time; nothing reads the system clock
        self.registry = registry or ToolRegistry()
        self.max_rounds = max_rounds
        self.max_calls_per_round = max_calls_per_round
        self.max_items = max_items
        self.max_output_chars = max_output_chars
        self.context = context  # extra system text, e.g. the scope the tools are limited to

    def ask(self, question: str) -> AgentAnswer:
        if not question or not question.strip():
            raise ValueError("question must not be empty")
        now = self.clock()  # one reference time for the whole question
        ctx = ToolContext(self.queries, self.timezone, now, self.max_items, self.max_output_chars)
        system = SYSTEM_PROMPT.format(
            tz=self.timezone, today=property_today(now, self.timezone).isoformat()
        )
        if self.context:
            system += "\n" + self.context
        messages = [
            Message(role="system", content=system),
            Message(role="user", content=question),
        ]
        tools = self.registry.definitions()
        trace: list[ToolCallRecord] = []
        outputs: list[dict[str, Any]] = []
        used_ids: set[str] = set()
        rounds = 0

        def finish(
            status: AnswerStatus,
            text: str,
            issues: list[str] | None = None,
            diagnostics: dict[str, str | int | float | None] | None = None,
        ) -> AgentAnswer:
            good = [o for o in outputs if o.get("ok")]
            refs = collect_evidence(good)
            issues = list(issues or [])
            if status == "answered":
                bad = ungrounded_ids(text, refs)
                if bad:
                    issues.append(f"the draft cited records no tool returned: {', '.join(bad)}")
                    text = (
                        "The drafted answer was withheld because it referred to records that were "
                        f"not retrieved ({', '.join(bad)}). The records that were retrieved are "
                        "listed under Evidence."
                    )
            return AgentAnswer(
                question=question,
                status=status,
                text=text,
                evidence=refs,
                limitations=compute_limitations(outputs, len(good)),
                tool_calls=trace,
                rounds=rounds,
                grounding_issues=issues,
                interpreted_ranges=_ranges(good),
                llm_diagnostics=dict(diagnostics or {}),
            )

        while True:
            try:
                response = self.llm.complete(messages, tools)
            except Exception as exc:  # noqa: BLE001 - provider failure must not crash the agent
                safe = getattr(
                    exc, "user_message", None
                )  # LLMError carries a fixed, secret-free sentence
                reason = safe if isinstance(safe, str) else f"({type(exc).__name__})."
                diag = getattr(exc, "diagnostics", None)  # sanitized by LLMError itself
                return finish(
                    "llm_error",
                    f"The language model failed: {reason}",
                    diagnostics=dict(diag)
                    if isinstance(diag, dict)
                    else {"error": type(exc).__name__},
                )
            if not isinstance(response, LLMResponse):
                return finish(
                    "malformed_response", "The language model returned a malformed reply."
                )
            try:
                # re-validate: a client could have built the object without running validators
                response = LLMResponse.model_validate(response.model_dump())
            except ValidationError:
                return finish(
                    "malformed_response", "The language model returned a malformed reply."
                )

            if not response.tool_calls:
                return finish("answered", (response.content or "").strip())

            if rounds >= self.max_rounds:
                return finish(
                    "max_rounds",
                    f"Stopped after {self.max_rounds} tool rounds without a final answer; "
                    "the retrieved records so far are listed under Evidence.",
                )
            rounds += 1
            calls = response.tool_calls[: self.max_calls_per_round]
            messages.append(Message(role="assistant", content="", tool_calls=calls))
            for call in calls:
                if call.id in used_ids:
                    result = _duplicate_id(call)
                else:
                    used_ids.add(call.id)
                    result = self.registry.execute(call, ctx)
                outputs.append(result.output)
                trace.append(_record(rounds, call, result))
                messages.append(
                    Message(
                        role="tool",
                        name=call.name,
                        tool_call_id=call.id,
                        content=json.dumps(result.output, ensure_ascii=False, default=str),
                    )
                )
            for skipped in response.tool_calls[self.max_calls_per_round :]:
                refusal = _refused(skipped, self.max_calls_per_round)
                outputs.append(refusal.output)
                trace.append(_record(rounds, skipped, refusal))
                messages.append(
                    Message(
                        role="tool",
                        name=skipped.name,
                        tool_call_id=skipped.id,
                        content=json.dumps(refusal.output),
                    )
                )


def _record(rounds: int, call, result: ToolResult) -> ToolCallRecord:
    out = result.output
    return ToolCallRecord(
        round=rounds,
        call=call,
        ok=result.ok,
        error_code=result.error_code,
        error_message=result.error_message,
        record_count=int(out.get("count", 0)) if result.ok else 0,
        total=int(out.get("total", 0)) if result.ok else 0,
        truncated=bool(out.get("truncated", False)),
    )


def _fail(call, code: str, message: str) -> ToolResult:
    return ToolResult(
        tool_call_id=call.id,
        name=call.name,
        ok=False,
        error_code=code,
        error_message=message,
        output={"tool": call.name, "ok": False, "error": code, "message": message},
    )


def _duplicate_id(call) -> ToolResult:
    return _fail(call, "invalid_arguments", "tool call id was already used in this conversation")


def _refused(call, limit: int) -> ToolResult:
    return _fail(call, "too_many_calls", f"at most {limit} tool calls per round are executed")


def _ranges(outputs: list[dict[str, Any]]) -> list[dict[str, str]]:
    seen: list[dict[str, str]] = []
    for o in outputs:
        r = o.get("range")
        if r and r not in seen:
            seen.append(r)
    return seen
