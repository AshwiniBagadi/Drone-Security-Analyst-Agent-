"""Chronological ordering and late-arrival detection.

Ordering key for frames: (timestamp, sequence, frame_id). The capture timestamp is the primary key;
the drone's sequence counter breaks ties between equal timestamps; frame_id makes the order total
and therefore deterministic regardless of arrival order. Arrival order is never used to order,
only to report lateness.
"""

from collections.abc import Callable, Sequence
from datetime import datetime
from typing import TypeVar

from pydantic import BaseModel

from aeris.ingestion.models import LateRecord, RecordType
from aeris.models.frame import Frame

M = TypeVar("M", bound=BaseModel)

_NO_SEQUENCE = 1 << 62  # frames without a sequence sort after numbered ones at equal timestamps


def frame_sort_key(frame: Frame) -> tuple[datetime, int, str]:
    seq = _NO_SEQUENCE if frame.sequence is None else frame.sequence
    return (frame.timestamp, seq, frame.frame_id)


def find_late(
    accepted: Sequence[tuple[int, M]],
    id_of: Callable[[M], str],
    time_of: Callable[[M], datetime],
    record_type: RecordType,
) -> list[LateRecord]:
    """Records whose timestamp is earlier than that of a record that arrived before them.

    ``accepted`` must be in arrival order. Only accepted records count as 'prior', so a
    quarantined (conflicting) record with an absurd timestamp cannot make everything look late.
    """
    late: list[LateRecord] = []
    latest_id: str | None = None
    latest_time: datetime | None = None
    for arrival_index, record in accepted:
        t = time_of(record)
        if latest_time is not None and latest_id is not None and t < latest_time:
            late.append(
                LateRecord(
                    record_type=record_type,
                    record_id=id_of(record),
                    arrival_index=arrival_index,
                    timestamp=t,
                    latest_prior_id=latest_id,
                    latest_prior_timestamp=latest_time,
                    lateness_s=(latest_time - t).total_seconds(),
                )
            )
        if latest_time is None or t > latest_time:
            latest_id, latest_time = id_of(record), t
    return late
