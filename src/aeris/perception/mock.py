"""Deterministic rule-based perceiver (the mock backend; needs no API key or network).

Pipeline for one frame description:
1. Split into clauses at ``.``, ``;`` and ``but`` (so "A SUV is parked; nobody is visible" keeps the
   negation away from the SUV).
2. A clause that states absence ("no vehicles", "no longer visible", "nobody") yields nothing and
   counts as an emptiness statement.
3. In the other clauses every object noun is one object (numbers like "two cars" give several; a
   bare plural gives ONE low-confidence observation, since the count is unknown).
4. Per object: vehicle attributes (color / make / model / plate) come only from the words in its own
   noun phrase; the action only from explicit cues in the text that follows it; visibility from
   "part of" / "fully visible" wording; hedged wording ("may be") lowers confidence.
Nothing is guessed: whatever is not stated stays ``None``. A frame that neither describes an object
nor states emptiness is INCONCLUSIVE (no observation), never silently "empty".

Known limits (documented, tested): fixed vocabulary; no pronoun/coreference handling (the same
object mentioned twice in one frame yields two observations); person clothing is not an attribute;
an action stated BEFORE its subject is not read; the frame's zone is trusted, zone names inside
the text are ignored.
"""

import re
from dataclasses import dataclass

from aeris.models.common import ObjectAction, ObjectAttributes, ObjectType, Visibility
from aeris.models.frame import Frame
from aeris.models.observation import Observation, ObservationKind
from aeris.perception import lexicon as lx
from aeris.perception.base import (
    FramePerception,
    PerceptionStatus,
    PerceptionWarning,
    WarningCode,
)

_CLAUSE_SPLIT = re.compile(r"[;.]|\bbut\b", re.IGNORECASE)
_TOKEN = re.compile(r"[A-Za-z0-9-]+|,")
_STOP = frozenset(
    "a an the and is are was were by near next to at of in on with from beside behind toward "
    "towards into through past along between another some any still also now ,".split()
)
_VEHICLE_TYPES = frozenset(
    {ObjectType.CAR, ObjectType.SUV, ObjectType.TRUCK, ObjectType.VAN, ObjectType.VEHICLE}
)
_PLATE = re.compile(
    r"\bplate(?:\s+number)?(?:\s+(?:is|reads|of))?[:\s]+([A-Z0-9][A-Z0-9-]{3,11})\b"
)
_HEAD_WORDS = sorted(
    [*lx.OBJECT_NOUNS, *lx.PLURAL_NOUNS, *lx.UNSUPPORTED_OBJECT_NOUNS], key=len, reverse=True
)
_UNSUPPORTED_PLURALS = {f"{w}s" for w in lx.UNSUPPORTED_OBJECT_NOUNS}
_HEAD = re.compile(
    r"\b(" + "|".join([*(re.escape(w) for w in _HEAD_WORDS), *_UNSUPPORTED_PLURALS]) + r")\b",
    re.IGNORECASE,
)
_NEGATED_BEFORE = re.compile(r"(?:\bnot|n't|\bnever)\s+(?:\w+\s+)?$")


def _any(patterns: tuple[str, ...], text: str) -> bool:
    return any(re.search(p, text) for p in patterns)


@dataclass
class _Mention:
    head: str  # lower-case matched noun
    start: int
    end: int
    span_end: int = 0  # end of the text this mention "owns" (up to the next mention)


