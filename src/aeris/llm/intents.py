"""Deterministic question understanding: a question's words -> one ``Intent`` -> tool requests.

Plain rules over normalised text; no model, no records, no I/O. It knows a fixed set of question
kinds and says ``unsupported`` for anything else, so that "not understood" can never be mistaken
for "nothing was found". It only NAMES tools and arguments: the ``ToolRegistry`` still validates
and runs them.

Three safety rules: a negated question is refused (never answered as if positive); a question
with several parts is answered in full or refused naming the part; and a filter is applied or the
question refused (two values mean either of them, one look-up each), never dropped to widen.
"""

import re
from dataclasses import dataclass, field, replace
from datetime import date, timedelta
from itertools import product
from typing import Any

SUMMARY, SUSPICIOUS, ALERTS, ALERT_EXPLAIN = "summary", "suspicious", "alerts", "alert_explain"
EVENTS, EVENT_EVIDENCE, ZONE_STATUS = "events", "event_evidence", "zone_status"
GAPS, CANDIDATES, VEHICLES = "gaps", "candidates", "vehicles"
OBSERVATIONS, FRAMES, SEARCH = "observations", "frames", "search"
UNSUPPORTED, MULTI = "unsupported", "multi"
# Kinds that are record lists, so several can be answered together.
COMBINABLE = (
    SUMMARY, SUSPICIOUS, ALERTS, EVENTS, GAPS, CANDIDATES, VEHICLES, OBSERVATIONS,
)  # fmt: skip
SUBJECT = {
    SUMMARY: "a summary",
    SUSPICIOUS: "suspicious activity",
    ALERTS: "alerts",
    ALERT_EXPLAIN: "an alert explanation",
    EVENTS: "events",
    EVENT_EVIDENCE: "event evidence",
    ZONE_STATUS: "whether a zone is empty",
    GAPS: "monitoring gaps",
    CANDIDATES: "unconfirmed activity",
    VEHICLES: "vehicles",
    OBSERVATIONS: "sightings",
    FRAMES: "video samples",
    SEARCH: "a keyword search",
}
MAX_CALLS = 20  # the agent loop runs at most five rounds of four

EXAMPLES = (
    "Summarise all security activity",
    "What alerts were raised?",
    "Were there any suspicious activities?",
    "What happened at the main gate?",
    "Show monitoring gaps",
    "Which vehicles were detected?",
)

ToolPlan = list[tuple[str, dict[str, Any]]]


@dataclass(frozen=True)
class Intent:
    kind: str
    zone: str | None = None
    time: dict[str, str] = field(default_factory=dict)  # period, or start and end
    time_of_day: str | None = None
    # One entry per combination to look up: tool arguments, "zone" included. Entries are OR-ed;
    # the arguments within one entry are AND-ed.
    variants: tuple[dict[str, Any], ...] = ()
    alert_id: str | None = None
    event_id: str | None = None
    words: tuple[str, ...] = ()
    reason: str | None = None  # why UNSUPPORTED (see ``unsupported_message``)
    detail: str | None = None  # the part of the question that could not be answered
    zones: tuple[str, ...] = ()  # every place named; empty means all zones
    scenarios: tuple[str, ...] = ()  # scenario letters named in the question
    parts: tuple["Intent", ...] = ()  # for MULTI: one per subject

    @property
    def filters(self) -> dict[str, Any]:
        """The filters when there is a single combination (the zone is in ``zone``)."""
        if len(self.variants) != 1:
            return {}
        return {k: v for k, v in self.variants[0].items() if k != "zone"}


