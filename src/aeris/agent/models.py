"""Agent result types: tool results, the call trace, evidence references and the final answer."""

from typing import Any, Literal

from pydantic import Field

from aeris.llm.models import ToolCall
from aeris.models.common import AerisModel, Id

EvidenceKind = Literal[
    "run", "frame", "observation", "event", "candidate_event", "alert", "gap", "entity", "finding"
]
AnswerStatus = Literal["answered", "max_rounds", "llm_error", "malformed_response"]


class ToolResult(AerisModel):
    tool_call_id: Id
    name: str
    ok: bool
    error_code: str | None = None  # unknown_tool | invalid_arguments | tool_error
    error_message: str | None = None
    output: dict[str, Any]  # the JSON envelope the model sees


class ToolCallRecord(AerisModel):
    """One executed (or refused) tool call. Built ONLY from what the registry actually did."""

    round: int
    call: ToolCall
    ok: bool
    error_code: str | None = None
    error_message: str | None = None
    record_count: int = 0
    total: int = 0
    truncated: bool = False


class EvidenceRef(AerisModel):
    """A pointer to a stored record that a tool actually returned."""

    kind: EvidenceKind
    record_id: str
    run_id: str | None = None
    note: str | None = None  # e.g. "entity hypothesis, not a confirmed identity"


class AgentAnswer(AerisModel):
    question: str
    status: AnswerStatus
    text: str  # the narrative (model output, after the grounding check)
    evidence: list[EvidenceRef] = Field(default_factory=list)
    limitations: list[str] = Field(default_factory=list)  # computed by code, not by the model
    tool_calls: list[ToolCallRecord] = Field(default_factory=list)
    rounds: int = 0
    grounding_issues: list[str] = Field(default_factory=list)
    interpreted_ranges: list[dict[str, str]] = Field(default_factory=list)
    # Operator-only, sanitized provider failure details (never part of full_text()).
    llm_diagnostics: dict[str, str | int | float | None] = Field(default_factory=dict)

    def full_text(self) -> str:
        parts = [self.text.strip()]
        if self.interpreted_ranges:
            parts.append(
                "Time interpreted as: "
                + "; ".join(
                    f"{r['label']} [{r['start_local']} .. {r['end_local']}]"
                    for r in self.interpreted_ranges
                )
            )
        if self.evidence:
            lines = [
                f"- {e.kind} {e.record_id}"
                + (f" (run {e.run_id})" if e.run_id else "")
                + (f": {e.note}" if e.note else "")
                for e in self.evidence
            ]
            parts.append("Evidence:\n" + "\n".join(lines))
        if self.limitations:
            parts.append("Limitations:\n" + "\n".join(f"- {x}" for x in self.limitations))
        return "\n\n".join(parts)
