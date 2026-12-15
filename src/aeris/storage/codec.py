"""Value encoding shared by writers and readers: UTC time text, JSON lists, FTS text."""

import json
import re
from datetime import UTC, datetime
from enum import Enum
from typing import Any, Generic, TypeVar

from aeris.models.common import AerisModel
from aeris.models.observation import Observation

T = TypeVar("T")


class InRun(AerisModel, Generic[T]):
    """A stored record with the run it belongs to (domain ids restart in every run)."""

    run_id: str
    item: T


def to_db_time(moment: datetime) -> str:
    """Fixed-width UTC text; lexicographic order == chronological order. Naive input is refused."""
    if moment.tzinfo is None or moment.utcoffset() is None:
        raise ValueError("refusing to store a naive datetime; timestamps must be timezone-aware")
    return moment.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%S.%fZ")


def opt_time(moment: datetime | None) -> str | None:
    return None if moment is None else to_db_time(moment)


def enum_value(value: Enum | str | None) -> str | None:
    return value.value if isinstance(value, Enum) else value


def jdump(value: Any) -> str:
    return json.dumps(value, sort_keys=True, ensure_ascii=False)


def jload(text: str) -> Any:
    return json.loads(text)


def observation_search_text(o: Observation) -> str:
    """What FTS indexes for an observation: the kind, type, attributes, action and zone words.
    Derived only from stored fields; ``None`` (unknown) contributes nothing, never a guess."""
    if o.kind.value == "empty":
        parts = ["empty observation nothing observed"]
    else:
        a = o.attributes
        parts = [
            "detection",
            enum_value(o.object_type),
            a.color,
            a.make,
            a.model,
            a.plate,
            enum_value(o.action),
            enum_value(o.visibility),
        ]
    parts.append(o.zone.value.replace("_", " "))
    return " ".join(p for p in parts if p)


_TOKEN = re.compile(r"[^\W_]+", re.UNICODE)


def fts_match_expression(text: str) -> str | None:
    """Turn free user text into a *safe* FTS5 MATCH expression (every word quoted, ANDed).

    Operators, quotes, parentheses, ``*``, ``:`` and keywords such as AND/OR/NEAR are neutralised,
    so no input can be a malformed query. Returns None when there is nothing searchable.
    """
    tokens = _TOKEN.findall(text or "")
    if not tokens:
        return None
    return " ".join('"' + t.replace('"', '""') + '"' for t in tokens)
