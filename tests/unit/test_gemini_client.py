"""Phase 10A: the Gemini adapter against a FAKE SDK (no key, no network)."""

import json

import pytest

from aeris.llm import (
    GeminiLLMClient,
    LLMConfigurationError,
    LLMProviderError,
    Message,
    ToolCall,
    ToolDefinition,
)
from aeris.llm.errors import redact
from aeris.llm.gemini import DEFAULT_GEMINI_MODEL, normalize_model, to_gemini_schema
from tests.unit.gemini_fakes import (
    SECRET,
    ConnectError,
    FakeApiError,
    FakeSdk,
    ReadTimeout,
    fcall,
    interaction,
    text,
    thought,
)

TOOL = ToolDefinition(
    name="get_alerts",
    description="Read-only alerts.",
    parameters={"type": "object", "properties": {"zone": {"type": "string"}}},
)
U = Message(role="user", content="alerts?")
SYS = Message(role="system", content="You are AERIS.")


def client(*script, **kw):
    sdk = FakeSdk(*script)
    kw.setdefault("sleep", lambda _s: None)
    return GeminiLLMClient(SECRET, "gemini-test", sdk_client=sdk, **kw), sdk


# -- construction and configuration ------------------------------------------------------------
def test_construction_uses_configured_model_and_hides_the_key():
    c, _ = client()
    assert c.model == "gemini-test" and c.name == "gemini"
    assert SECRET not in repr(c) and SECRET not in str(vars(c).get("model"))


@pytest.mark.parametrize("key", ["", "   ", None])
def test_missing_key_is_a_clear_configuration_error(key):
    with pytest.raises(LLMConfigurationError, match="GEMINI_API_KEY"):
        GeminiLLMClient(key, sdk_client=FakeSdk())


@pytest.mark.parametrize("model", ["", "bad model", "x/../y", "a;b", "m" * 200])
def test_invalid_model_is_rejected(model):
    with pytest.raises(LLMConfigurationError, match="AERIS_GEMINI_MODEL"):
        GeminiLLMClient(SECRET, model, sdk_client=FakeSdk())


def test_model_prefix_is_normalised_and_default_is_documented():
    assert normalize_model("models/gemini-3.8-flash") == "gemini-3.8-flash"
    assert DEFAULT_GEMINI_MODEL == "gemini-3.8-flash"


# -- request translation -----------------------------------------------------------------------
def test_system_user_and_tool_definitions_are_translated():
    c, sdk = client(interaction(text("hello")))
    r = c.complete([SYS, U], [TOOL])
    assert r.content == "hello" and not r.tool_calls
    (req,) = sdk.requests
    assert req["model"] == "gemini-test" and req["store"] is False and req["timeout"] == 60.0
    assert req["system_instruction"] == "You are AERIS."
    assert req["input"] == [
        {"type": "user_input", "content": [{"type": "text", "text": "alerts?"}]}
    ]
    assert req["tools"] == [
        {
            "type": "function",
            "name": "get_alerts",
            "description": "Read-only alerts.",
            "parameters": {"type": "object", "properties": {"zone": {"type": "string"}}},
        }
    ]


def test_several_system_messages_are_joined_and_none_means_no_instruction():
    c, sdk = client(interaction(text("a")), interaction(text("b")))
    c.complete([SYS, Message(role="system", content="Second."), U], [])
    assert sdk.requests[0]["system_instruction"] == "You are AERIS.\n\nSecond."
    assert "tools" not in sdk.requests[0]
    c.complete([U], [TOOL])
    assert "system_instruction" not in sdk.requests[1]


def test_schema_is_reduced_to_the_supported_subset_without_losing_enums():
    schema = {
        "$defs": {"Zone": {"enum": ["a", "b"], "title": "Zone", "type": "string"}},
        "additionalProperties": False,
        "title": "Args",
        "type": "object",
        "required": ["zone"],
        "properties": {
            "zone": {"$ref": "#/$defs/Zone", "description": "which"},
            "opt": {"anyOf": [{"type": "string"}, {"type": "null"}], "default": None, "title": "O"},
            "n": {"type": "integer", "minimum": 1, "maximum": 5, "default": 2},
            "kinds": {"type": "array", "items": {"$ref": "#/$defs/Zone"}},
        },
    }
    assert to_gemini_schema(schema) == {
        "type": "object",
        "required": ["zone"],
        "properties": {
            "zone": {"enum": ["a", "b"], "type": "string", "description": "which"},
            "opt": {"type": "string"},
            "n": {"type": "integer"},
            "kinds": {"type": "array", "items": {"enum": ["a", "b"], "type": "string"}},
        },
    }
    assert "$defs" not in json.dumps(to_gemini_schema(schema))