_ZONES = (
    (r"parking(?: lot| area| bay)?", "parking_lot"),
    (r"(?:main |front )?gates?", "main_gate"),
    (r"entrance", "main_gate"),
    (r"warehouse", "warehouse"),
    (r"garage", "garage"),
)
_COLOURS = (
    "blue|red|white|black|silver|grey|gray|green|yellow|orange|brown|purple|pink|maroon|beige"
)
_MONTHS = ("jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec")
_MONTH = (
    r"(jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|june?|july?|aug(?:ust)?"
    r"|sep(?:t|tember)?|oct(?:ober)?|nov(?:ember)?|dec(?:ember)?)"
)
_ISO = r"\d{4}-\d{2}-\d{2}(?:[t ]\d{2}:\d{2}(?::\d{2})?)?"
_CLOCK = r"(\d{1,2})(?::(\d{2}))?\s*(am|pm)?"
# Words that carry no subject. A question made only of these and a zone is "about that zone".
_FILLER = set(
    "a an the of in on at to near around about by from and or for with is are was were be been "
    "there any anything me show tell give list what which who when how did do does happen "
    "happened this that area zone please can you i we today yesterday where them it too also "
    "then if just only all some their those these hi hello hey thanks thank ok".split()
)
_MODIFIERS = set(
    "main front lot parking high medium low urgent critical serious top new acknowledged resolved "
    "blue red white black silver grey gray green yellow orange brown morning week last past days "
    "between until am pm priority severity status colour color unresolved open active "
    "outstanding severe minor purple pink maroon beige".split()
)
_NEGATION = (
    r"\b(no|not|non|none|never|neither|nor|without|except\w*|exclud\w*|nothing|nobody|noone|cannot|"
    r"besides|unless|minus|outside|ignor\w*|omit\w*|skip\w*|hide|zero|lack\w*|free (of|from)|"
    r"clear of|unaffected|other than|apart from|rather than|instead of|"
    r"but|leav\w+ out|dont|doesnt|didnt|isnt|arent|wasnt|werent|"
    r"hasnt|havent|hadnt|wont|cant)\b|n't\b"
)
_NOUNS = (  # two of these in one clause: one would be dropped
    ("alerts", r"\b(alerts?|alarms?|warnings?|violations?)\b"),
    ("vehicles", r"\b(vehicles?|suvs?|cars?|trucks?|lorr(y|ies)|vans?)\b"),
    ("monitoring gaps", r"\b(gaps?|blind spots?)\b"),
    ("unconfirmed activity", r"\b(possible|candidates?|unconfirmed)\b"),
    ("whether a zone is empty", r"\b(empty|vacant|occupied)\b"),
    ("suspicious activity", r"\b(suspicious\w*|incidents?|intru\w*)\b"),
)
_SPLIT = (
    r"(?:[,;&?!]|\.(?=\s|$)|\b(?:and|or|plus|also|then|as well as|along with|together with|"
    r"versus|vs)\b)"
)
_SEARCH_DROP = _FILLER | set(
    "search find look up mention mentions mentioning mentioned contain containing keyword record "
    "records frame frames footage video sample samples morning week last all".split()
)


def normalise(question: str) -> str:
    q = question.lower().replace("’", "'")
    q = re.sub(r"\bcar[- ]park\b", "parking lot", q)  # a place, not a vehicle
    q = re.sub(r"\bwhat's\b", "what is", q)
    q = re.sub(r"[?!,;\"()]+|\.(?=\s|$)", " ", q)
    return " ".join(q.split())


def classify(question: str, today: str | None = None) -> Intent:
    """``today``: the property date of the reference time (needed only for clock-only times)."""
    scenarios, text, unclear = _scenarios(question.lower().replace("\u2019", "'"))
    if unclear:  # never search everything when a particular scenario was meant
        return Intent(UNSUPPORTED, reason="scenario", scenarios=scenarios)
    intent = _whole(text, today)
    one_moment = intent.kind == ZONE_STATUS and intent.zone is not None
    if intent.time_of_day and not one_moment and intent.kind != UNSUPPORTED:
        intent = Intent(UNSUPPORTED, reason="time")  # never answer for all times instead
    if len(plan(intent)) > MAX_CALLS:
        intent = Intent(UNSUPPORTED, reason="combination", detail="that many subjects and places")
    return replace(intent, scenarios=scenarios)


