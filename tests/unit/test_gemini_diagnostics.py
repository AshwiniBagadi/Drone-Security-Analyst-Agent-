"""Phase 10A fix: root cause of the live failure, sanitized diagnostics, bounded time.

Live run: both tests failed with the generic "service reported an error" after 425 s. Causes found:
  1. The Interactions SDK raises ``google.genai._interactions_errors.APIStatusError`` subclasses
     (attribute ``status_code``; no ``code``), so EVERY HTTP error was classified "provider" and
     the useful category (401/404/429/400) was lost.
  2. "provider" is retryable, so even permanent errors (bad key, bad request, unknown model) were
     retried, and the SDK ALSO retries internally (up to 5 requests): the two policies multiplied.
  3. The SDK defaulted to API version ``v1``; Google's documented Interactions path is v1beta.
Some tests below use the REAL SDK against a loopback HTTP server (127.0.0.1, fake key, no internet).
"""

import json
import logging
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest

from aeris.llm import (
    GeminiLLMClient,
    LLMConfigurationError,
    LLMProviderError,
    Message,
    ToolCall,
    create_llm_client,
    settings_from_env,
)
from aeris.llm.errors import format_diagnostics
from aeris.llm.gemini import INTERACTIONS_API_VERSION, _classify
from tests.unit.agent_builders import agent_for
from tests.unit.gemini_fakes import SECRET, FakeApiError, FakeSdk, interaction, text
from tests.unit.storage_builders import entry_frames

U = Message(role="user", content="alerts?")


class StatusCodeError(Exception):
    """Shaped like google.genai._interactions_errors.APIStatusError (status_code, body, message)."""

    def __init__(self, status_code, message="", body=None):
        super().__init__(message)
        self.status_code, self.message, self.body = status_code, message, body


class RateLimitError(StatusCodeError):
    pass


class APITimeoutError(Exception):
    pass


class APIConnectionError(Exception):
    pass


def body(status, message):
    return {"error": {"code": 0, "status": status, "message": message}}


# -- root cause 1: the Interactions error family is understood ------------------------------------
@pytest.mark.parametrize(
    ("exc", "kind"),
    [
        (StatusCodeError(401, "x"), "authentication"),
        (StatusCodeError(403, "x"), "authentication"),
        (
            StatusCodeError(
                400, "API key not valid", body("INVALID_ARGUMENT", "API key not valid")
            ),
            "authentication",
        ),
        (StatusCodeError(404, "x"), "invalid_model"),
        (RateLimitError(429, "x"), "rate_limit"),
        (StatusCodeError(400, "x"), "invalid_request"),
        (StatusCodeError(422, "x"), "invalid_request"),
        (StatusCodeError(500, "x"), "provider"),
        (StatusCodeError(503, "x"), "provider"),
        (APITimeoutError("t"), "timeout"),
        (APIConnectionError("c"), "network"),
        (FakeApiError(429), "rate_limit"),  # the older google.genai.errors shape still works
        (ValueError("not an api error"), "provider"),
    ],
)
def test_interactions_sdk_errors_are_classified_by_status_not_lumped_into_provider(exc, kind):
    assert _classify(exc)[0] == kind


def test_permanent_errors_are_not_retried_and_keep_their_category():
    for status, kind in ((401, "authentication"), (404, "invalid_model"), (400, "invalid_request")):
        sdk = FakeSdk(*[StatusCodeError(status, "no")] * 3)
        c = GeminiLLMClient(SECRET, "m", sdk_client=sdk, sleep=lambda _s: None)
        with pytest.raises(LLMProviderError) as err:
            c.complete([U], [])
        assert err.value.kind == kind and err.value.status_code == status
        assert len(sdk.requests) == 1