class MockPerceiver:
    name = "mock-rules-v1"

    def perceive(self, frame: Frame) -> FramePerception:
        observations: list[Observation] = []
        warnings: list[PerceptionWarning] = []
        saw_emptiness_statement = False

        clauses = [c.strip() for c in _CLAUSE_SPLIT.split(frame.description) if c.strip()]
        for clause in clauses:
            lower = clause.lower()
            if _any(lx.NEGATION_PATTERNS, lower):
                saw_emptiness_statement = True
                continue
            if _any(lx.EMPTY_CUES, lower):
                saw_emptiness_statement = True
            for spec in self._objects_in_clause(clause, lower, warnings):
                observations.append(self._observation(frame, len(observations) + 1, spec))

        if observations:
            status = PerceptionStatus.DETECTIONS
        elif saw_emptiness_statement:
            status = PerceptionStatus.EMPTY
            observations.append(
                Observation(
                    observation_id=f"OBS-{frame.frame_id}-01",
                    frame_id=frame.frame_id,
                    timestamp=frame.timestamp,
                    zone=frame.zone,
                    kind=ObservationKind.EMPTY,
                )
            )
        else:
            status = PerceptionStatus.INCONCLUSIVE
            warnings.append(
                PerceptionWarning(
                    code=WarningCode.NO_CONCLUSION,
                    message="description neither names an object nor states that the zone is "
                    "empty; no observation produced",
                )
            )
        return FramePerception(
            frame_id=frame.frame_id, status=status, observations=observations, warnings=warnings
        )

    # -- internals -----------------------------------------------------------------------------

    def _objects_in_clause(
        self, clause: str, lower: str, warnings: list[PerceptionWarning]
    ) -> list[dict]:
        hedged = _any(lx.HEDGE_CUES, lower)
        visibility = (
            Visibility.PARTIAL
            if _any(lx.PARTIAL_CUES, lower)
            else Visibility.FULL
            if _any(lx.FULL_CUES, lower)
            else None
        )
        mentions = [
            _Mention(m.group(1).lower(), m.start(), m.end()) for m in _HEAD.finditer(clause)
        ]
        for i, m in enumerate(mentions):
            m.span_end = mentions[i + 1].start if i + 1 < len(mentions) else len(clause)

        if not mentions:
            cue = next((c for c in lx.UNIDENTIFIED_CUES if c in lower), None)
            if cue is None:
                return []
            at = lower.index(cue)
            warnings.append(
                PerceptionWarning(
                    code=WarningCode.UNIDENTIFIED_OBJECT,
                    message=f"'{cue}' seen but its type is not stated; kept as unknown",
                )
            )
            action = self._action(lower[at + len(cue) :], warnings)
            return [self._spec(ObjectType.UNKNOWN, None, action, visibility, hedged, warnings)]

        specs: list[dict] = []
        for m in mentions:
            singular = lx.PLURAL_TO_SINGULAR.get(m.head, m.head)
            if singular.endswith("s") and singular[:-1] in lx.UNSUPPORTED_OBJECT_NOUNS:
                singular = singular[:-1]
            action = self._action(clause[m.end : m.span_end].lower(), warnings)
            modifiers = self._modifiers(clause[: m.start])
            count, plural_without_number = self._count(m.head, modifiers)
            if singular in lx.UNSUPPORTED_OBJECT_NOUNS:
                otype, attrs = ObjectType.UNKNOWN, None
                warnings.append(
                    PerceptionWarning(
                        code=WarningCode.UNSUPPORTED_OBJECT,
                        message=f"'{singular}' has no ObjectType; kept as unknown",
                    )
                )
            else:
                otype = lx.OBJECT_NOUNS[singular]
                attrs = self._attributes(otype, modifiers, clause, m)
            if plural_without_number:
                warnings.append(
                    PerceptionWarning(
                        code=WarningCode.COUNT_UNKNOWN,
                        message=f"plural '{m.head}' without a number; one observation emitted",
                    )
                )
            for _ in range(count):
                specs.append(
                    self._spec(
                        otype, attrs, action, visibility, hedged or plural_without_number, warnings
                    )
                )
        return specs

    @staticmethod
    def _spec(otype, attrs, action, visibility, low_confidence, warnings) -> dict:
        if low_confidence:
            warnings.append(
                PerceptionWarning(
                    code=WarningCode.HEDGED, message="uncertain wording; confidence lowered"
                )
            )
        return {
            "object_type": otype,
            "attributes": attrs or ObjectAttributes(),
            "action": action,
            "visibility": visibility,
            "confidence": lx.HEDGED_CONFIDENCE if low_confidence else None,
        }

    @staticmethod
    def _modifiers(before: str) -> list[str]:
        """Words directly before a head noun (original case), stopping at the first stop word."""
        out: list[str] = []
        for tok in reversed(_TOKEN.findall(before)):
            if tok.lower() in _STOP or len(out) >= 6:
                break
            out.append(tok)
        return list(reversed(out))

    @staticmethod
    def _count(head: str, modifiers: list[str]) -> tuple[int, bool]:
        for tok in modifiers:
            low = tok.lower()
            if low in lx.NUMBER_WORDS:
                return lx.NUMBER_WORDS[low], False
            if low.isdigit() and 2 <= int(low) <= 9:
                return int(low), False
        return 1, head in lx.PLURAL_NOUNS or head in {f"{w}s" for w in lx.UNSUPPORTED_OBJECT_NOUNS}

    @staticmethod
    def _attributes(
        otype: ObjectType, modifiers: list[str], clause: str, m: _Mention
    ) -> ObjectAttributes:
        if otype not in _VEHICLE_TYPES:
            return ObjectAttributes()  # person clothing etc. is not a supported attribute
        lowered = [t.lower() for t in modifiers]
        color = make = model = None
        for i, tok in enumerate(lowered):
            if color is None and tok in lx.COLORS:
                shade = lowered[i - 1] if i and lowered[i - 1] in lx.COLOR_SHADES else None
                color = f"{shade} {tok}" if shade else tok
            if make is None and tok in lx.MAKES:
                make = modifiers[i]
                nxt = i + 1
                if nxt < len(modifiers) and lowered[nxt] not in lx.COLORS | lx.COLOR_SHADES:
                    model = modifiers[nxt]
        plate = None
        pm = _PLATE.search(clause, m.end)
        if pm and any(ch.isdigit() for ch in pm.group(1)):
            plate = pm.group(1)
        return ObjectAttributes(color=color, make=make, model=model, plate=plate)

    @staticmethod
    def _action(span: str, warnings: list[PerceptionWarning]) -> ObjectAction | None:
        found: set[ObjectAction] = set()
        negated = False
        for action, patterns in lx.ACTION_CUES.items():
            for pattern in patterns:
                for hit in re.finditer(pattern, span):
                    if _NEGATED_BEFORE.search(span[: hit.start()]):
                        negated = True
                    else:
                        found.add(action)
        if negated:
            warnings.append(
                PerceptionWarning(
                    code=WarningCode.NEGATED_ACTION,
                    message="an action cue is negated; not interpreted",
                )
            )
        directional = found & {ObjectAction.ENTERING, ObjectAction.EXITING}
        conflict = len(directional) == 2 or bool(directional and ObjectAction.STATIONARY in found)
        if not conflict and not directional:
            conflict = {ObjectAction.STATIONARY, ObjectAction.MOVING} <= found
        if conflict:
            warnings.append(
                PerceptionWarning(
                    code=WarningCode.AMBIGUOUS_ACTION,
                    message="conflicting action cues "
                    f"{sorted(a.value for a in found)}; left unknown",
                )
            )
            return None
        if directional:  # entering/exiting is more specific than plain moving
            return next(iter(directional))
        return next(iter(found)) if found else None

    @staticmethod
    def _observation(frame: Frame, n: int, spec: dict) -> Observation:
        return Observation(
            observation_id=f"OBS-{frame.frame_id}-{n:02d}",
            frame_id=frame.frame_id,
            timestamp=frame.timestamp,
            zone=frame.zone,
            kind=ObservationKind.DETECTION,
            **spec,
        )
