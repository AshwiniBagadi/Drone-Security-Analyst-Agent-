"""Choose the LLM provider from configuration. Mock is the default; nothing here reads a clock,
the network or the database. Secrets only come from environment variables (or an explicit
``.env`` file the caller names); they are never logged and never placed in error text."""

import os
from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from aeris.llm.client import LLMClient
from aeris.llm.errors import LLMConfigurationError
from aeris.llm.gemini import (
    DEFAULT_GEMINI_MODEL,
    INTERACTIONS_API_VERSION,
    GeminiLLMClient,
    normalize_model,
    normalize_thinking_level,
)
from aeris.llm.mock import MockLLMClient

PROVIDERS = ("mock", "gemini")
ENV_PROVIDER = "AERIS_LLM_PROVIDER"
ENV_GEMINI_KEY = "GEMINI_API_KEY"
ENV_GEMINI_MODEL = "AERIS_GEMINI_MODEL"
ENV_GEMINI_API_VERSION = "AERIS_GEMINI_API_VERSION"
ENV_GEMINI_THINKING = "AERIS_GEMINI_THINKING_LEVEL"


@dataclass(frozen=True)
class LLMSettings:
    """Validated provider settings. ``repr`` hides the key."""

    provider: str = "mock"
    gemini_api_key: str = field(default="", repr=False)
    gemini_model: str = DEFAULT_GEMINI_MODEL
    gemini_api_version: str = INTERACTIONS_API_VERSION
    gemini_thinking_level: str | None = None

    def __repr__(self) -> str:
        has_key = "set" if self.gemini_api_key else "unset"
        return (
            f"LLMSettings(provider={self.provider!r}, gemini_model={self.gemini_model!r}, "
            f"gemini_api_version={self.gemini_api_version!r}, "
            f"gemini_thinking_level={self.gemini_thinking_level!r}, "
            f"gemini_api_key=<{has_key}>)"
        )


def read_env_file(path: str | Path) -> dict[str, str]:
    """Minimal ``KEY=VALUE`` reader for a local ``.env`` (comments, blank lines, optional quotes).
    A missing file gives ``{}``. Values are returned, never printed."""
    file = Path(path)
    if not file.is_file():
        return {}
    values: dict[str, str] = {}
    for raw in file.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        value = value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in "'\"":
            value = value[1:-1]
        values[key.strip().removeprefix("export ").strip()] = value
    return values


def settings_from_env(
    env: Mapping[str, str] | None = None, *, env_file: str | Path | None = None
) -> LLMSettings:
    """Build and validate settings. Real environment variables win over ``env_file`` values."""
    merged: dict[str, str] = dict(read_env_file(env_file)) if env_file else {}
    merged.update(os.environ if env is None else env)
    provider = (merged.get(ENV_PROVIDER) or "mock").strip().lower()
    if provider not in PROVIDERS:
        raise LLMConfigurationError(
            f"{ENV_PROVIDER} must be one of {', '.join(PROVIDERS)} (got an unsupported value)."
        )
    key = (merged.get(ENV_GEMINI_KEY) or "").strip()
    model = (merged.get(ENV_GEMINI_MODEL) or "").strip() or DEFAULT_GEMINI_MODEL
    if provider == "gemini":
        if not key:
            raise LLMConfigurationError(
                f"{ENV_GEMINI_KEY} is not set (required when provider=gemini)."
            )
        model = normalize_model(model)
    version = (merged.get(ENV_GEMINI_API_VERSION) or "").strip() or INTERACTIONS_API_VERSION
    thinking = (merged.get(ENV_GEMINI_THINKING) or "").strip() or None
    if provider == "gemini":
        thinking = normalize_thinking_level(thinking)
    return LLMSettings(
        provider=provider,
        gemini_api_key=key,
        gemini_model=model,
        gemini_api_version=version,
        gemini_thinking_level=thinking,
    )


def create_llm_client(
    settings: LLMSettings | None = None, *, sdk_client: Any | None = None
) -> LLMClient:
    """Return the configured client. ``sdk_client`` lets tests inject a fake Gemini SDK."""
    settings = settings or settings_from_env()
    if settings.provider == "mock":
        return MockLLMClient()
    return GeminiLLMClient(
        settings.gemini_api_key,
        settings.gemini_model,
        api_version=settings.gemini_api_version,
        thinking_level=settings.gemini_thinking_level,
        sdk_client=sdk_client,
    )