# -- root cause 3: API version -------------------------------------------------------------------
def test_requests_use_the_documented_beta_api_version_and_it_is_configurable():
    sdk = FakeSdk(interaction(text("a")), interaction(text("b")))
    GeminiLLMClient(SECRET, "m", sdk_client=sdk).complete([U], [])
    assert sdk.requests[0]["api_version"] == INTERACTIONS_API_VERSION == "v1beta"
    GeminiLLMClient(SECRET, "m", sdk_client=sdk, api_version="v1").complete([U], [])
    assert sdk.requests[1]["api_version"] == "v1"
    s = settings_from_env({"AERIS_GEMINI_API_VERSION": "v1alpha"})
    assert s.gemini_api_version == "v1alpha"
    with pytest.raises(Exception, match="API version"):
        GeminiLLMClient(SECRET, "m", sdk_client=sdk, api_version="../x")


# -- diagnostics: useful, sanitized, never secrets or request contents ----------------------------
def test_failures_carry_sanitized_diagnostics_but_a_safe_user_message():
    msg = f"Invalid value at tools[3]. key={SECRET}\n  details   here " + "x" * 600
    sdk = FakeSdk(StatusCodeError(400, msg, body("INVALID_ARGUMENT", msg)))
    c = GeminiLLMClient(SECRET, "gemini-test", sdk_client=sdk, sleep=lambda _s: None)
    secret_prompt = Message(role="user", content="TOP-SECRET-USER-QUESTION")
    with pytest.raises(LLMProviderError) as err:
        c.complete([secret_prompt], [])
    e = err.value
    d = e.diagnostics
    assert d["kind"] == "invalid_request" and d["http_status"] == 400
    assert d["provider_status"] == "INVALID_ARGUMENT" and d["exception"] == "StatusCodeError"
    assert (
        d["api"] == "interactions" and d["api_version"] == "v1beta" and d["model"] == "gemini-test"
    )
    assert d["attempts"] == 1 and "Invalid value at tools[3]" in d["provider_message"]
    blob = json.dumps(d) + str(e) + repr(e) + format_diagnostics(d)
    assert SECRET not in blob and "TOP-SECRET-USER-QUESTION" not in blob
    assert len(d["provider_message"]) <= 300 and "\n" not in d["provider_message"]
    assert e.user_message == "The request to the language model was rejected as invalid."
    assert e.__cause__ is None and e.__suppress_context__


def test_unusable_replies_report_only_their_shape():
    sdk = FakeSdk(interaction({"type": "thought"}, {"type": "model_output", "content": []}))
    c = GeminiLLMClient(SECRET, "m", sdk_client=sdk)
    with pytest.raises(LLMProviderError) as err:
        c.complete([U], [])
    d = err.value.diagnostics
    assert err.value.kind == "empty_response"
    assert d["response_status"] == "completed" and d["step_types"] == "thought,model_output"


def test_each_failed_attempt_is_logged_redacted(caplog):
    sdk = FakeSdk(StatusCodeError(503, f"down {SECRET}"), StatusCodeError(401, f"bad {SECRET}"))
    c = GeminiLLMClient(SECRET, "m", sdk_client=sdk, sleep=lambda _s: None)
    with caplog.at_level(logging.WARNING, logger="aeris.llm.gemini"):
        with pytest.raises(LLMProviderError):
            c.complete([U], [])
    log = caplog.text
    assert "will retry" in log and "giving up" in log and "http_status=503" in log
    assert SECRET not in log and "[REDACTED]" in log


def test_agent_answer_exposes_diagnostics_separately_from_user_text():
    sdk = FakeSdk(
        StatusCodeError(
            404, "models/nope is not found", body("NOT_FOUND", "models/nope is not found")
        )
    )
    llm = GeminiLLMClient(SECRET, "m", sdk_client=sdk)
    agent, _, _ = agent_for(entry_frames(), llm)
    a = agent.ask("alerts?")
    assert a.status == "llm_error" and "not found or is not available" in a.text
    assert (
        a.llm_diagnostics["http_status"] == 404
        and a.llm_diagnostics["provider_status"] == "NOT_FOUND"
    )
    assert "NOT_FOUND" not in a.full_text() and SECRET not in a.model_dump_json()


# -- root cause 2 / runtime: one bounded retry policy, total deadline ------------------------------
class Ticker:
    def __init__(self):
        self.t = 0.0

    def __call__(self):
        return self.t

    def sleep(self, s):
        self.t += s