def _whole(text: str, today: str | None) -> Intent:
    q = normalise(text)
    if not re.search(r"[a-z0-9]", q):
        return Intent(UNSUPPORTED)
    if re.match(
        r"(?:please |can you |could you |will you )?"
        r"(delete|remove|erase|acknowledge|resolve|dismiss|close|change|update)\b",
        q,
    ):
        return Intent(UNSUPPORTED, reason="action")
    if re.search(_NEGATION, q):
        return Intent(UNSUPPORTED, reason="negation")
    if re.search(
        r"\b(tonight|last night|this (afternoon|evening)|last month|this week|this month|recently|"
        r"(last|past) (\d+ |few )?(minute|hour)s?)\b",
        q,
    ) or _several_times(q):
        return Intent(UNSUPPORTED, reason="time")
    if len(set(re.findall(r"\b(?:alr|ev)-\d+\b", q))) > 1:
        return Intent(UNSUPPORTED, reason="ids")

    time, clock = _time(q, today)
    clauses = _clauses(text)
    parts = []
    for clause in clauses:
        part = _clause(clause)
        if part.kind == UNSUPPORTED:
            if part.reason or len(clauses) == 1:
                return part
            return Intent(UNSUPPORTED, reason="part", detail=clause)
        named = [name for name, pattern in _NOUNS if re.search(pattern, clause)]
        if "alerts" in named:  # alerts are what "suspicious" asks about: nothing is dropped
            named = [n for n in named if n != "suspicious activity"]
        if len(named) > 1 and part.kind not in (FRAMES, SEARCH):
            return Intent(UNSUPPORTED, reason="combination", detail=" with ".join(named))
        parts.append(part)

    # "who entered or left the warehouse": a bare verb before the joining word shares the place
    for i in range(len(parts) - 2, -1, -1):
        short = len(clauses[i].split()) <= 3 and not re.search(r"\b(all|everything)\b", clauses[i])
        later = parts[i + 1]
        if short and parts[i].kind == later.kind and later.zones and not parts[i].zones:
            variants = tuple(
                {**v, "zone": z} for v in parts[i].variants or ({},) for z in later.zones
            )
            parts[i] = replace(parts[i], zones=later.zones, zone=later.zone, variants=variants)

    merged: dict[str, Intent] = {}
    for part in parts:
        if part.kind in merged:
            both = _merge(merged[part.kind], part)
            if both is None:  # e.g. "blue cars and trucks": is the truck blue too?
                return Intent(UNSUPPORTED, reason="filters", detail=SUBJECT[part.kind])
            merged[part.kind] = both
        else:
            merged[part.kind] = part
    subjects = [replace(p, time=time, time_of_day=clock) for p in merged.values()]
    if any(p.kind == SEARCH and (p.zones or time) for p in subjects):
        return Intent(UNSUPPORTED, reason="unused", detail="a place or time to a keyword search")
    if len(subjects) == 1:
        return subjects[0]
    if any(p.kind not in COMBINABLE for p in subjects):
        names = " and ".join(SUBJECT[p.kind] for p in subjects)
        return Intent(UNSUPPORTED, reason="combination", detail=names)
    return Intent(MULTI, time=time, time_of_day=clock, parts=tuple(subjects))


def _clause(q: str) -> Intent:
    """One subject with its filters."""
    subject = _subject(q)
    return subject if subject.kind == UNSUPPORTED else _filtered(q, subject)


def _subject(q: str) -> Intent:
    zones = tuple(dict.fromkeys(z for p, z in _ZONES if re.search(rf"\b(?:{p})\b", q)))
    if len(zones) == 4:
        zones = ()
    zone = zones[0] if len(zones) == 1 else None
    alert = re.search(r"\balr-\d+\b", q)
    event = re.search(r"\bev-\d+\b", q)
    base: dict[str, Any] = {
        "zone": zone,
        "zones": zones,
        "alert_id": alert.group().upper() if alert else None,
        "event_id": event.group().upper() if event else None,
    }

    def has(pattern: str) -> bool:
        return re.search(pattern, q) is not None

    why = has(r"\b(explain|why|evidence|proof|proves?|support\w*|justif\w*|details?|reason)\b")
    if event:
        return Intent(EVENT_EVIDENCE, **base)
    if alert or has(r"\b(alerts?|alarms?|warnings?|violations?|loiter\w*|restricted)\b"):
        kind = ALERT_EXPLAIN if alert or why else ALERTS
        return Intent(kind, **base)
    if has(r"\b(gaps?|blind spots?|missing data|coverage|outages?|offline)\b") or has(
        r"\b(interrupt\w*|did (we|you|it) miss)\b"
    ):
        return Intent(GAPS, **base)
    if has(r"\b(frames?|footage|video samples?)\b"):
        return Intent(FRAMES, words=_words(q), **base)
    if has(r"\b(empty|clear|vacant|occupied|unoccupied)\b"):
        return Intent(ZONE_STATUS, **base)
    if has(r"\b(possible|candidates?|uncertain|unconfirmed|not sure|low[- ]confidence)\b"):
        return Intent(CANDIDATES, **base)
    if has(
        r"\b(suspicious\w*|unusual|intru\w*|trespass\w*|break[- ]?ins?|threats?|incidents?)\b"
    ) or (
        has(r"\b(anything wrong|security (issue|problem|concern|breach)\w*|should (i|we) worry)\b")
    ):
        return Intent(SUSPICIOUS, **base)
    if has(r"\b(vehicles?|suvs?|cars?|trucks?|lorr(y|ies)|vans?|automobiles?|plates?)\b"):
        return Intent(VEHICLES, **base)
    if why and has(r"\b(events?|activit\w*|entry|exit)\b"):
        return Intent(EVENT_EVIDENCE, **base)
    if has(r"\bevents?\b") and not has(r"\b(summar\w*|overview|overall|recap|everything)\b"):
        return Intent(EVENTS, **base)  # events asked for by name: candidates stay out
    if has(r"\b(summar\w*|overview|overall|recap|everything|debrief|brief me|status report)\b") or (
        has(r"\b(security (report|status|activity|situation)|going on|happen\w*|activit\w*)\b")
        or has(r"\b(what about|tell me about|report on|update on|status of|anything new)\b")
        and zone
    ):
        return Intent(SUMMARY, **base)
    if has(
        r"\b(enter\w*|entry|entries|left|leav\w*|depart\w*|exit\w*|dwell|stayed|arriv\w*|events?)\b"
    ):
        return Intent(EVENTS, **base)
    if has(
        r"\b(observ\w*|sightings?|seen|saw|detect\w*|spotted|person|people|anyone|anybody)\b"
    ) or (has(r"\b(someone|somebody|visitors?|pedestrians?|inside|man|woman)\b")):
        return Intent(OBSERVATIONS, **base)
    if has(r"\b(search|find|look(?:ing)? (?:for|up)|mention\w*|containing)\b"):
        words = _words(q)
        return Intent(SEARCH, words=words, **base) if words else Intent(UNSUPPORTED)
    if zones and all(w in _FILLER or w in _MODIFIERS for w in _rest(q)):
        return Intent(SUMMARY, **base)
    return Intent(UNSUPPORTED)


