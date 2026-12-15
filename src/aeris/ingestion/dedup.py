"""Duplicate and conflict detection by record id (shared by frames and telemetry).

Rules, applied per id:
- one delivery                         -> accepted
- several deliveries, all identical    -> first delivery accepted; the rest are recorded as
                                          duplicates (never as extra processed records)
- several deliveries, content differs  -> CONFLICT: every version is kept as evidence, none is
                                          accepted. Nothing is overwritten and no version is
                                          silently trusted.
Equality is full-content equality of the validated model, so a changed timestamp, zone, sequence
or description counts as a conflict.
"""

from collections.abc import Callable, Sequence
from dataclasses import dataclass
from typing import Generic, TypeVar

from pydantic import BaseModel

from aeris.ingestion.models import ConflictRecord, ConflictVersion, DuplicateRecord, RecordType

M = TypeVar("M", bound=BaseModel)


@dataclass(frozen=True)
class DedupResult(Generic[M]):  # noqa: UP046 - plain Generic keeps this readable
    accepted: list[tuple[int, M]]  # (arrival_index of first delivery, record), arrival order
    duplicates: list[DuplicateRecord]
    conflicts: list[ConflictRecord]


def dedupe(
    items: Sequence[tuple[int, M]], id_of: Callable[[M], str], record_type: RecordType
) -> DedupResult[M]:
    groups: dict[str, list[tuple[int, M]]] = {}
    for arrival_index, record in items:
        groups.setdefault(id_of(record), []).append((arrival_index, record))

    accepted: list[tuple[int, M]] = []
    duplicates: list[DuplicateRecord] = []
    conflicts: list[ConflictRecord] = []
    for record_id, versions in groups.items():
        first_index, first = versions[0]
        if all(rec == first for _, rec in versions):
            accepted.append((first_index, first))
            if len(versions) > 1:
                duplicates.append(
                    DuplicateRecord(
                        record_type=record_type,
                        record_id=record_id,
                        first_arrival_index=first_index,
                        duplicate_arrival_indexes=[i for i, _ in versions[1:]],
                    )
                )
        else:
            dumps = [rec.model_dump(mode="json") for _, rec in versions]
            differing = sorted(
                {k for d in dumps for k in d if any(o.get(k) != d.get(k) for o in dumps)}
            )
            conflicts.append(
                ConflictRecord(
                    record_type=record_type,
                    record_id=record_id,
                    versions=[
                        ConflictVersion(arrival_index=i, content=d)
                        for (i, _), d in zip(versions, dumps, strict=True)
                    ],
                    differing_fields=differing,
                )
            )
    accepted.sort(key=lambda pair: pair[0])
    return DedupResult(accepted, duplicates, conflicts)
