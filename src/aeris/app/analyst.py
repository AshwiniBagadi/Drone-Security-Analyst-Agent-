"""Composition of the dashboard analyst: provider choice, context, one question -> one answer.

No agent, tool or provider logic lives here. The API key is read only to build a client; it is
never returned, stored or logged by this module. Nothing calls a model until ``ask`` is called.
"""

import importlib.util
import os
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, replace
from datetime import datetime
from pathlib import Path

from aeris.agent.agent import Agent
from aeris.agent.models import AgentAnswer, ToolResult
from aeris.agent.tools import ToolContext, ToolRegistry
from aeris.app import filter_guard
from aeris.app.answer_view import Records, build_records
from aeris.app.overview import observed_types
from aeris.app.scoped_history import ScopedHistory
from aeris.llm import intents
from aeris.llm.client import LLMClient
from aeris.llm.errors import LLMConfigurationError
from aeris.llm.factory import (
    ENV_PROVIDER,
    LLMSettings,
    create_llm_client,
    read_env_file,
    settings_from_env,
)
from aeris.llm.mock import MockLLMClient
from aeris.llm.models import ToolCall
from aeris.storage import AerisDatabase
from aeris.timeutil import to_local

MOCK, GEMINI = "mock", "gemini"
MAX_QUESTION = 500
# The offline mock has no token cost, so its look-ups are not cut at the model-sized defaults:
# a summary of every scenario must not silently lose the later ones.
_MOCK_LIMITS = {"max_items": 200, "max_output_chars": 400_000}


@dataclass(frozen=True)
class ProviderOptions:
    """What can be offered. Holds no secret."""

    available: tuple[str, ...]
    gemini_model: str | None = None
    gemini_problem: str | None = None  # why Gemini is not offered


@dataclass(frozen=True)
class AnalystContext:
    selection: str  # A, B, C or All
    run_ids: tuple[str, ...]
    reference: datetime
    timezone: str

    @property
    def key(self) -> tuple:
        return (self.selection, self.run_ids, self.reference)

    def describe(self) -> str:
        noun = "scenarios" if " and " in self.selection else "scenario"
        scope = "all scenarios" if self.selection == "All" else f"{noun} {self.selection}"
        local = to_local(self.reference, self.timezone).strftime("%d %b %Y %H:%M")
        return f"{scope}, records up to {local} ({self.timezone})"


def _gemini_settings(env: Mapping[str, str] | None, env_file: str | Path | None) -> LLMSettings:
    merged = dict(read_env_file(env_file)) if env_file else {}
    merged.update(os.environ if env is None else env)
    merged[ENV_PROVIDER] = GEMINI  # validate Gemini whatever the configured default is
    return settings_from_env(merged)


def provider_options(
    env: Mapping[str, str] | None = None,
    env_file: str | Path | None = None,
    *,
    demo_mode: bool = False,
) -> ProviderOptions:
    if demo_mode:  # nothing is read: no environment, no file, no key
        return ProviderOptions((MOCK,))
    try:
        settings = _gemini_settings(env, env_file)
    except LLMConfigurationError as exc:  # fixed wording, never contains the key
        return ProviderOptions((MOCK,), gemini_problem=str(exc))
    except (OSError, UnicodeError):
        return ProviderOptions((MOCK,), gemini_problem="The configuration file cannot be read.")
    if not _sdk_installed():
        return ProviderOptions((MOCK,), gemini_problem="The google-genai package is not installed.")
    return ProviderOptions((MOCK, GEMINI), gemini_model=settings.gemini_model)


def _sdk_installed() -> bool:
    try:
        return importlib.util.find_spec("google.genai") is not None
    except ModuleNotFoundError:
        return False


def make_client(
    provider: str,
    env: Mapping[str, str] | None = None,
    env_file: str | Path | None = None,
    *,
    demo_mode: bool = False,
) -> LLMClient:
    """Exactly the requested provider, or an error: never a silent substitute."""
    if provider == MOCK:
        return create_llm_client(LLMSettings(provider=MOCK))
    if demo_mode:
        raise LLMConfigurationError("Only the offline mock is available in the public demo.")
    if provider == GEMINI:
        return create_llm_client(_gemini_settings(env, env_file))
    raise LLMConfigurationError("unknown provider")


class _RecordingRegistry(ToolRegistry):
    """The same tools; keeps what they returned, so the screen can draw it from data."""

    def __init__(self) -> None:
        super().__init__()
        self.outputs: list[dict] = []

    def execute(self, call: ToolCall, ctx: ToolContext) -> ToolResult:
        result = super().execute(call, ctx)
        if result.ok:
            self.outputs.append(result.output)
        return result