def plan(intent: Intent) -> ToolPlan:
    """Every look-up the question needs, without repeats: one per filter combination."""
    if intent.kind == MULTI:
        calls = [c for part in intent.parts for c in plan(part)]
    elif intent.kind == UNSUPPORTED:
        return []
    else:
        calls = [c for v in intent.variants or ({},) for c in _plan_one(intent, v)]
    return [c for i, c in enumerate(calls) if c not in calls[:i]]


def _plan_one(intent: Intent, variant: dict[str, Any]) -> ToolPlan:
    args = {**variant, **intent.time}
    k = intent.kind
    if k == SUMMARY:
        return [
            ("get_alerts", args),
            ("get_events", args),
            ("get_candidate_events", args),
            ("get_monitoring_gaps", args),
            ("search_observations", args),
        ]
    if k == SUSPICIOUS:
        return [("get_alerts", args), ("get_candidate_events", args), ("get_monitoring_gaps", args)]
    if k in (ALERTS, ALERT_EXPLAIN):
        # a record asked for by id is looked up by time only: other words must not hide it
        return [("get_alerts", intent.time if intent.alert_id else args)]
    if k in (EVENTS, EVENT_EVIDENCE):
        return [("get_events", args)]
    if k == GAPS:
        return [("get_monitoring_gaps", args)]
    if k == CANDIDATES:
        return [("get_candidate_events", args)]
    if k == VEHICLES:
        return [("get_vehicle_history", args)]
    if k == ZONE_STATUS:
        if intent.time_of_day and intent.zone:
            day = {"period": intent.time["period"]} if "period" in intent.time else {}
            return [
                (
                    "get_location_status",
                    {"zone": intent.zone, "time_of_day": intent.time_of_day, **day},
                )
            ]
        return [("search_observations", args), ("get_monitoring_gaps", args)]
    if k == OBSERVATIONS:
        return [("search_observations", args)]
    if k == FRAMES:
        if intent.words:
            args["text"] = " ".join(intent.words)
        return [("search_frames", args)]
    if k == SEARCH:
        return [("search_text", {"text": " ".join(intent.words)})]
    return []


def mentions_filter(question: str) -> bool:
    """Whether the wording restricts the records: a value, a place, a time or an exclusion."""
    q = normalise(question)
    patterns = [pattern for choices in _VALUES.values() for pattern, _ in choices]
    patterns += [pattern for pattern, _ in (*_ZONES, *_VEHICLE_TYPES)]
    patterns += [_PERSON, _ANYONE, _NEGATION, _NOT_FILTERABLE, _MONTH, _ISO]
    patterns += [
        r"severity|priority|status|confidence|colou?r|today|yesterday|tonight|morning|afternoon|"
        r"evening|night|week|month|days?|hours?|minutes?|between|since|before|after|\d{1,2}(:\d\d|"
        r" ?[ap]m)"
    ]
    return any(re.search(rf"\b(?:{p})\b", q) for p in patterns)