def slow_failure(ticker, seconds, exc):
    def _raise(_req):
        ticker.t += min(seconds, _req["timeout"])  # a real SDK stops at the timeout it is given
        raise exc

    return _raise


def test_total_deadline_stops_retrying_even_when_each_attempt_times_out():
    tk = Ticker()
    sdk = FakeSdk(*[slow_failure(tk, 60, APITimeoutError("t"))] * 10)
    c = GeminiLLMClient(
        SECRET, "m", sdk_client=sdk, timeout_s=60, total_timeout_s=100, max_retries=5,
        sleep=tk.sleep, clock=tk,
    )  # fmt: skip
    with pytest.raises(LLMProviderError) as err:
        c.complete([U], [])
    assert err.value.kind == "timeout"
    assert tk.t <= 100 + 1  # never far beyond the deadline
    assert [r["timeout"] for r in sdk.requests] == [60, 39]  # the 2nd attempt gets what is left


def test_worst_case_with_default_settings_is_bounded():
    tk = Ticker()
    sdk = FakeSdk(*[slow_failure(tk, 60, APITimeoutError("t"))] * 10)
    c = GeminiLLMClient(SECRET, "m", sdk_client=sdk, sleep=tk.sleep, clock=tk)
    with pytest.raises(LLMProviderError):
        c.complete([U], [])
    assert tk.t <= 125  # before the fix: (1 + retries) x SDK retries x timeout, ~7 minutes live


def test_per_request_timeout_is_passed_and_retries_stay_bounded_and_backoff_is_capped():
    sleeps = []
    sdk = FakeSdk(*[StatusCodeError(503, "x")] * 9)
    c = GeminiLLMClient(SECRET, "m", sdk_client=sdk, max_retries=4, sleep=sleeps.append)
    with pytest.raises(LLMProviderError) as err:
        c.complete([U], [])
    assert len(sdk.requests) == 5 and sleeps == [1.0, 2.0, 4.0, 8.0]
    assert err.value.diagnostics["attempts"] == 5


def test_history_and_cache_are_untouched_by_a_failed_request():
    sdk = FakeSdk(
        interaction({"type": "function_call", "id": "k", "name": "t", "arguments": {}}),
        StatusCodeError(500, "x"),
    )
    c = GeminiLLMClient(SECRET, "m", sdk_client=sdk, max_retries=0)
    first = c.complete([U], [])
    history = [
        U,
        Message(role="assistant", tool_calls=first.tool_calls),
        Message(role="tool", tool_call_id="k", content="{}"),
    ]
    snapshot = [m.model_dump() for m in history]
    cache = dict(c._raw_steps)
    with pytest.raises(LLMProviderError):
        c.complete(history, [])
    assert [m.model_dump() for m in history] == snapshot and dict(c._raw_steps) == cache
    assert isinstance(first.tool_calls[0], ToolCall)


# -- the REAL SDK against a loopback server (no key, no internet) ---------------------------------
def _err(code, status, message):
    return code, {"error": {"code": code, "status": status, "message": message}}


_OK = {
    "id": "i",
    "status": "completed",
    "steps": [{"type": "model_output", "content": [{"type": "text", "text": "hello"}]}],
}
_RESPONSES = {
    "401": _err(401, "UNAUTHENTICATED", "bad key"),
    "429": _err(429, "RESOURCE_EXHAUSTED", "quota"),
    "404": _err(404, "NOT_FOUND", "model missing"),
    "400": _err(400, "INVALID_ARGUMENT", "bad schema"),
    "500": _err(500, "INTERNAL", "boom"),
}


