"""Builders for agent tests: scripted fake models, fixed clocks, and databases to ask about."""

from datetime import UTC, datetime
from typing import Any

from aeris.agent import Agent, ToolContext
from aeris.llm.mock import MockLLMClient
from aeris.llm.models import LLMResponse, Message, ToolCall
from aeris.storage import AerisDatabase, HistoryQueries
from tests.unit.storage_builders import saved, scenario

TZ = "Asia/Kolkata"
# 2025-01-18 14:30 in Kolkata (UTC date and property date agree)
NOW = datetime(2025, 1, 18, 9, 0, tzinfo=UTC)
# 2025-01-16 20:00 UTC = 2025-01-17 01:30 in Kolkata: the UTC date and the property date differ
NOW_AFTER_LOCAL_MIDNIGHT = datetime(2025, 1, 16, 20, 0, tzinfo=UTC)


def clock(moment: datetime = NOW):
    return lambda: moment


def call(name: str, call_id: str = "c1", **arguments: Any) -> ToolCall:
    return ToolCall(id=call_id, name=name, arguments=arguments)


def ask_tools(*calls: ToolCall) -> LLMResponse:
    return LLMResponse(tool_calls=list(calls))


def say(text: str) -> LLMResponse:
    return LLMResponse(content=text)


class ScriptedLLM:
    """A fake model that replays a script. Items: a response, a callable(messages) -> response,
    an Exception to raise, or any object to return as-is (to simulate malformed replies)."""

    name = "scripted"

    def __init__(self, *script: Any) -> None:
        self.script = list(script)
        self.seen: list[list[Message]] = []
        self.tools_seen: list[Any] = []

    def complete(self, messages, tools):
        self.seen.append(list(messages))
        self.tools_seen.append(list(tools))
        if not self.script:
            raise AssertionError("the script ran out: the agent called the model again")
        item = self.script.pop(0)
        if isinstance(item, Exception):
            raise item
        return item(messages) if callable(item) else item


def last_tool_content(messages) -> str:
    return next(m.content for m in reversed(messages) if m.role == "tool")


def agent_for(frames, llm=None, *, now=NOW, **kwargs):
    db, q, p = saved(frames)
    return Agent(llm or MockLLMClient(), q, TZ, clock(now), **kwargs), q, p


def scenario_db() -> AerisDatabase:
    db = AerisDatabase()
    for name in ("scenario_a_normal", "scenario_b_security", "scenario_c_edge_cases"):
        p = scenario(name)
        db.save_run(name, p.ingestion, p.reasoning, p.alerts, p.perception)
    return db


def scenario_agent(llm=None, now=NOW_AFTER_LOCAL_MIDNIGHT, **kwargs) -> Agent:
    db = scenario_db()
    return Agent(llm or MockLLMClient(), HistoryQueries(db.conn), TZ, clock(now), **kwargs)


def tool_context(q: HistoryQueries, now: datetime = NOW, **kwargs) -> ToolContext:
    return ToolContext(q, TZ, now, **kwargs)