# Words that ask for nothing narrower than the subject and filters already read from a question.
# Anything outside this list and the recognised values is treated as a condition we cannot apply.
_UNDERSTOOD = _FILLER | set(
    # asking and grammar
    "has have had does done will would could should may might it its as so no anything something "
    "everything anyone whether still yet ever there's here now ok okay "
    "explain why evidence proof prove proves support supports supporting justify justifies detail "
    "details reason summarise summarize summary overview overall recap debrief brief report status "
    "find search look looking up mention mentions mentioned mentioning containing contain keyword "
    "delete remove erase acknowledge resolve dismiss close change update "
    # subjects
    "security activity activities alert alerts alarm alarms warning warnings violation violations "
    "raised raise triggered event events incident incidents suspicious unusual intrusion intruded "
    "trespass trespassing threat threats break-in break-ins concern concerns issue issues problem "
    "problems wrong worry breach breaches situation going happening occurred occur recorded record "
    "records monitor monitoring monitored gap gaps blind spot spots missing data coverage outage "
    "outages offline interrupted interruption miss frame frames footage video sample samples "
    "vehicle vehicles automobile automobiles plate plates observed observation observations seen "
    "saw sighting sightings detected detection detections spotted empty clear vacant occupied "
    "unoccupied inside near around possible candidate candidates uncertain unconfirmed confirmed "
    "entry entries exit exits enter entered enters left leave leaves leaving depart departed "
    "departure departures arrive arrived arrival arrivals dwell stayed stay too long loiter "
    "loitered loitering restricted property site place zones scenario scenarios drone camera "
    "severity priority colour color "
    "many much number count come came see look check secure safe safety every again "
    "far right".split()
)


def unrecognised_words(question: str, intent: "Intent") -> list[str]:
    """Words of a question that nothing accounts for: no filter, subject, place, time or grammar.

    For a language model, which would act on them in ways that cannot be checked. It errs towards
    refusing: a word not listed counts, whether or not it would have narrowed anything.
    """
    text = _scenarios(question.lower().replace("\u2019", "'"))[1]
    q = re.sub(r"'s\b", "", normalise(text))
    patterns = [r"\b(?:alr|ev)-\d+\b"]
    if intent.time or intent.time_of_day:  # only a time that was actually read is accounted for
        day = rf"(?:\d{{1,2}}(?:st|nd|rd|th)?(?: of)? {_MONTH}|{_MONTH} \d{{1,2}}(?:st|nd|rd|th)?)"
        patterns += [
            rf"\b(?:between|from) (?:{_ISO}|{_CLOCK}) (?:and|to|until) (?:{_ISO}|{_CLOCK})",
            rf"\b{_ISO}",
            rf"\b{day}(?: \d{{4}})?\b",
            r"\b(?:today|yesterday|this morning|last week|past week)\b",
            r"\b(?:last|past) (?:7|seven) days\b",
        ]
        if intent.time_of_day:
            patterns.append(rf"\bat {_CLOCK}")
    patterns += [rf"\b(?:{p})\b" for choices in _VALUES.values() for p, _ in choices]
    patterns += [rf"\b(?:{p})\b" for p, _ in (*_ZONES, *_VEHICLE_TYPES)]
    patterns += [rf"\b(?:{_PERSON}|{_ANYONE})\b"]
    for pattern in patterns:
        q = re.sub(pattern, " ", q)
    searched = set(intent.words)  # a keyword search applies its words as they are
    unknown = [w for w in re.findall(r"[a-z0-9][a-z0-9'-]*", q) if w not in _UNDERSTOOD | searched]
    # "restricted" picks out nothing by itself: it needs a place or the entry rule to mean one
    if (
        "restricted" in q
        and not intent.zones
        and not re.search(r"\b(entry|entered|presence)\b", text)
    ):
        unknown.append("restricted")
    return list(dict.fromkeys(unknown))


def unsupported_message(intent: Intent) -> str:
    if intent.reason == "action":
        lead = "I could not tell what to look up: the analyst is read-only and changes nothing."
    elif intent.reason == "time":
        lead = (
            "I could not tell which time you mean. Use today, yesterday, this morning, a date, "
            "or 'between 23:45 and 00:10'. "
            "A single clock time works only for 'was <zone> empty at'."
        )
    elif intent.reason == "negation":
        lead = (
            "I could not tell what to leave out: the offline analyst does not read 'not', 'no', "
            "'except' or 'without' reliably, and will not answer the opposite of your question. "
            "Please ask for what you do want to see."
        )
    elif intent.reason == "part":
        lead = (
            f"I could not tell what the part '{intent.detail}' asks for, and did not answer only "
            "the rest. Ask it on its own, or leave it out."
        )
    elif intent.reason == "combination":
        lead = (
            f"I could not tell how to answer {intent.detail} in one question. Ask about them one "
            "at a time, or join separate subjects with 'and'."
        )
    elif intent.reason == "filters":
        lead = (
            f"I could not tell which filter goes with which part of your question about "
            f"{intent.detail}. Say it for each, for example 'blue cars and blue trucks'."
        )
    elif intent.reason == "unused":
        lead = (
            f"I could not tell how to apply {intent.detail}, and will not drop it and answer "
            "more broadly."
        )
    elif intent.reason == "scenario":
        lead = (
            "I could not tell which scenario you mean. There are scenarios A, B and C. Name them "
            "once and together, for example 'scenarios A and C', without 'not' or a range."
        )
    elif intent.reason == "ids":
        lead = "I could not tell which record you mean. Ask about one alert or event at a time."
    else:
        lead = (
            "I could not tell what you are asking: the offline analyst does not understand it yet."
        )
    examples = ", ".join(f"'{e}'" for e in EXAMPLES)
    return f"{lead} No records were searched. Try, for example: {examples}."