class _GuardedRegistry(filter_guard.FilterGuard, _RecordingRegistry):
    """For a language model: the requested filters are enforced, and outputs are kept."""


def ask(db: AerisDatabase, context: AnalystContext, llm: LLMClient, question: str) -> AgentAnswer:
    """One independent question, answered only from the context's scope and time."""
    return ask_with_records(db, context, llm, question)[0]


def ask_with_records(
    db: AerisDatabase, context: AnalystContext, llm: LLMClient, question: str
) -> tuple[AgentAnswer, Records]:
    """The answer, plus the records behind it in structured form."""
    question = question.strip()
    if not question or len(question) > MAX_QUESTION:
        raise ValueError(f"a question needs 1 to {MAX_QUESTION} characters")
    today = to_local(context.reference, context.timezone).date().isoformat()
    intent = intents.classify(question, today)
    offline = isinstance(llm, MockLLMClient)
    run_ids = context.run_ids
    # A scenario named in the question narrows the search for every provider, before any model
    # sees anything. It can never widen the dashboard's scope.
    if intent.reason == "scenario" or (intent.scenarios and intent.reason == "negation"):
        return _refused(question, intents.unsupported_message(intents.Intent(
            intents.UNSUPPORTED, reason="scenario")))  # fmt: skip
    if intent.scenarios:
        named = {r: r.split("_")[1].upper() for r in run_ids if "_" in r}
        missing = [x for x in intent.scenarios if x not in named.values()]
        if missing:
            return _refused(
                question,
                f"I could not tell what to show for scenario {', '.join(missing)}: it is outside "
                f"the selected scope ({context.describe()}). No records were searched. Change the "
                "scenario selection and ask again.",
            )
        run_ids = tuple(r for r, letter in named.items() if letter in intent.scenarios)
    if not offline and (why := filter_guard.refusal(intent, question)):
        return _refused(question, why)
    searched = context
    if run_ids != context.run_ids:
        searched = replace(context, selection=" and ".join(intent.scenarios), run_ids=run_ids)
    note = (
        f"This conversation is limited to {searched.describe()}. Records outside that scope or "
        "later than that time do not exist for you; say so if asked about them. 'Now' and "
        "'today' mean that reference time. The data is simulated."
    )
    history = ScopedHistory(db, run_ids, context.reference)
    registry = _RecordingRegistry() if offline else _GuardedRegistry(intent)
    agent = Agent(
        llm,
        history,
        context.timezone,
        clock=lambda: context.reference,
        registry=registry,
        context=note,
        **(_MOCK_LIMITS if offline else {}),
    )
    answer = agent.ask(question)
    enforced = not offline and registry.enforcing
    if enforced and answer.status == "answered" and not registry.ran:
        return _refused(
            question,
            "I could not tell what matches your filters: the language model ran no look-up that "
            "applies them, so its reply is not shown. Ask again, or switch to Mock.",
        )
    limits = [
        f"Only {searched.describe()} was available to the analyst.",
        "An alert or event is included only once all its evidence is at or before that time.",
        *answer.limitations,
    ]
    if enforced:
        blocked = [c for c in answer.tool_calls if c.error_code == filter_guard.BLOCKED]
        if blocked:
            limits.append("A look-up that could not apply your filters was blocked.")
        if len(blocked) == sum(not c.ok for c in answer.tool_calls):  # nothing really failed
            limits = [x for x in limits if not x.startswith("Some look-ups failed")]
        if missed := registry.not_looked_up():
            limits.append(f"The model did not run: {', '.join(missed)}.")
    if any(e.kind == "alert" for e in answer.evidence):
        limits.append("Alert status is the current one, not the status at the reference time.")
    if searched is not context:
        letters = " and ".join(intent.scenarios)
        limits.insert(1, f"As the question asked, only scenario {letters} was searched.")
    records = build_records(
        registry.outputs,
        answer.evidence,
        history,
        observed_types(db, run_ids),
        intent=intent,
        focus=offline,
        run_ids=run_ids,
    )
    if not offline:
        records = replace(records, enforced=enforced, ran=tuple(registry.ran))
    return answer.model_copy(update={"limitations": limits, "llm_diagnostics": {}}), records


def _refused(question: str, text: str) -> tuple[AgentAnswer, Records]:
    """Answered without calling any model or reading any record."""
    return AgentAnswer(question=question, status="answered", text=text), Records(refused=True)


def context_for(
    selection: str, run_ids: Sequence[str], reference: datetime | None, timezone: str
) -> AnalystContext | None:
    if not run_ids or reference is None:
        return None
    return AnalystContext(selection, tuple(run_ids), reference, timezone)