def test_every_real_aeris_tool_schema_converts_cleanly():
    from aeris.agent import ToolRegistry

    for d in ToolRegistry().definitions():
        out = json.dumps(to_gemini_schema(d.parameters))
        for banned in ("$ref", "$defs", "additionalProperties", "title", "default", "null"):
            assert banned not in out, (d.name, banned)


# -- responses ---------------------------------------------------------------------------------
def test_one_function_call_becomes_one_tool_call_with_its_id():
    c, _ = client(
        interaction(fcall("fc-9", "get_alerts", zone="warehouse"), status="requires_action")
    )
    r = c.complete([U], [TOOL])
    assert r.content is None
    assert r.tool_calls == [ToolCall(id="fc-9", name="get_alerts", arguments={"zone": "warehouse"})]


def test_multiple_function_calls_keep_order_and_ids():
    c, _ = client(interaction(fcall("a", "get_alerts"), fcall("b", "get_events", zone="garage")))
    r = c.complete([U], [TOOL])
    assert [(t.id, t.name) for t in r.tool_calls] == [("a", "get_alerts"), ("b", "get_events")]
    assert r.tool_calls[1].arguments == {"zone": "garage"}


def test_text_split_over_parts_is_joined_and_thoughts_never_become_answer_text():
    c, _ = client(
        interaction(
            thought(),
            {
                "type": "model_output",
                "content": [{"type": "text", "text": "A"}, {"type": "text", "text": "B"}],
            },
        )
    )
    assert c.complete([U], []).content == "AB"


def test_tool_result_round_trip_preserves_ids_and_echoes_model_steps_verbatim():
    steps = [thought("sig-xyz"), fcall("c1", "get_alerts", zone="warehouse")]
    c, sdk = client(interaction(*steps, status="requires_action"), interaction(text("done")))
    first = c.complete([SYS, U], [TOOL])
    history = [
        SYS,
        U,
        Message(role="assistant", tool_calls=first.tool_calls),
        Message(role="tool", tool_call_id="c1", name="get_alerts", content='{"ok":true}'),
    ]
    assert c.complete(history, [TOOL]).content == "done"
    sent = sdk.requests[1]["input"]
    assert [s["type"] for s in sent] == [
        "user_input",
        "thought",
        "function_call",
        "function_result",
    ]
    assert sent[1] == {"type": "thought", "signature": "sig-xyz"}  # thought signature preserved
    assert sent[2]["id"] == "c1" and sent[3]["call_id"] == "c1" and sent[3]["name"] == "get_alerts"
    assert sent[3]["result"] == [{"type": "text", "text": '{"ok":true}'}]
    assert sdk.requests[1]["system_instruction"] == "You are AERIS."


def test_parallel_results_answer_their_own_call_ids():
    c, sdk = client(interaction(fcall("a", "t1"), fcall("b", "t2")), interaction(text("ok")))
    calls = c.complete([U], [TOOL]).tool_calls
    history = [
        U,
        Message(role="assistant", tool_calls=calls),
        Message(role="tool", tool_call_id="a", content="RA"),
        Message(role="tool", tool_call_id="b", content="RB"),
    ]
    c.complete(history, [TOOL])
    results = [s for s in sdk.requests[1]["input"] if s["type"] == "function_result"]
    assert [(r["call_id"], r["name"], r["result"][0]["text"]) for r in results] == [
        ("a", "t1", "RA"),
        ("b", "t2", "RB"),
    ]