# ---------------------------------------------------------------------------------- extraction
_PERSON = r"persons?|people|man|woman|visitors?|pedestrians?"
_ANYONE = r"intruders?|someone|somebody|anyone|anybody"
_OPEN = r"unresolved|open|active|outstanding"
# asks that no look-up can express: answering without them would give more than was asked for
_NOT_FILTERABLE = (
    r"\b(?:latest|newest|most recent|earliest|oldest|first|last|only one)\s+"
    r"(?!week\b|seven\b|\d)(?:\w+\s+)?(?:alerts?|events?|vehicles?|cars?|trucks?|gaps?|sightings?|"
    r"observations?)\b"
    r"|\b(?:plate|registration)(?: number)?\s+[a-z]*\d[a-z0-9-]*"
    r"|\b(?:ford|toyota|honda|tesla|bmw|hyundai|tata|mahindra|f-?150)\b"
)
_VEHICLE_TYPES = (("suvs?", "suv"), ("cars?", "car"), ("trucks?", "truck"), ("vans?", "van"))
_VALUES: dict[str, tuple[tuple[str, Any], ...]] = {
    "status": (
        (r"unacknowledged|(?<!anything )new", "new"),
        ("acknowledged", "acknowledged"),
        ("resolved", "resolved"),
        (_OPEN, "new"),
        (_OPEN, "acknowledged"),
    ),
    "severity": (
        (r"high(?![- ]confidence)|urgent|critical|serious|severe|top", "high"),
        ("medium", "medium"),
        (r"low(?![- ]confidence)|minor", "low"),
    ),
    "rule_id": (
        ("presence", "restricted_zone_presence"),
        ("entry|entered", "restricted_zone_entry"),
        (r"loiter\w*|stayed too long", "loitering"),
    ),
    "requires_manual_review": (((r"(manual|needs?|for|awaiting) review"), True),),
    "event_type": (
        (r"enter\w*|entry|entries|arriv\w*", "zone_entry"),
        (r"left|leav\w*|depart\w*|exit\w*", "zone_exit"),
        (r"dwell\w*|stayed", "dwell"),
    ),
    "color": tuple((c, c) for c in _COLOURS.split("|")),
}
_ALLOWED = {
    ALERTS: ("status", "severity", "rule_id", "requires_manual_review"),
    ALERT_EXPLAIN: ("status", "severity", "rule_id", "requires_manual_review"),
    EVENTS: ("event_type",),
    EVENT_EVIDENCE: ("event_type",),
    VEHICLES: ("color", "object_type"),
    OBSERVATIONS: ("object_type",),
}
# words that ask for a restriction; where the subject cannot apply one, the question is refused
_RESTRICTING = ("severity", "status", "color", "event_type")


def _named(q: str, choices: tuple[tuple[str, Any], ...]) -> list[tuple[str, Any]]:
    """(word as written, value) for every value the text names."""
    found = [(re.search(rf"\b(?:{pattern})\b", q), value) for pattern, value in choices]
    return [(m.group(), value) for m, value in found if m]


def _filtered(q: str, intent: Intent) -> Intent:
    """Applies every filter the clause names, or says which one cannot be applied."""
    kind = intent.kind
    if kind in (FRAMES, SEARCH):  # their words are the filter
        return replace(intent, variants=tuple({"zone": z} for z in intent.zones))
    allowed = _ALLOWED.get(kind, ())

    def unused(word: str) -> Intent:
        return Intent(UNSUPPORTED, reason="unused", detail=f"'{word}' to {SUBJECT[kind]}")

    values: dict[str, list[Any]] = {}
    for name, choices in _VALUES.items():
        found = _named(q, choices)
        if not found:
            continue
        if name in allowed:
            values[name] = list(dict.fromkeys(value for _, value in found))
        # "entered" may already be an alert rule; a zone question has no other use for these
        elif name in _RESTRICTING and not (name == "event_type" and "rule_id" in allowed):
            return unused(found[0][0])
    if "rule_id" in allowed:
        exits = _named(q, _VALUES["event_type"][1:2])
        if exits:
            return unused(exits[0][0])

    ignored = re.search(_NOT_FILTERABLE, q)
    if ignored:
        return unused(ignored.group())

    confidence = re.search(r"\b(?:high|medium|low)[- ]confidence\b", q)
    if confidence and kind != CANDIDATES:
        return unused(confidence.group())

    person = re.search(rf"\b(?:{_PERSON})\b", q)
    vehicles = _named(q, _VEHICLE_TYPES)
    if kind == OBSERVATIONS:
        anyone = re.search(rf"\b(?:{_PERSON}|{_ANYONE})\b", q)
        types = ["person"] if anyone else []
        types += [value for _, value in vehicles]
        if types:
            values["object_type"] = types
    elif kind != ZONE_STATUS:
        if person:
            return unused(person.group())
        if vehicles and kind != VEHICLES:
            return unused(vehicles[0][0])
        if vehicles:
            values["object_type"] = [value for _, value in vehicles]

    if intent.zones:
        values["zone"] = list(intent.zones)
    seen = kind == OBSERVATIONS and (
        "object_type" in values or re.search(r"\b(seen|saw|detect\w*|spotted|sightings?)\b", q)
    )  # "all observations" also includes explicit empties
    fixed = {"kind": "detection"} if seen else {}
    combos = [dict(zip(values, c, strict=True)) for c in product(*values.values())]
    variants = tuple({**c, **fixed} for c in combos if c or fixed)
    return replace(intent, variants=variants)


