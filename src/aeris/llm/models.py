"""Provider-independent message types for talking to a language model with tools.

These are plain data: a future provider adapter (Anthropic, ...) translates them to its own wire
format and back, so the agent loop never changes when the provider does.
"""

from typing import Any, Literal, Self

from pydantic import Field, model_validator

from aeris.models.common import AerisModel, Id, NonEmptyStr

Role = Literal["system", "user", "assistant", "tool"]


class ToolCall(AerisModel):
    """The model asks for one tool to be run. It is a REQUEST: nothing has executed yet."""

    id: Id
    name: NonEmptyStr
    arguments: dict[str, Any] = Field(default_factory=dict)


class Message(AerisModel):
    """One conversation turn.

    - ``assistant`` messages may carry ``tool_calls`` (the model's requests);
    - ``tool`` messages carry a tool's JSON result and the ``tool_call_id`` it answers.
    """

    role: Role
    content: str = ""
    tool_calls: list[ToolCall] = Field(default_factory=list)
    tool_call_id: Id | None = None
    name: str | None = None  # tool name, for role == "tool"

    @model_validator(mode="after")
    def _shape(self) -> Self:
        if self.tool_calls and self.role != "assistant":
            raise ValueError("only assistant messages can carry tool calls")
        if self.role == "tool" and self.tool_call_id is None:
            raise ValueError("a tool message must say which call it answers")
        return self


class ToolDefinition(AerisModel):
    """What the model is told about a tool: name, purpose and a JSON-Schema for arguments."""

    name: NonEmptyStr
    description: NonEmptyStr
    parameters: dict[str, Any]


class LLMResponse(AerisModel):
    """Either a final answer (``content``) or tool requests (``tool_calls``), never both/neither."""

    content: str | None = None
    tool_calls: list[ToolCall] = Field(default_factory=list)

    @model_validator(mode="after")
    def _one_of(self) -> Self:
        has_text = bool(self.content and self.content.strip())
        if has_text == bool(self.tool_calls):
            raise ValueError("a response is either a final answer or tool calls, not both/neither")
        return self
