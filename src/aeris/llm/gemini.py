"""Gemini (Google AI Studio / Gemini Developer API) adapter behind ``LLMClient``.

API choice: the **Interactions API** (``client.interactions.create``, ``google-genai`` >= 2.3.0),
in STATELESS mode (``store=False``): AERIS owns the conversation, so we send the whole history in
``input`` on every call, exactly the pattern in Google's "Stateless function calling" docs. Google
labels the Interactions API Beta (generateContent remains the stable alternative); it was chosen
because it is the API Google currently recommends for new work and maps one-to-one onto AERIS's
messages: ``user_input`` / ``model_output`` / ``function_call`` / ``function_result`` steps.

Translation (all in this file, nothing leaks to the agent):
  AERIS Message(system)    -> ``system_instruction`` (interaction-scoped; resent on each call)
  AERIS Message(user)      -> ``user_input`` step
  AERIS Message(assistant) -> ``model_output`` step (or the model's own steps if it asked for tools)
  AERIS Message(tool)      -> ``function_result`` step (``call_id`` = the function_call ``id``)
  AERIS ToolDefinition     -> ``{"type": "function", name, description, parameters}``
  ``function_call`` step   -> AERIS ToolCall (id, name, arguments); text -> final answer

Safety properties:
  * This adapter NEVER executes a tool. It only reports the model's request; the agent loop and
    ``ToolRegistry`` validate and run (or refuse) every call. The SDK is not given Python callables,
    so it has nothing it could run automatically.
  * Errors are mapped to ``LLMProviderError`` kinds with fixed messages; provider text, request
    details and the API key never appear in them. The original exception is not chained.
  * Retries are bounded (``max_retries``) and only for transient kinds.
  * A failed call stores nothing and mutates nothing (the caller's messages are never changed).

Known provider limits, handled explicitly (see docs/CLAUDE_HANDOFF.md):
  * AERIS ``Message`` cannot carry Gemini "thought" steps or their signatures. The adapter keeps the
    model's raw steps for each tool request in a small bounded cache keyed by the call ids and
    echoes them back verbatim, as Google requires. If a history refers to calls this client never
    produced (cache miss), the ``function_call`` steps are rebuilt without thoughts; thinking
    models may reject that. This is UNVERIFIED against the live API.
  * ``LLMResponse`` is text XOR tool calls. If Gemini returns narration text together with tool
    calls, the text is not passed to the agent (it stays in the echoed raw steps) - it is not
    silently invented or merged into an answer.
  * JSON-Schema is reduced to the OpenAPI subset (``$ref`` inlined; ``additionalProperties``,
    ``title``, ``default``, numeric limits dropped; ``anyOf [X, null]`` collapsed). Constraints are
    still enforced by ``ToolRegistry`` validation, so nothing is weakened.
"""

import copy
import logging
import re
import time
from collections import OrderedDict
from collections.abc import Callable, Sequence
from typing import Any

from pydantic import ValidationError

from aeris.llm.errors import LLMConfigurationError, LLMProviderError, format_diagnostics, redact
from aeris.llm.models import LLMResponse, Message, ToolCall, ToolDefinition

_LOG = logging.getLogger("aeris.llm.gemini")
DEFAULT_GEMINI_MODEL = "gemini-3.8-flash"
INTERACTIONS_API_VERSION = "v1beta"  # the documented REST path is /v1beta/interactions
# Not every model accepts every level (the server answers 400 for an unsupported one).
THINKING_LEVELS = ("minimal", "low", "medium", "high")
MIN_SDK_VERSION = "2.3.0"  # first google-genai release with the Interactions API
_MODEL_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._\-]{0,99}$")
_SCHEMA_KEYS = {"type", "description", "properties", "required", "items", "enum", "format", "anyOf"}
_COMPLETED = {"completed", "requires_action"}
_RETRYABLE = {"rate_limit", "timeout", "network", "provider"}
_CACHE_LIMIT = 64


