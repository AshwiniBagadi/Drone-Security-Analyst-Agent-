"""Stage 6 - Agent: explicit tool calling over the stored history (read-only).

``Agent.ask(question)`` runs the loop: model -> tool calls -> validated read-only tools over
``HistoryQueries`` -> results back to the model -> final answer. The evidence list and the
limitations are computed from the tool results in code; an answer that cites records no tool
returned is withheld. Security rules and alerts stay deterministic and independent of any LLM.
"""

from aeris.agent.agent import SYSTEM_PROMPT, Agent
from aeris.agent.models import AgentAnswer, EvidenceRef, ToolCallRecord, ToolResult
from aeris.agent.timeparse import TimeRange, resolve_period, resolve_range
from aeris.agent.tools import ToolContext, ToolRegistry

__all__ = [
    "SYSTEM_PROMPT",
    "Agent",
    "AgentAnswer",
    "EvidenceRef",
    "TimeRange",
    "ToolCallRecord",
    "ToolContext",
    "ToolRegistry",
    "ToolResult",
    "resolve_period",
    "resolve_range",
]