def test_multiple_rounds_each_round_sends_the_whole_history():
    c, sdk = client(
        interaction(fcall("r1", "get_alerts")),
        interaction(fcall("r2", "get_events")),
        interaction(text("final")),
    )
    h = [U]
    for cid in ("r1", "r2"):
        resp = c.complete(h, [TOOL])
        h += [
            Message(role="assistant", tool_calls=resp.tool_calls),
            Message(role="tool", tool_call_id=cid, content="{}"),
        ]
    assert c.complete(h, [TOOL]).content == "final"
    assert [len(r["input"]) for r in sdk.requests] == [1, 3, 5]
    assert [s["call_id"] for s in sdk.requests[2]["input"] if s["type"] == "function_result"] == [
        "r1",
        "r2",
    ]


def test_without_cached_steps_function_calls_are_rebuilt_explicitly():
    c, sdk = client(interaction(text("x")))
    history = [
        U,
        Message(
            role="assistant",
            content="Checking.",
            tool_calls=[ToolCall(id="z", name="get_alerts", arguments={"a": 1})],
        ),
        Message(role="tool", tool_call_id="z", content="{}"),
    ]
    c.complete(history, [TOOL])
    types = [s["type"] for s in sdk.requests[0]["input"]]
    assert types == ["user_input", "model_output", "function_call", "function_result"]
    assert sdk.requests[0]["input"][2] == {
        "type": "function_call",
        "id": "z",
        "name": "get_alerts",
        "arguments": {"a": 1},
    }


def test_edited_history_does_not_reuse_stale_cached_steps():
    c, sdk = client(interaction(fcall("c1", "get_alerts", zone="garage")), interaction(text("x")))
    c.complete([U], [TOOL])
    history = [
        U,
        Message(
            role="assistant",
            tool_calls=[ToolCall(id="c1", name="get_alerts", arguments={"zone": "warehouse"})],
        ),
        Message(role="tool", tool_call_id="c1", content="{}"),
    ]
    c.complete(history, [TOOL])
    assert sdk.requests[1]["input"][1]["arguments"] == {"zone": "warehouse"}


def test_the_callers_messages_are_never_modified():
    c, _ = client(interaction(text("x")))
    msgs = [SYS, U]
    snapshot = [m.model_dump() for m in msgs]
    c.complete(msgs, [TOOL])
    assert [m.model_dump() for m in msgs] == snapshot


# -- invalid histories -------------------------------------------------------------------------
@pytest.mark.parametrize(
    "history",
    [
        [],
        [SYS],
        [U, Message(role="assistant", content="done")],  # must end with user input / result
        [U, Message(role="tool", tool_call_id="ghost", content="{}")],
        [U, Message(role="assistant", tool_calls=[ToolCall(id="c", name="t")])],  # no result
        [
            U,
            Message(role="assistant", tool_calls=[ToolCall(id="c", name="t")]),
            Message(role="user", content="again"),
        ],
        [U, Message(role="assistant", content="  "), U],
    ],
)
def test_invalid_histories_fail_before_any_request(history):
    c, sdk = client()
    with pytest.raises(LLMProviderError) as err:
        c.complete(history, [TOOL])
    assert err.value.kind == "invalid_request" and sdk.requests == []


# -- malformed and empty -----------------------------------------------------------------------
@pytest.mark.parametrize(
    "reply",
    [
        interaction(text("x"), status="failed"),
        interaction(text("x"), status="weird"),
        object(),
        interaction(fcall("", "t")),
        interaction(fcall("i", "")),
        interaction(fcall("i", "t")).__class__,
        interaction(fcall("d", "t"), fcall("d", "t")),
        interaction({"type": "function_call", "id": "i", "name": "t", "arguments": "[1]"}),
        interaction({"type": "model_output", "error": {"code": 13}, "content": []}),
    ],
)
def test_malformed_or_failed_replies_raise_provider_errors(reply):
    c, _ = client(reply)
    with pytest.raises(LLMProviderError) as err:
        c.complete([U], [TOOL])
    assert err.value.kind in ("malformed_response", "provider")


@pytest.mark.parametrize(
    "reply",
    [
        interaction(),
        interaction(thought()),
        interaction({"type": "model_output", "content": []}),
        interaction({"type": "model_output", "content": None}),
        interaction(text("   ")),
    ],
)
def test_empty_replies_are_an_empty_response_error(reply):
    c, _ = client(reply)
    with pytest.raises(LLMProviderError) as err:
        c.complete([U], [TOOL])
    assert err.value.kind == "empty_response"