def normalize_model(model: str) -> str:
    """Accept ``gemini-x`` or ``models/gemini-x``; reject anything that is not a plain model id."""
    name = (model or "").strip().removeprefix("models/")
    if not _MODEL_RE.match(name):
        raise LLMConfigurationError(
            "AERIS_GEMINI_MODEL is not a valid model id (letters, digits, '.', '-', '_' only)."
        )
    return name


def normalize_thinking_level(level: str | None) -> str | None:
    """``None``/blank means "do not send it"; otherwise one of ``THINKING_LEVELS``."""
    value = (level or "").strip().lower()
    if not value:
        return None
    if value not in THINKING_LEVELS:
        raise LLMConfigurationError(
            f"AERIS_GEMINI_THINKING_LEVEL must be one of {', '.join(THINKING_LEVELS)} or empty."
        )
    return value


def to_gemini_schema(schema: dict[str, Any]) -> dict[str, Any]:
    """Reduce a Pydantic JSON-Schema to the subset Gemini function declarations accept."""
    defs = schema.get("$defs", {})

    def walk(node: Any, depth: int = 0) -> Any:
        if depth > 20:
            raise LLMProviderError("invalid_request", "tool schema is nested too deeply")
        if isinstance(node, list):
            return [walk(n, depth + 1) for n in node]
        if not isinstance(node, dict):
            return node
        if "$ref" in node:
            target = defs.get(str(node["$ref"]).rsplit("/", 1)[-1])
            if target is None:
                raise LLMProviderError("invalid_request", "tool schema has a dangling $ref")
            return walk(
                {**copy.deepcopy(target), **{k: v for k, v in node.items() if k != "$ref"}},
                depth + 1,
            )
        if "anyOf" in node:
            options = [o for o in node["anyOf"] if o.get("type") != "null"]
            if len(options) == 1:  # Optional[X] -> X (it is simply not "required")
                merged = {**walk(options[0], depth + 1)}
                if "description" in node:
                    merged["description"] = node["description"]
                return merged
        out: dict[str, Any] = {}
        for key, value in node.items():
            if key not in _SCHEMA_KEYS:
                continue
            if key == "properties":
                out[key] = {name: walk(sub, depth + 1) for name, sub in value.items()}
            elif key == "anyOf":
                out[key] = [walk(o, depth + 1) for o in value if o.get("type") != "null"]
            elif key == "items":
                out[key] = walk(value, depth + 1)
            else:
                out[key] = value
        return out

    return walk({k: v for k, v in schema.items() if k != "$defs"})


def _get(obj: Any, key: str, default: Any = None) -> Any:
    return obj.get(key, default) if isinstance(obj, dict) else getattr(obj, key, default)


def _dump(step: Any) -> dict[str, Any]:
    if isinstance(step, dict):
        return copy.deepcopy(step)
    dump = getattr(step, "model_dump", None)
    if dump is None:
        raise LLMProviderError("malformed_response", "a response step cannot be serialised")
    return dump(mode="json", exclude_none=True)


def _http_status(exc: Exception) -> int | None:
    """HTTP status from either SDK family (``code`` or ``status_code``)."""
    for attr in ("status_code", "code"):
        value = getattr(exc, attr, None)
        if isinstance(value, int) and not isinstance(value, bool):
            return value
    return None


def _provider_error_fields(exc: Exception) -> tuple[str, str]:
    """(provider status string, provider message) from an SDK error body, best effort."""
    body = getattr(exc, "body", None)
    err = body.get("error") if isinstance(body, dict) else None
    status = err.get("status") if isinstance(err, dict) else getattr(exc, "status", "")
    message = err.get("message") if isinstance(err, dict) else getattr(exc, "message", "")
    return str(status or ""), " ".join(str(message or "").split())