def _merge(a: Intent, b: Intent) -> Intent | None:
    """Two clauses about one subject are either of the two. ``None`` if one restricts something
    the other does not, since it is then unclear whether the restriction was meant for both."""

    def dimensions(i: Intent) -> set[frozenset[str]]:
        return {frozenset(v) - {"kind"} for v in i.variants or ({},)}

    if dimensions(a) != dimensions(b):
        return None
    variants = list(a.variants)
    variants += [v for v in b.variants if v not in variants]
    zones = tuple(dict.fromkeys(a.zones + b.zones)) if a.zones and b.zones else ()
    return replace(
        a,
        zones=zones,
        zone=zones[0] if len(zones) == 1 else None,
        variants=tuple(variants),
        words=tuple(dict.fromkeys(a.words + b.words)),
    )


def _scenarios(q: str) -> tuple[tuple[str, ...], str, bool]:
    """(scenario letters named, the question without them, whether a mention was unclear)."""
    q = re.sub(
        r"(?:\b(?:in|across|for) )?\b(?:which|what|all|each|every|any|by|per|across) "
        r"(?:the )?scenarios?\b",
        " ",
        q,
    )
    joiner = (
        r"(?:\s*(?:,|&|\+|\b(?:and|or|plus|then|also|as well as|along with|together with|"
        r"vs|versus)\b))+"
    )
    pattern = (
        r"(?:\b(?:in|for|from|of|within|during) )?\b(scenarios?)[\s_-]*([abc])(?:_[a-z_]+)?\b"
        rf"((?:{joiner}\s*(?:scenario[\s_-]*[abc]\b|[bc]\b|"
        r"a\b(?=\s*(?:$|[?.!,&+]|in |at |and |today|yesterday))))*)"
    )
    matches = list(re.finditer(pattern, q))
    found: list[str] = []
    # two separate mentions ("B alerts and A vehicles") cannot be given to one subject each
    unclear = len(matches) > 1
    for m in matches:
        found += [m.group(2), *re.findall(r"\b([abc])\b", m.group(3))]
        rest = q[m.end() :]
        plural = m.group(1).endswith("s") and re.match(r"\s*(?:,|&|and\b|or\b)\s*a\b", rest)
        outside = re.match(rf"{joiner}\s*(?:[d-h]|\d)\b(?![-:])", rest)  # no such scenario
        ranged = re.match(r"\s*(?:/|-|to\b|through\b)\s*[abc]\b", rest)
        unclear = unclear or bool(plural or outside or ranged)
    text = re.sub(pattern, " ", q)
    unclear = unclear or "scenario" in text
    return tuple(dict.fromkeys(x.upper() for x in found)), text, unclear


def _clauses(text: str) -> list[str]:
    """Split at joining words. A piece that only qualifies ("warehouse", "high") is re-attached."""
    stamp = rf"(?:{_ISO}|{_CLOCK})"
    text = re.sub(rf"\b(between|from) ({stamp}) and (?={stamp})", r"\1 \2 to ", text)
    text = re.sub(r",(?= ?\d{4}\b)", " ", text)  # "January 17, 2025"
    pieces = [c for c in (normalise(p) for p in re.split(_SPLIT, text)) if c]
    out: list[str] = []
    waiting = ""
    for piece in pieces:
        words = _rest(re.sub(_ISO, " ", piece))
        if all(
            w in _FILLER or w in _MODIFIERS or re.fullmatch(rf"\d+(?:st|nd|rd|th)?|{_MONTH}", w)
            for w in words
        ):
            waiting = f"{waiting} {piece}".strip()
        else:
            out.append(f"{waiting} {piece}".strip())
            waiting = ""
    if waiting:
        if out:
            out[-1] = f"{out[-1]} {waiting}"
        else:
            out = [waiting]
    return out


