"""The AI Security Analyst: its own page, and a floating button that opens it as a drawer.

The drawer is Streamlit's own ``st.dialog(position="right")``; no custom positioning. All model
and record text is shown through HTML escaping, never as Markdown. Answers are drawn by
``dashboard.screens.answers``. The conversation lives in this browser session only.
"""

from collections.abc import Mapping
from dataclasses import replace
from pathlib import Path

import streamlit as st

from aeris.app.analyst import (
    GEMINI,
    MAX_QUESTION,
    MOCK,
    AnalystContext,
    ask_with_records,
    make_client,
    provider_options,
)
from aeris.app.session import database_session
from aeris.app.settings import AppSettings
from aeris.llm.errors import LLMConfigurationError
from aeris.llm.intents import EXAMPLES
from dashboard import components as ui
from dashboard.screens import answers

MAX_HISTORY = 20  # answers kept per browser session

OPEN, HISTORY, CONTEXT, NOTICE = (
    "analyst_open",
    "analyst_history",
    "analyst_context",
    "analyst_notice",
)
PROVIDER_LABEL = {MOCK: "Mock (offline rules)", GEMINI: "Gemini"}
SUGGESTIONS = EXAMPLES  # each is a question kind the offline analyst handles


def launcher(
    settings: AppSettings,
    context: AnalystContext | None,
    env_file: Path | None = None,
    env: Mapping[str, str] | None = None,
) -> None:
    """Call once per page run. Opens nothing and calls no model until the operator asks."""
    _sync_context(context)
    with st.bottom:
        with st.container(horizontal=True, horizontal_alignment="right"):
            st.button("✦ AERIS Analyst", key="analyst_button", on_click=_set_open, args=(True,))
    if st.session_state.get(OPEN):
        _drawer(settings, context, env_file, env)


def _set_open(value: bool) -> None:
    st.session_state[OPEN] = value


def _sync_context(context: AnalystContext | None) -> None:
    """Answers belong to the scope and time they were made for: drop them when those change."""
    key = None if context is None else context.key
    if st.session_state.get(CONTEXT, key) != key and st.session_state.get(HISTORY):
        st.session_state[HISTORY] = []
        st.session_state[NOTICE] = (
            "The scenario or reference time changed, so the earlier conversation was cleared."
        )
    st.session_state[CONTEXT] = key


@st.dialog("AERIS Analyst", position="right", width="medium", on_dismiss=lambda: _set_open(False))
def _drawer(settings, context, env_file, env) -> None:
    panel(settings, context, env_file, env)


def page(
    settings: AppSettings,
    context: AnalystContext | None,
    env_file: Path | None = None,
) -> None:
    _sync_context(context)
    _set_open(False)  # the drawer and the page are the same conversation; never both
    st.html(
        ui.hero(
            "AI security analyst",
            "Ask about the recorded activity. Answers are built from stored records, with their "
            "evidence and limits.",
        )
    )
    panel(settings, context, env_file)


def panel(
    settings: AppSettings,
    context: AnalystContext | None,
    env_file: Path | None = None,
    env: Mapping[str, str] | None = None,
) -> None:
    st.caption(
        "Simulated scenario data only. Questions are independent: the analyst does not remember "
        "earlier ones."
    )
    if context is None:
        st.html(ui.empty("No scenario data in this scope, so there is nothing to ask about."))
        return
    st.html(ui.chip(f"Context: {context.describe()}", "lavender"))

    options = provider_options(env, env_file, demo_mode=settings.demo_mode)
    if st.session_state.get("analyst_provider") not in options.available:
        st.session_state["analyst_provider"] = MOCK
    provider = st.segmented_control(
        "Provider",
        list(options.available),
        key="analyst_provider",
        required=True,
        format_func=PROVIDER_LABEL.get,
    )
    if provider == GEMINI:
        st.caption(
            f"Active: Gemini · {options.gemini_model}. Your question and the retrieved simulated "
            "records are sent to Google when you submit."
        )
    else:
        st.caption(
            "Active: Mock. A fixed rule-based planner, not a language model: it recognises "
            "common security questions, like the examples. Nothing leaves this computer."
        )
    if settings.demo_mode:
        st.caption("Public demo: only the offline mock is available.")
    if options.gemini_problem:
        st.caption(f"Gemini is not available: {options.gemini_problem}")

    notice = st.session_state.pop(NOTICE, None)
    if notice:
        st.info(notice)
    history = st.session_state.setdefault(HISTORY, [])
    conversation = st.container()
    question = st.chat_input(
        "Ask about alerts, gaps, vehicles, events…", key="analyst_question", max_chars=MAX_QUESTION
    )
    examples = st.empty()
    if not history:
        with examples.container(horizontal=True):
            for i, text in enumerate(SUGGESTIONS):
                if st.button(text, key=f"analyst_suggest_{i}"):
                    question = text
    if question and question.strip():
        examples.empty()  # they are for an empty conversation
        with st.spinner("Looking up stored records…"):
            history.append(_answer(settings, context, provider, question, env_file, env))
            del history[:-MAX_HISTORY]
    with conversation:
        if not history:
            st.html(ui.empty("No questions yet. Type one below, or pick a suggestion."))
        for index, entry in enumerate(history):
            _show(entry, latest=index == len(history) - 1)
    if history:
        st.button("New chat", key="analyst_reset", on_click=_reset)


def _reset() -> None:
    st.session_state[HISTORY] = []


def _switch_to_mock() -> None:
    st.session_state["analyst_provider"] = MOCK


def _answer(settings, context, provider, question, env_file, env) -> dict:
    entry = {"question": question.strip(), "provider": provider, "context": context.describe()}
    entry["timezone"] = context.timezone
    try:
        llm = make_client(provider, env, env_file, demo_mode=settings.demo_mode)
        entry["model"] = getattr(llm, "model", llm.name)
        with database_session(settings) as db:
            entry["answer"], entry["records"] = ask_with_records(db, context, llm, question)
        searched = entry["records"].run_ids
        if searched and searched != context.run_ids:  # the question named a scenario
            letters = " and ".join(r.split("_")[1].upper() for r in searched)
            entry["context"] = replace(context, selection=letters, run_ids=searched).describe()
    except LLMConfigurationError as exc:
        entry["error"] = str(exc)
    except Exception as exc:  # noqa: BLE001 - only the type: messages may carry local details
        entry["error"] = f"The question could not be answered ({type(exc).__name__})."
    return entry


def _show(entry: dict, latest: bool) -> None:
    st.html(answers.message("You asked", entry["question"], "lavender"))
    answer = entry.get("answer")
    failed = answer is None or answer.status == "llm_error"
    if answer is None:
        st.error(entry["error"])
    else:
        mock = entry["provider"] == MOCK
        answers.render(
            answer,
            entry["records"],
            compose=mock,
            source=f"{PROVIDER_LABEL[entry['provider']]} · {entry['model']}",
            context=entry["context"],
            tz=entry["timezone"],
        )
    if failed and latest and entry["provider"] == GEMINI:
        st.button("Switch to Mock", key="analyst_to_mock", on_click=_switch_to_mock)
        st.caption("Nothing was switched automatically. Ask again after switching.")