class _Handler(BaseHTTPRequestHandler):
    log: list = []
    mode = "ok"

    def log_message(self, *a):
        pass

    def do_POST(self):
        raw = self.rfile.read(int(self.headers.get("content-length", 0)))
        _Handler.log.append((self.path, json.loads(raw or b"{}")))
        status, payload = _RESPONSES.get(_Handler.mode, (200, _OK))
        data = json.dumps(payload).encode()
        self.send_response(status)
        self.send_header("content-type", "application/json")
        self.send_header("content-length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)


@pytest.fixture
def real_sdk_client(monkeypatch):
    pytest.importorskip("google.genai")
    server = HTTPServer(("127.0.0.1", 0), _Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    monkeypatch.setenv("GOOGLE_GEMINI_BASE_URL", f"http://127.0.0.1:{server.server_port}")
    _Handler.log = []
    sleeps = []
    client = GeminiLLMClient(
        "AIzaFAKEFAKEFAKEFAKEFAKEFAKEFAKE12345", "gemini-3.8-flash", sleep=sleeps.append
    )
    yield client, _Handler, sleeps
    server.shutdown()


def test_real_sdk_request_goes_to_the_documented_beta_path_with_the_expected_body(real_sdk_client):
    client, handler, _ = real_sdk_client
    handler.mode = "ok"
    out = client.complete([Message(role="system", content="sys"), U], [])
    assert out.content == "hello"
    path, sent = handler.log[0]
    assert path == "/v1beta/interactions"
    assert sent["model"] == "gemini-3.8-flash" and sent["store"] is False
    assert sent["system_instruction"] == "sys"
    assert sent["input"] == [
        {"type": "user_input", "content": [{"type": "text", "text": "alerts?"}]}
    ]


@pytest.mark.parametrize(
    ("mode", "kind", "requests"),
    [("401", "authentication", 1), ("404", "invalid_model", 1), ("400", "invalid_request", 1),
     ("429", "rate_limit", 3), ("500", "provider", 3)],
)  # fmt: skip
def test_real_sdk_errors_are_mapped_and_the_sdk_does_not_add_its_own_retries(
    real_sdk_client, mode, kind, requests
):
    client, handler, sleeps = real_sdk_client
    handler.mode = mode
    with pytest.raises(LLMProviderError) as err:
        client.complete([U], [])
    assert err.value.kind == kind
    assert len(handler.log) == requests  # exactly AERIS's policy (1 + 2 retries), not 5 x 3
    d = err.value.diagnostics
    assert d["http_status"] == int(mode) and d["provider_status"] and d["provider_message"]
    assert "AIzaFAKE" not in json.dumps(d) + str(err.value)
    assert len(sleeps) == requests - 1


# -- per-model request setting: thinking level ----------------------------------------------------
def test_no_generation_config_is_sent_unless_a_thinking_level_is_configured():
    sdk = FakeSdk(interaction(text("a")), interaction(text("b")))
    GeminiLLMClient(SECRET, "m", sdk_client=sdk).complete([U], [])
    assert "generation_config" not in sdk.requests[0]  # default behaviour unchanged
    s = settings_from_env(
        {
            "AERIS_LLM_PROVIDER": "gemini",
            "GEMINI_API_KEY": SECRET,
            "AERIS_GEMINI_MODEL": "gemini-3.5-flash-lite",
            "AERIS_GEMINI_THINKING_LEVEL": " Medium ",
        }
    )
    c = create_llm_client(s, sdk_client=sdk)
    c.complete([U], [])
    assert sdk.requests[1]["model"] == "gemini-3.5-flash-lite"
    assert sdk.requests[1]["generation_config"] == {"thinking_level": "medium"}


def test_an_unknown_thinking_level_is_a_configuration_error():
    env = {"AERIS_LLM_PROVIDER": "gemini", "GEMINI_API_KEY": SECRET}
    with pytest.raises(LLMConfigurationError, match="AERIS_GEMINI_THINKING_LEVEL"):
        settings_from_env({**env, "AERIS_GEMINI_THINKING_LEVEL": "maximum"})
    with pytest.raises(LLMConfigurationError):
        GeminiLLMClient(SECRET, "m", sdk_client=FakeSdk(), thinking_level="xhigh")


def test_real_sdk_sends_flash_lite_and_thinking_level_on_the_wire(real_sdk_client):
    client, handler, _ = real_sdk_client
    client.model, client.thinking_level = "gemini-3.5-flash-lite", "medium"
    handler.mode = "ok"
    client.complete([U], [])
    _, sent = handler.log[0]
    assert sent["model"] == "gemini-3.5-flash-lite"
    assert sent["generation_config"] == {"thinking_level": "medium"}
    assert not {"temperature", "top_p", "top_k"} & set(sent["generation_config"])