def _several_times(q: str) -> bool:
    """More than one period named: answering for the first would drop the others."""
    span = rf"(?:between|from) {_ISO} (?:and|to|until) {_ISO}"
    if len(re.findall(r"\b(?:between|from) \d", q)) > 1:
        return True
    q = re.sub(span, " ", q)
    tokens = (
        r"\byesterday\b|\btoday\b|\bthis morning\b|\blast week\b"
        r"|\b(?:last|past) (?:7|seven) days\b|\bpast week\b"
        rf"|\d{{4}}-\d{{2}}-\d{{2}}|\b\d{{1,2}}(?:st|nd|rd|th)? {_MONTH}\b"
        rf"|\b{_MONTH} \d{{1,2}}\b"
    )
    return len({m.group() for m in re.finditer(tokens, q)}) > 1


def _rest(q: str) -> list[str]:
    for pattern, _ in _ZONES:
        q = re.sub(rf"\b(?:{pattern})\b", " ", q)
    return re.findall(r"[a-z0-9]+", q)


def _words(q: str) -> tuple[str, ...]:
    q = re.sub(_ISO, " ", q)
    return tuple(w for w in _rest(q) if w not in _SEARCH_DROP and len(w) > 1)[:6]


def _hhmm(hour: str, minute: str | None, half: str | None) -> str | None:
    hh, mm = int(hour), int(minute or 0)
    if half == "pm" and hh < 12:
        hh += 12
    if half == "am" and hh == 12:
        hh = 0
    return f"{hh:02d}:{mm:02d}" if hh < 24 and mm < 60 else None


def _named_date(q: str, today: str | None) -> str | None:
    m = re.search(rf"\b(\d{{1,2}})(?:st|nd|rd|th)? {_MONTH}(?: (\d{{4}}))?\b", q)
    if m:
        day, month, year = m.group(1), m.group(2), m.group(3)
    else:
        m = re.search(rf"\b{_MONTH} (\d{{1,2}})(?:st|nd|rd|th)?(?: (\d{{4}}))?\b", q)
        if not m:
            return None
        month, day, year = m.group(1), m.group(2), m.group(3)
    year = year or (today[:4] if today else None)
    if year is None:
        return None
    try:
        return date(int(year), _MONTHS.index(month[:3]) + 1, int(day)).isoformat()
    except ValueError:
        return None


def _time(q: str, today: str | None) -> tuple[dict[str, str], str | None]:
    """(tool time arguments, single clock time)."""
    span = re.search(rf"(?:between|from) ({_ISO}) (?:and|to|until) ({_ISO})", q)
    if span:
        return {k: span.group(i).replace(" ", "T").replace("t", "T") for k, i in _ENDS}, None
    stamps = re.findall(_ISO, q)
    day = None
    if stamps and len(stamps[0]) == 10:
        day = stamps[0]
    elif stamps:
        at = stamps[0].replace(" ", "T").replace("t", "T")
        return {"start": at, "end": at}, None
    day = day or _named_date(q, today)

    period = None
    if day:
        period = day
    else:
        for pattern, value in (
            (r"\byesterday\b", "yesterday"),
            (r"\bthis morning\b", "this_morning"),
            (r"\blast week\b", "last_week"),
            (r"\b(?:last|past) (?:7|seven) days\b|\bpast week\b", "last_7_days"),
            (r"\btoday\b", "today"),
        ):
            if re.search(pattern, q):
                period = value
                break

    rest = re.sub(_ISO, " ", q)
    base = day or today
    if period == "yesterday" and today:
        base = (date.fromisoformat(today) - timedelta(days=1)).isoformat()
    clocks = re.search(rf"\b(?:between|from) {_CLOCK} (?:and|to|until) {_CLOCK}(?!\d)", rest)
    if clocks and base:
        lo, hi = _hhmm(*clocks.group(1, 2, 3)), _hhmm(*clocks.group(4, 5, 6))
        if lo and hi:
            first = date.fromisoformat(base)
            if hi < lo:  # crosses midnight and ends on the reference day
                if not day and period is None:
                    first -= timedelta(days=1)
                last = first + timedelta(days=1)
            else:
                last = first
            return {"start": f"{first.isoformat()}T{lo}", "end": f"{last.isoformat()}T{hi}"}, None

    clock = None
    one = re.search(rf"\b(?:at|around) {_CLOCK}(?!\d)", rest)
    if one and (one.group(2) or one.group(3)):
        clock = _hhmm(*one.group(1, 2, 3))
    return ({"period": period} if period else {}), clock


_ENDS = (("start", 1), ("end", 2))
