"""LLM client abstraction: provider-independent messages, the ``LLMClient`` interface, a
deterministic mock (default) and an optional Gemini adapter selected by ``create_llm_client``."""

from aeris.llm.client import LLMClient
from aeris.llm.errors import LLMConfigurationError, LLMError, LLMProviderError
from aeris.llm.factory import LLMSettings, create_llm_client, settings_from_env
from aeris.llm.gemini import GeminiLLMClient
from aeris.llm.mock import MockLLMClient
from aeris.llm.models import LLMResponse, Message, Role, ToolCall, ToolDefinition

__all__ = [
    "GeminiLLMClient",
    "LLMConfigurationError",
    "LLMError",
    "LLMProviderError",
    "LLMSettings",
    "create_llm_client",
    "settings_from_env",
    "LLMClient",
    "LLMResponse",
    "Message",
    "MockLLMClient",
    "Role",
    "ToolCall",
    "ToolDefinition",
]
