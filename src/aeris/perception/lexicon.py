"""Vocabulary and cue tables of the mock perceiver. Plain data, no logic.

Deliberately small and explicit: anything not listed is not recognised (and is reported as
unsupported or inconclusive), never guessed. Extending coverage means extending these tables.
"""

from aeris.models.common import ObjectAction, ObjectType

# Object head nouns -> ObjectType. Multi-word entries must come first (longest match wins).
OBJECT_NOUNS: dict[str, ObjectType] = {
    "pickup truck": ObjectType.TRUCK,
    "truck": ObjectType.TRUCK,
    "suv": ObjectType.SUV,
    "van": ObjectType.VAN,
    "sedan": ObjectType.CAR,
    "car": ObjectType.CAR,
    "vehicle": ObjectType.VEHICLE,
    "person": ObjectType.PERSON,
    "people": ObjectType.PERSON,
    "man": ObjectType.PERSON,
    "men": ObjectType.PERSON,
    "woman": ObjectType.PERSON,
    "women": ObjectType.PERSON,
    "individual": ObjectType.PERSON,
    "someone": ObjectType.PERSON,
}
# Plural forms (count not stated unless a number precedes them).
PLURAL_NOUNS = frozenset(
    {"trucks", "suvs", "vans", "sedans", "cars", "vehicles", "persons", "people", "men", "women"}
)
PLURAL_TO_SINGULAR = {
    "trucks": "truck",
    "suvs": "suv",
    "vans": "van",
    "sedans": "sedan",
    "cars": "car",
    "vehicles": "vehicle",
    "persons": "person",
}
# Things that are objects but have no ObjectType: kept as UNKNOWN, with a warning.
UNSUPPORTED_OBJECT_NOUNS = frozenset(
    {
        "bicycle", "bike", "motorcycle", "motorbike", "scooter", "animal", "dog", "cat",
        "drone", "box", "package", "pallet", "bag", "trailer", "forklift", "cart",
    }
)  # fmt: skip
# Wording that says "an object, identity unstated".
UNIDENTIFIED_CUES = ("something", "an object", "unidentified object", "unidentified")

COLORS = frozenset(
    {
        "red", "blue", "green", "yellow", "white", "black", "grey", "gray", "silver",
        "orange", "brown", "purple", "beige", "maroon", "gold",
    }
)  # fmt: skip
COLOR_SHADES = frozenset({"dark", "light", "bright", "pale"})
MAKES = frozenset(
    {
        "ford", "toyota", "honda", "chevrolet", "nissan", "bmw", "mercedes", "audi", "volkswagen",
        "hyundai", "kia", "tesla", "mazda", "subaru", "jeep", "dodge", "ram", "volvo", "suzuki",
        "mahindra", "tata", "isuzu",
    }
)  # fmt: skip

# Action cues (regex fragments on lower-case text, applied to the span owned by one object).
ACTION_CUES: dict[ObjectAction, tuple[str, ...]] = {
    ObjectAction.ENTERING: (
        r"\benters?\b", r"\bentering\b", r"\bentered\b", r"\binto the property\b",
    ),
    ObjectAction.EXITING: (
        r"\bexits\b", r"\bexiting\b", r"\bexited\b", r"\bleaves\b", r"\bleaving\b",
        r"\bdriving out\b", r"\bwalking out\b", r"\bout through\b",
    ),
    ObjectAction.STATIONARY: (
        r"\bparked\b", r"\bstopped\b", r"\bstanding\b", r"\bstands?\b", r"\bwaiting\b",
        r"\bstationary\b", r"\bidling\b",
    ),
    ObjectAction.MOVING: (
        r"\bwalking\b", r"\bwalks\b", r"\bpacing\b", r"\bdriving\b", r"\bdrives\b",
        r"\bmoving\b", r"\bpulling out\b", r"\bpulls out\b", r"\brunning\b", r"\bjogging\b",
    ),
}  # fmt: skip
NEGATED_CUE_PREFIX = r"(?:not|isn't|aren't|never)\s+(?:\w+\s+)?"

# A clause matching any of these says something is ABSENT, so it yields no detections.
NEGATION_PATTERNS = (
    r"\bno longer visible\b",
    r"\bnot visible\b",
    r"\bnobody\b",
    r"\bno one\b",
    r"\bnone visible\b",
    r"\bno (?:vehicles?|people|persons?|cars?|trucks?|suvs?|vans?|activity|objects?)\b",
)
# Explicit statements of emptiness (positive evidence). Required for an EMPTY frame.
EMPTY_CUES = NEGATION_PATTERNS + (r"\bclear\b", r"\bunoccupied\b", r"\bempty\b", r"\bnothing\b")

# Doubt wording: observations in the clause get a low confidence.
HEDGE_CUES = (
    r"\bmay be\b", r"\bmight be\b", r"\bcould be\b", r"\bcould also be\b", r"\bpossibly\b",
    r"\bperhaps\b", r"\bappears? to be\b", r"\bseems? to be\b", r"\bunclear\b", r"\bprobably\b",
)  # fmt: skip
# Wording for partly visible objects.
FULL_CUES = (r"\bfully visible\b", r"\bclearly visible\b")
PARTIAL_CUES = (
    r"\bpart of\b", r"\bpartially\b", r"\bpartly\b", r"\bedge of the frame\b",
    r"\bpartially obscured\b", r"\bobscured\b",
)  # fmt: skip

NUMBER_WORDS = {"two": 2, "three": 3, "four": 4, "five": 5}
# Reported confidence for hedged detections. Must stay below config uncertain_confidence_below.
HEDGED_CONFIDENCE = 0.3
