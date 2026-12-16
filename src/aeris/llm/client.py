"""The ``LLMClient`` interface: the ONLY way the agent talks to a language model."""

from collections.abc import Sequence
from typing import Protocol

from aeris.llm.models import LLMResponse, Message, ToolDefinition


class LLMClient(Protocol):
    """One round trip: conversation + available tools in, a final answer or tool calls out.

    The agent loop appends tool results as ``tool`` messages and calls again, until the client
    returns a final answer. A real provider adapter implements this one method (translating
    ``Message``/``ToolDefinition`` to its API); no orchestration code changes. Implementations
    must not execute tools themselves and must raise on transport/provider failure.
    """

    name: str

    def complete(
        self, messages: Sequence[Message], tools: Sequence[ToolDefinition]
    ) -> LLMResponse: ...