def _classify(exc: Exception) -> tuple[str, int | None]:
    """Map an SDK/transport exception to (kind, http status) without importing the SDK.

    The Interactions API raises ``APIStatusError`` subclasses with ``status_code`` (not the
    ``code`` of ``google.genai.errors``); both are understood. Only a genuinely unknown exception
    falls back to the generic ``provider`` kind.
    """
    code = _http_status(exc)
    if code is not None:
        pstatus, pmessage = _provider_error_fields(exc)
        text = f"{pmessage} {pstatus}".lower()
        if code in (401, 403) or "api key not valid" in text or "api_key_invalid" in text:
            return "authentication", code
        if code == 404:
            return "invalid_model", code
        if code == 429:
            return "rate_limit", code
        if code in (408, 504):
            return "timeout", code
        if code >= 500:
            return "provider", code
        return "invalid_request", code
    names = {c.__name__ for c in type(exc).__mro__}
    if names & {
        "APITimeoutError",
        "TimeoutException",
        "ReadTimeout",
        "ConnectTimeout",
        "TimeoutError",
    }:
        return "timeout", None
    if names & {
        "APIConnectionError",
        "TransportError",
        "NetworkError",
        "ConnectError",
        "ConnectionError",
        "OSError",
    }:
        return "network", None
    return "provider", None