def test_steps_missing_entirely_is_malformed():
    class NoSteps:
        status = "completed"

    c, _ = client(NoSteps())
    with pytest.raises(LLMProviderError) as err:
        c.complete([U], [])
    assert err.value.kind == "malformed_response"


def test_none_arguments_mean_an_empty_argument_object():
    c, _ = client(interaction({"type": "function_call", "id": "i", "name": "t", "arguments": None}))
    assert c.complete([U], [TOOL]).tool_calls[0].arguments == {}


# -- provider errors, retries, redaction -------------------------------------------------------
@pytest.mark.parametrize(
    ("exc", "kind", "calls"),
    [
        (FakeApiError(401, "nope"), "authentication", 1),
        (FakeApiError(403, "denied"), "authentication", 1),
        (
            FakeApiError(
                400, "API key not valid. Please pass a valid API key.", "INVALID_ARGUMENT"
            ),
            "authentication",
            1,
        ),
        (FakeApiError(404, "model not found"), "invalid_model", 1),
        (FakeApiError(400, "bad field"), "invalid_request", 1),
        (FakeApiError(429, "quota", "RESOURCE_EXHAUSTED"), "rate_limit", 3),
        (FakeApiError(503, "unavailable"), "provider", 3),
        (FakeApiError(504, "deadline"), "timeout", 3),
        (ReadTimeout("slow"), "timeout", 3),
        (ConnectError("no route"), "network", 3),
        (ConnectionResetError("reset"), "network", 3),
        (RuntimeError("???"), "provider", 3),
    ],
)
def test_errors_are_mapped_and_only_transient_ones_retry_a_bounded_number_of_times(
    exc, kind, calls
):
    sleeps: list[float] = []
    c, sdk = client(*[exc] * 5, sleep=sleeps.append)
    with pytest.raises(LLMProviderError) as err:
        c.complete([U], [TOOL])
    assert err.value.kind == kind and len(sdk.requests) == calls
    assert len(sleeps) == calls - 1 and all(0 < s <= 8 for s in sleeps)


def test_a_transient_failure_followed_by_success_recovers_without_duplicate_state():
    c, sdk = client(FakeApiError(429), ConnectError("x"), interaction(text("fine")))
    assert c.complete([U], [TOOL]).content == "fine" and len(sdk.requests) == 3
    assert sdk.requests[0]["input"] == sdk.requests[2]["input"]


def test_retries_can_be_disabled():
    c, sdk = client(FakeApiError(429), max_retries=0)
    with pytest.raises(LLMProviderError):
        c.complete([U], [])
    assert len(sdk.requests) == 1


def test_errors_never_contain_the_key_provider_text_or_a_traceback_cause():
    c, _ = client(FakeApiError(401, f"key {SECRET} invalid"), FakeApiError(500, f"boom {SECRET}"))
    for _ in range(2):
        with pytest.raises(LLMProviderError) as err:
            c.complete([U], [TOOL])
        e = err.value
        assert SECRET not in str(e) and SECRET not in repr(e) and SECRET not in e.user_message
        assert "key" not in e.user_message.lower().replace("api key", "")
        assert e.__cause__ is None and e.__suppress_context__


def test_redact_removes_known_and_key_shaped_secrets():
    assert SECRET not in redact(f"x {SECRET} y")
    other = "".join(("AI", "za", "-NOT-A-REAL-KEY-second-fake"))  # not the known secret
    assert other not in redact(f"k={other}")
    assert redact("a SECRETVALUE b", "SECRETVALUE") == "a [REDACTED] b"


def test_a_failed_call_leaves_the_client_usable_and_its_cache_untouched():
    c, _ = client(
        interaction(fcall("k", "get_alerts")),
        ConnectError("x"),
        interaction(text("ok")),
        max_retries=0,
    )
    first = c.complete([U], [TOOL])
    cache_before = dict(c._raw_steps)
    with pytest.raises(LLMProviderError):
        c.complete([U], [TOOL])
    assert dict(c._raw_steps) == cache_before and first.tool_calls[0].id == "k"
