"""Provider-independent LLM errors and secret redaction.

``LLMProviderError.user_message`` is a fixed, safe sentence (never provider text), so it can be
shown to an operator or logged. The original exception is deliberately not chained: SDK errors can
carry request details, and the API key must never reach a log or a traceback.
"""

import re
from collections.abc import Mapping
from typing import Literal

ErrorKind = Literal[
    "configuration",
    "authentication",
    "rate_limit",
    "timeout",
    "network",
    "provider",
    "invalid_request",
    "invalid_model",
    "empty_response",
    "malformed_response",
]

_SAFE_MESSAGES: dict[str, str] = {
    "configuration": "The language model is not configured correctly.",
    "authentication": "The language model rejected the API key (authentication failed).",
    "rate_limit": "The language model rate limit or quota was reached.",
    "timeout": "The language model did not answer in time.",
    "network": "The language model could not be reached (network error).",
    "provider": "The language model service reported an error.",
    "invalid_request": "The request to the language model was rejected as invalid.",
    "invalid_model": "The configured language model was not found or is not available.",
    "empty_response": "The language model returned an empty reply.",
    "malformed_response": "The language model returned a malformed reply.",
}

_MAX_DIAG = 300

# Google API keys start with "AIza"; also catch generic bearer-style tokens defensively.
_KEY_PATTERNS = (re.compile(r"AIza[0-9A-Za-z_\-]{20,}"), re.compile(r"(?i)bearer\s+\S+"))


class LLMError(Exception):
    """Base class for every error raised by an LLM adapter or the provider factory."""

    kind: ErrorKind = "provider"

    def __init__(
        self,
        kind: ErrorKind,
        detail: str = "",
        *,
        status_code: int | None = None,
        diagnostics: Mapping[str, str | int | float | None] | None = None,
    ) -> None:
        self.kind: ErrorKind = kind
        self.status_code = status_code
        # Operator diagnostics: sanitized, size-capped; never request contents, headers or keys.
        self.diagnostics: dict[str, str | int | float | None] = {
            k: (redact(v)[:_MAX_DIAG] if isinstance(v, str) else v)
            for k, v in (diagnostics or {}).items()
        }
        self.user_message = _SAFE_MESSAGES[kind]
        # ``detail`` is OUR OWN text (never provider text); still redacted defensively.
        self.detail = redact(detail)
        suffix = f" (HTTP {status_code})" if status_code else ""
        super().__init__(
            f"{self.user_message}{suffix}" + (f" {self.detail}" if self.detail else "")
        )


class LLMConfigurationError(LLMError):
    """The provider selection or its settings are invalid (missing key, bad provider/model)."""

    def __init__(self, detail: str) -> None:
        super().__init__("configuration", detail)


class LLMProviderError(LLMError):
    """A request to the provider failed or its reply could not be used."""


def format_diagnostics(diagnostics: Mapping[str, str | int | float | None]) -> str:
    """One safe line for logs / failure reports (values are already sanitized)."""
    return ", ".join(f"{k}={v}" for k, v in diagnostics.items() if v not in (None, ""))


def redact(text: str, *secrets: str) -> str:
    """Remove known secrets and anything shaped like an API key from ``text``."""
    for secret in secrets:
        if secret:
            text = text.replace(secret, "[REDACTED]")
    for pattern in _KEY_PATTERNS:
        text = pattern.sub("[REDACTED]", text)
    return text
