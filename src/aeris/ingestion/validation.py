"""Raw-record validation: turn untrusted dicts into models, collecting rejects with reasons.

A rejected record is data about the input, not a crash: bad input is an expected condition.
Each record keeps its position in the source list so problems can be traced back.
"""

from collections.abc import Iterable
from typing import Literal, TypeVar

from pydantic import BaseModel, ValidationError

from aeris.models.common import AerisModel
from aeris.models.frame import Frame
from aeris.models.telemetry import TelemetrySample

M = TypeVar("M", bound=BaseModel)


class RejectedRecord(AerisModel):
    record_type: Literal["frame", "telemetry"]
    index: int  # position in the source list (arrival order)
    record_id: str | None  # best-effort id read from the raw record
    errors: list[str]


def parse_records(
    items: Iterable[object],
    model: type[M],
    record_type: Literal["frame", "telemetry"],
    id_key: str,
) -> tuple[list[tuple[int, M]], list[RejectedRecord]]:
    """Validate each item; return ``[(source_index, model)]`` and the rejected records."""
    good: list[tuple[int, M]] = []
    rejected: list[RejectedRecord] = []
    for index, item in enumerate(items):
        try:
            good.append((index, model.model_validate(item)))
        except ValidationError as exc:
            errors = [f"{'.'.join(map(str, e['loc']))}: {e['msg']}" for e in exc.errors()]
            raw_id = item.get(id_key) if isinstance(item, dict) else None
            rejected.append(
                RejectedRecord(
                    record_type=record_type,
                    index=index,
                    record_id=None if raw_id is None else str(raw_id),
                    errors=errors,
                )
            )
    return good, rejected


def parse_frames(items: Iterable[object]) -> tuple[list[tuple[int, Frame]], list[RejectedRecord]]:
    return parse_records(items, Frame, "frame", "frame_id")


def parse_telemetry(
    items: Iterable[object],
) -> tuple[list[tuple[int, TelemetrySample]], list[RejectedRecord]]:
    return parse_records(items, TelemetrySample, "telemetry", "telemetry_id")