class GeminiLLMClient:
    """``LLMClient`` for Gemini through the Gemini Developer API (API-key authentication)."""

    name = "gemini"

    def __init__(
        self,
        api_key: str,
        model: str = DEFAULT_GEMINI_MODEL,
        *,
        sdk_client: Any | None = None,
        timeout_s: float = 60.0,
        total_timeout_s: float = 120.0,
        max_retries: int = 2,
        api_version: str = INTERACTIONS_API_VERSION,
        thinking_level: str | None = None,
        sleep: Callable[[float], None] = time.sleep,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        key = (api_key or "").strip()
        if not key:
            raise LLMConfigurationError(
                "GEMINI_API_KEY is not set (required when provider=gemini)."
            )
        if max_retries < 0 or timeout_s <= 0 or total_timeout_s <= 0:
            raise LLMConfigurationError("timeouts must be positive and retries non-negative.")
        if not re.fullmatch(r"v[0-9]+(alpha|beta)?[0-9]*", api_version or ""):
            raise LLMConfigurationError("the Gemini API version must look like 'v1beta'.")
        self.api_version = api_version
        self.thinking_level = normalize_thinking_level(thinking_level)
        self.total_timeout_s = total_timeout_s
        self._clock = clock
        self.model = normalize_model(model)
        self.timeout_s = timeout_s
        self.max_retries = max_retries
        self._sleep = sleep
        self._secret = key
        self._raw_steps: OrderedDict[tuple[str, ...], list[dict[str, Any]]] = OrderedDict()
        self._sdk = sdk_client if sdk_client is not None else self._build_sdk_client(key)

    def __repr__(self) -> str:  # never show the key
        return f"GeminiLLMClient(model={self.model!r})"

    @staticmethod
    def _build_sdk_client(api_key: str) -> Any:
        try:
            from google import genai
        except ImportError:
            raise LLMConfigurationError(
                f"the 'google-genai' package (>= {MIN_SDK_VERSION}) is not installed; "
                "run: pip install -e .[gemini]"
            ) from None
        from google.genai import types

        # The SDK retries 429/5xx/timeouts itself by default (up to 5 requests). That multiplied
        # with AERIS's own retries, so it is switched off: ONE bounded retry policy lives in
        # ``_send`` (and is the one that is documented and tested).
        options = types.HttpOptions(retry_options=types.HttpRetryOptions(attempts=1))
        return genai.Client(api_key=api_key, http_options=options)

    # -- public ------------------------------------------------------------------------------
    def complete(self, messages: Sequence[Message], tools: Sequence[ToolDefinition]) -> LLMResponse:
        system, steps = self._translate(messages)
        request: dict[str, Any] = {
            "model": self.model,
            "input": steps,
            "store": False,  # stateless: AERIS owns the history
            "timeout": self.timeout_s,
        }
        if system:
            request["system_instruction"] = system
        if self.thinking_level:  # unset = the model's own default; nothing is sent
            request["generation_config"] = {"thinking_level": self.thinking_level}
        if tools:
            request["tools"] = [
                {
                    "type": "function",
                    "name": t.name,
                    "description": t.description,
                    "parameters": to_gemini_schema(t.parameters),
                }
                for t in tools
            ]
        interaction = self._send(request)
        try:
            return self._parse(interaction)
        except ValidationError:
            error = LLMProviderError("malformed_response", "invalid call or response fields")
            error.diagnostics.update(self._response_summary(interaction))
            raise error from None
        except LLMProviderError as error:
            error.diagnostics.update(self._response_summary(interaction))
            raise

    @staticmethod
    def _response_summary(interaction: Any) -> dict[str, str | int]:
        """Shape of a reply that could not be used (types only, never the content)."""
        steps = _get(interaction, "steps")
        types = (
            [str(_get(s, "type")) for s in steps[:20]] if isinstance(steps, list | tuple) else []
        )
        return {
            "response_status": str(_get(interaction, "status", ""))[:40],
            "step_types": ",".join(types),
        }

    # -- request translation -----------------------------------------------------------------
    def _translate(self, messages: Sequence[Message]) -> tuple[str, list[dict[str, Any]]]:
        system_parts: list[str] = []
        steps: list[dict[str, Any]] = []
        pending: dict[str, str] = {}  # tool call id -> name, awaiting a result
        for m in messages:
            if m.role == "system":
                if m.content.strip():
                    system_parts.append(m.content)
                continue
            if m.role == "tool":
                name = pending.pop(m.tool_call_id or "", None)
                if name is None:
                    raise LLMProviderError(
                        "invalid_request", "a tool result does not answer an outstanding call"
                    )
                steps.append(
                    {
                        "type": "function_result",
                        "name": m.name or name,
                        "call_id": m.tool_call_id,
                        "result": [{"type": "text", "text": m.content}],
                    }
                )
                continue
            if pending:
                raise LLMProviderError("invalid_request", "a tool call has no result yet")
            if m.role == "user":
                steps.append(
                    {"type": "user_input", "content": [{"type": "text", "text": m.content}]}
                )
            elif m.tool_calls:
                steps.extend(self._assistant_tool_steps(m))
                pending = {c.id: c.name for c in m.tool_calls}
            elif m.content.strip():
                steps.append(
                    {"type": "model_output", "content": [{"type": "text", "text": m.content}]}
                )
            else:
                raise LLMProviderError("invalid_request", "an empty assistant message")
        if pending:
            raise LLMProviderError("invalid_request", "a tool call has no result yet")
        if not steps or steps[-1]["type"] not in ("user_input", "function_result"):
            raise LLMProviderError("invalid_request", "the conversation must end with user input")
        return "\n\n".join(system_parts), steps

    def _assistant_tool_steps(self, m: Message) -> list[dict[str, Any]]:
        wanted = [(c.id, c.name, c.arguments) for c in m.tool_calls]
        cached = self._raw_steps.get(tuple(c.id for c in m.tool_calls))
        if cached is not None:
            have = [
                (s.get("id"), s.get("name"), s.get("arguments"))
                for s in cached
                if s.get("type") == "function_call"
            ]
            if have == wanted:
                return copy.deepcopy(cached)
        rebuilt: list[dict[str, Any]] = []
        if m.content.strip():
            rebuilt.append(
                {"type": "model_output", "content": [{"type": "text", "text": m.content}]}
            )
        rebuilt.extend(
            {"type": "function_call", "id": i, "name": n, "arguments": a} for i, n, a in wanted
        )
        return rebuilt

    # -- transport with bounded retries ------------------------------------------------------
    def _send(self, request: dict[str, Any]) -> Any:
        """Call the SDK with a per-request timeout, a total deadline and bounded retries."""
        started = self._clock()
        deadline = started + self.total_timeout_s
        attempt = 0
        while True:
            remaining = deadline - self._clock()
            if remaining <= 0:
                raise self._failure(
                    "timeout", None, None, attempt, started, "total deadline reached"
                )
            try:
                return self._sdk.interactions.create(
                    **{**request, "timeout": min(self.timeout_s, remaining)},
                    api_version=self.api_version,
                )
            except Exception as exc:  # noqa: BLE001 - mapped below, never re-raised raw
                kind, status = _classify(exc)
                attempt += 1
                backoff = min(2.0 ** (attempt - 1), 8.0)
                can_retry = (
                    kind in _RETRYABLE
                    and attempt <= self.max_retries
                    and deadline - self._clock() > backoff
                )
                _LOG.warning(
                    "gemini request failed (attempt %d, %s): %s",
                    attempt,
                    "will retry" if can_retry else "giving up",
                    format_diagnostics(self._diagnostics(exc, kind, status, attempt, started)),
                )
                if can_retry:
                    self._sleep(backoff)
                    continue
                raise self._failure(kind, status, exc, attempt, started) from None

    def _diagnostics(
        self, exc: Exception | None, kind: str, status: int | None, attempts: int, started: float
    ) -> dict[str, str | int | float | None]:
        """Sanitized facts for an operator. Never request contents, headers or the key."""
        pstatus, pmessage = _provider_error_fields(exc) if exc is not None else ("", "")
        return {
            "kind": kind,
            "exception": type(exc).__name__ if exc is not None else None,
            "http_status": status,
            "provider_status": redact(pstatus, self._secret)[:80] or None,
            "provider_message": redact(pmessage, self._secret)[:300] or None,
            "model": self.model,
            "api": "interactions",
            "api_version": self.api_version,
            "attempts": attempts,
            "elapsed_s": round(self._clock() - started, 1),
            "timeout_s": self.timeout_s,
        }

    def _failure(
        self,
        kind: str,
        status: int | None,
        exc: Exception | None,
        attempts: int,
        started: float,
        note: str = "",
    ) -> LLMProviderError:
        diag = self._diagnostics(exc, kind, status, attempts, started)
        return LLMProviderError(
            kind,  # type: ignore[arg-type]
            f"after {attempts} attempt(s). {note}".strip(),
            status_code=status,
            diagnostics=diag,
        )

    # -- response translation ----------------------------------------------------------------
    def _parse(self, interaction: Any) -> LLMResponse:
        status = str(_get(interaction, "status", "") or "")
        if status not in _COMPLETED:
            kind = (
                "provider"
                if status in ("failed", "cancelled", "budget_exceeded")
                else "malformed_response"
            )
            raise LLMProviderError(
                kind, f"interaction status '{redact(status, self._secret)[:40]}'."
            )
        steps = _get(interaction, "steps")
        if not isinstance(steps, list | tuple):
            raise LLMProviderError("malformed_response", "response has no steps list")
        calls: list[ToolCall] = []
        texts: list[str] = []
        for step in steps:
            kind = _get(step, "type")
            if kind == "function_call":
                calls.append(self._tool_call(step))
            elif kind == "model_output":
                if _get(step, "error"):
                    raise LLMProviderError("provider", "the model step reported an error")
                for part in _get(step, "content") or []:
                    if _get(part, "type") == "text" and isinstance(_get(part, "text"), str):
                        texts.append(_get(part, "text"))
        if calls:
            ids = [c.id for c in calls]
            if len(set(ids)) != len(ids):
                raise LLMProviderError("malformed_response", "duplicate function call ids")
            self._remember(tuple(ids), [_dump(s) for s in steps])
            return LLMResponse(tool_calls=calls)
        text = "".join(texts).strip()
        if not text:
            raise LLMProviderError("empty_response")
        return LLMResponse(content=text)

    @staticmethod
    def _tool_call(step: Any) -> ToolCall:
        call_id, name, args = _get(step, "id"), _get(step, "name"), _get(step, "arguments", {})
        if not isinstance(call_id, str) or not call_id.strip():
            raise LLMProviderError("malformed_response", "function call without an id")
        if not isinstance(name, str) or not name.strip():
            raise LLMProviderError("malformed_response", "function call without a name")
        if args is None:
            args = {}
        if not isinstance(args, dict):
            raise LLMProviderError(
                "malformed_response", "function call arguments are not an object"
            )
        return ToolCall(id=call_id, name=name, arguments=dict(args))

    def _remember(self, key: tuple[str, ...], steps: list[dict[str, Any]]) -> None:
        self._raw_steps[key] = steps
        while len(self._raw_steps) > _CACHE_LIMIT:
            self._raw_steps.popitem(last=False)
