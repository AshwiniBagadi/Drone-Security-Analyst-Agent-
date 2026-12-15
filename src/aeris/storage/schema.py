"""SQLite schema (version 1), kept as plain data so it can be read, tested and migrated.

Layout rules (full rationale in ``docs/CLAUDE_HANDOFF.md``):
- Every record belongs to a *run* (one persisted pipeline result, e.g. a scenario or a day).
  Domain ids (``EV-001``, ``ENT-001``) restart per run, so keys are ``(run_id, <id>)``.
- Lists of ids that are evidence (an alert's events, an event's observations ...) are *link
  tables* with an ordering column and foreign keys, so a dangling reference cannot be stored.
  JSON is used only for small flexible lists that are never joined (caveats, warnings, ...).
- Timestamps are fixed-width UTC text (``YYYY-MM-DDTHH:MM:SS.ffffffZ``): text order equals time
  order, so range filters and ORDER BY are plain comparisons.
- Candidate events live in their own table; confirmed events can never hold one.
- Full-text indexes are *external-content* FTS5 tables over the source columns (no second copy
  of the text), kept in sync by triggers that only mirror rows (no business logic).
"""

from typing import NamedTuple

SCHEMA_VERSION = 1


class Relation(NamedTuple):
    """An ordered link table ``name(run_id, owner_col, pos, target_col)`` with both foreign keys."""

    name: str
    owner: str
    owner_col: str
    target: str
    target_col: str


RELATIONS: tuple[Relation, ...] = (
    Relation("entity_observations", "entities", "entity_id", "observations", "observation_id"),
    Relation("event_entities", "events", "event_id", "entities", "entity_id"),
    Relation("event_observations", "events", "event_id", "observations", "observation_id"),
    Relation("event_frames", "events", "event_id", "frames", "frame_id"),
    Relation("event_gaps", "events", "event_id", "monitoring_gaps", "gap_id"),
    Relation("candidate_entities", "candidate_events", "candidate_id", "entities", "entity_id"),
    Relation(
        "candidate_observations",
        "candidate_events",
        "candidate_id",
        "observations",
        "observation_id",
    ),
    Relation("candidate_frames", "candidate_events", "candidate_id", "frames", "frame_id"),
    Relation("candidate_gaps", "candidate_events", "candidate_id", "monitoring_gaps", "gap_id"),
    Relation(
        "loitering_observations",
        "loitering_findings",
        "finding_id",
        "observations",
        "observation_id",
    ),
    Relation(
        "restricted_compatible_entities",
        "restricted_zone_findings",
        "finding_id",
        "entities",
        "entity_id",
    ),
    Relation(
        "restricted_entry_basis",
        "restricted_zone_findings",
        "finding_id",
        "observations",
        "observation_id",
    ),
    Relation("alert_events", "alerts", "alert_id", "events", "event_id"),
    Relation("alert_gaps", "alerts", "alert_id", "monitoring_gaps", "gap_id"),
    Relation("alert_entities", "alerts", "alert_id", "entities", "entity_id"),
    Relation("alert_observations", "alerts", "alert_id", "observations", "observation_id"),
    Relation("alert_frames", "alerts", "alert_id", "frames", "frame_id"),
    Relation("alert_compatible_entities", "alerts", "alert_id", "entities", "entity_id"),
    Relation(
        "alert_ambiguity_candidates", "alerts", "alert_id", "candidate_events", "candidate_id"
    ),
)
RELATION_BY_NAME = {r.name: r for r in RELATIONS}


def _relation_ddl(r: Relation) -> str:
    return f"""
CREATE TABLE {r.name} (
    run_id TEXT NOT NULL,
    {r.owner_col} TEXT NOT NULL,
    pos INTEGER NOT NULL,
    {r.target_col} TEXT NOT NULL,
    PRIMARY KEY (run_id, {r.owner_col}, pos),
    FOREIGN KEY (run_id, {r.owner_col}) REFERENCES {r.owner} (run_id, {r.owner_col})
        ON DELETE CASCADE,
    FOREIGN KEY (run_id, {r.target_col}) REFERENCES {r.target} (run_id, {r.target_col})
);
CREATE INDEX idx_{r.name}_target ON {r.name} (run_id, {r.target_col});"""


# (fts table, content table, indexed columns)
FTS_TABLES: tuple[tuple[str, str, tuple[str, ...]], ...] = (
    ("fts_frames", "frames", ("description",)),
    ("fts_observations", "observations", ("search_text",)),
    ("fts_events", "events", ("summary",)),
    ("fts_candidate_events", "candidate_events", ("summary",)),
    ("fts_alerts", "alerts", ("message", "reason")),
)


def _fts_ddl(fts: str, table: str, cols: tuple[str, ...]) -> str:
    names = ", ".join(cols)
    new = ", ".join(f"new.{c}" for c in cols)
    old = ", ".join(f"old.{c}" for c in cols)
    return f"""
CREATE VIRTUAL TABLE {fts} USING fts5({names}, content='{table}', content_rowid='row_id');
CREATE TRIGGER {fts}_ai AFTER INSERT ON {table} BEGIN
    INSERT INTO {fts} (rowid, {names}) VALUES (new.row_id, {new});
END;
CREATE TRIGGER {fts}_ad AFTER DELETE ON {table} BEGIN
    INSERT INTO {fts} ({fts}, rowid, {names}) VALUES ('delete', old.row_id, {old});
END;
CREATE TRIGGER {fts}_au AFTER UPDATE OF {names} ON {table} BEGIN
    INSERT INTO {fts} ({fts}, rowid, {names}) VALUES ('delete', old.row_id, {old});
    INSERT INTO {fts} (rowid, {names}) VALUES (new.row_id, {new});
END;"""


_BASE = """
CREATE TABLE runs (
    run_id TEXT PRIMARY KEY,
    label TEXT,
    content_hash TEXT NOT NULL,          -- fingerprint of the pipeline output that was saved
    schema_version INTEGER NOT NULL
);

-- ingestion ---------------------------------------------------------------------------------
CREATE TABLE frames (
    row_id INTEGER PRIMARY KEY,
    run_id TEXT NOT NULL REFERENCES runs (run_id) ON DELETE CASCADE,
    frame_id TEXT NOT NULL,
    timestamp TEXT NOT NULL,
    zone TEXT NOT NULL CHECK (zone IN ('parking_lot', 'main_gate', 'warehouse', 'garage')),
    drone_id TEXT NOT NULL,
    sequence INTEGER,
    description TEXT NOT NULL,
    telemetry_ref TEXT,                  -- the id the frame claimed; may not resolve (no FK)
    arrival_index INTEGER NOT NULL,
    out_of_order INTEGER NOT NULL CHECK (out_of_order IN (0, 1)),
    UNIQUE (run_id, frame_id)
);
CREATE INDEX idx_frames_time ON frames (timestamp);
CREATE INDEX idx_frames_zone_time ON frames (run_id, zone, timestamp);

CREATE TABLE telemetry (
    run_id TEXT NOT NULL REFERENCES runs (run_id) ON DELETE CASCADE,
    telemetry_id TEXT NOT NULL,
    timestamp TEXT NOT NULL,
    drone_id TEXT NOT NULL,
    latitude REAL, longitude REAL, altitude_m REAL, battery_pct REAL,
    zone TEXT,
    PRIMARY KEY (run_id, telemetry_id)
);
CREATE INDEX idx_telemetry_time ON telemetry (timestamp);

CREATE TABLE frame_telemetry_links (
    run_id TEXT NOT NULL,
    frame_id TEXT NOT NULL,
    method TEXT NOT NULL CHECK (method IN ('reference', 'timestamp', 'none')),
    telemetry_id TEXT,
    delta_s REAL,
    reason TEXT,
    candidate_ids TEXT NOT NULL DEFAULT '[]',   -- JSON list, only for ambiguous links
    PRIMARY KEY (run_id, frame_id),
    FOREIGN KEY (run_id, frame_id) REFERENCES frames (run_id, frame_id) ON DELETE CASCADE,
    FOREIGN KEY (run_id, telemetry_id) REFERENCES telemetry (run_id, telemetry_id)
);

CREATE TABLE frame_perception (
    run_id TEXT NOT NULL,
    frame_id TEXT NOT NULL,
    status TEXT NOT NULL CHECK (status IN ('empty', 'detections', 'inconclusive')),
    warnings TEXT NOT NULL DEFAULT '[]',        -- JSON list of {code, message}
    PRIMARY KEY (run_id, frame_id),
    FOREIGN KEY (run_id, frame_id) REFERENCES frames (run_id, frame_id) ON DELETE CASCADE
);

CREATE TABLE monitoring_gaps (
    run_id TEXT NOT NULL,
    gap_id TEXT NOT NULL,
    zone TEXT,                           -- NULL = drone-wide (zone unknown), never inferred
    start_time TEXT NOT NULL,
    end_time TEXT NOT NULL,
    reason TEXT NOT NULL,
    missing_sequences TEXT NOT NULL DEFAULT '[]',   -- JSON list of ints
    after_frame_id TEXT NOT NULL,
    before_frame_id TEXT NOT NULL,
    after_sequence INTEGER,
    before_sequence INTEGER,
    PRIMARY KEY (run_id, gap_id),
    FOREIGN KEY (run_id) REFERENCES runs (run_id) ON DELETE CASCADE,
    FOREIGN KEY (run_id, after_frame_id) REFERENCES frames (run_id, frame_id),
    FOREIGN KEY (run_id, before_frame_id) REFERENCES frames (run_id, frame_id)
);
CREATE INDEX idx_gaps_zone_time ON monitoring_gaps (run_id, zone, start_time);

CREATE TABLE ingestion_issues (
    run_id TEXT NOT NULL REFERENCES runs (run_id) ON DELETE CASCADE,
    pos INTEGER NOT NULL,
    code TEXT NOT NULL,
    severity TEXT NOT NULL,
    message TEXT NOT NULL,
    frame_ids TEXT NOT NULL DEFAULT '[]',
    telemetry_ids TEXT NOT NULL DEFAULT '[]',
    PRIMARY KEY (run_id, pos)
);

-- quarantined (conflicting) and rejected input is kept, never dropped or overwritten
CREATE TABLE ingestion_conflicts (
    run_id TEXT NOT NULL REFERENCES runs (run_id) ON DELETE CASCADE,
    record_type TEXT NOT NULL,
    record_id TEXT NOT NULL,
    differing_fields TEXT NOT NULL,
    versions TEXT NOT NULL,              -- JSON: every delivered version
    PRIMARY KEY (run_id, record_type, record_id)
);
CREATE TABLE rejected_records (
    run_id TEXT NOT NULL REFERENCES runs (run_id) ON DELETE CASCADE,
    pos INTEGER NOT NULL,
    record_type TEXT NOT NULL,
    source_index INTEGER NOT NULL,
    record_id TEXT,
    errors TEXT NOT NULL,
    PRIMARY KEY (run_id, pos)
);

-- reasoning ---------------------------------------------------------------------------------
CREATE TABLE entities (
    run_id TEXT NOT NULL REFERENCES runs (run_id) ON DELETE CASCADE,
    entity_id TEXT NOT NULL,
    object_type TEXT NOT NULL,
    color TEXT, make TEXT, model TEXT, plate TEXT,
    first_seen TEXT NOT NULL,
    last_seen TEXT NOT NULL,
    last_zone TEXT NOT NULL,
    PRIMARY KEY (run_id, entity_id)
);

CREATE TABLE observations (
    row_id INTEGER PRIMARY KEY,
    run_id TEXT NOT NULL,
    observation_id TEXT NOT NULL,
    frame_id TEXT NOT NULL,
    timestamp TEXT NOT NULL,
    zone TEXT NOT NULL,
    kind TEXT NOT NULL CHECK (kind IN ('empty', 'detection')),
    object_type TEXT,
    color TEXT, make TEXT, model TEXT, plate TEXT,
    action TEXT,
    visibility TEXT,
    confidence REAL,
    entity_id TEXT,                      -- a hypothesis, NULL when unassociated or ambiguous
    association_confidence REAL,
    search_text TEXT NOT NULL,           -- derived from the fields above, feeds FTS only
    UNIQUE (run_id, observation_id),
    FOREIGN KEY (run_id) REFERENCES runs (run_id) ON DELETE CASCADE,
    FOREIGN KEY (run_id, frame_id) REFERENCES frames (run_id, frame_id),
    FOREIGN KEY (run_id, entity_id) REFERENCES entities (run_id, entity_id)
);
CREATE INDEX idx_obs_time ON observations (timestamp);
CREATE INDEX idx_obs_zone_time ON observations (run_id, zone, timestamp);
CREATE INDEX idx_obs_type ON observations (object_type);
CREATE INDEX idx_obs_entity ON observations (run_id, entity_id);
CREATE INDEX idx_obs_frame ON observations (run_id, frame_id);

CREATE TABLE association_decisions (
    run_id TEXT NOT NULL,
    observation_id TEXT NOT NULL,
    frame_id TEXT NOT NULL,
    outcome TEXT NOT NULL,
    entity_id TEXT,
    compatible_entity_ids TEXT NOT NULL DEFAULT '[]',
    rejected TEXT NOT NULL DEFAULT '[]',
    supporting_observation_ids TEXT NOT NULL DEFAULT '[]',
    reason TEXT NOT NULL,
    PRIMARY KEY (run_id, observation_id),
    FOREIGN KEY (run_id, observation_id) REFERENCES observations (run_id, observation_id)
        ON DELETE CASCADE,
    FOREIGN KEY (run_id, entity_id) REFERENCES entities (run_id, entity_id)
);

CREATE TABLE events (
    row_id INTEGER PRIMARY KEY,
    run_id TEXT NOT NULL REFERENCES runs (run_id) ON DELETE CASCADE,
    event_id TEXT NOT NULL,
    type TEXT NOT NULL
        CHECK (type IN ('zone_entry', 'zone_exit', 'dwell', 'zone_empty_period', 'zone_presence')),
    zone TEXT NOT NULL,
    start_time TEXT NOT NULL,
    end_time TEXT NOT NULL,
    timing TEXT NOT NULL,
    confidence REAL,
    summary TEXT,
    UNIQUE (run_id, event_id)
);
CREATE INDEX idx_events_time ON events (start_time, end_time);
CREATE INDEX idx_events_type_zone ON events (run_id, type, zone);

-- how an event was derived (which rule, what the times mean, caveats); frames/gaps via links
CREATE TABLE event_evidence (
    run_id TEXT NOT NULL,
    event_id TEXT NOT NULL,
    rule TEXT NOT NULL,
    local_start TEXT NOT NULL,
    local_end TEXT NOT NULL,
    spans_local_midnight INTEGER NOT NULL CHECK (spans_local_midnight IN (0, 1)),
    timing_note TEXT NOT NULL,
    caveats TEXT NOT NULL DEFAULT '[]',
    PRIMARY KEY (run_id, event_id),
    FOREIGN KEY (run_id, event_id) REFERENCES events (run_id, event_id) ON DELETE CASCADE
);

-- possible interpretations of uncertain evidence: NEVER confirmed events
CREATE TABLE candidate_events (
    row_id INTEGER PRIMARY KEY,
    run_id TEXT NOT NULL REFERENCES runs (run_id) ON DELETE CASCADE,
    candidate_id TEXT NOT NULL,
    candidate_type TEXT NOT NULL,
    zone TEXT NOT NULL,
    object_type TEXT,
    start_time TEXT NOT NULL,
    end_time TEXT NOT NULL,
    timing TEXT NOT NULL,
    local_start TEXT NOT NULL,
    local_end TEXT NOT NULL,
    uncertainty_reasons TEXT NOT NULL,
    uncertainty_detail TEXT NOT NULL,
    not_confirmed_because TEXT NOT NULL,
    min_observation_confidence REAL,
    caveats TEXT NOT NULL DEFAULT '[]',
    summary TEXT NOT NULL,
    UNIQUE (run_id, candidate_id)
);
CREATE INDEX idx_candidates_time ON candidate_events (start_time, end_time);

CREATE TABLE zone_timelines (
    run_id TEXT NOT NULL REFERENCES runs (run_id) ON DELETE CASCADE,
    zone TEXT NOT NULL,
    never_observed INTEGER NOT NULL CHECK (never_observed IN (0, 1)),
    PRIMARY KEY (run_id, zone)
);
CREATE TABLE zone_samples (
    run_id TEXT NOT NULL,
    zone TEXT NOT NULL,
    frame_id TEXT NOT NULL,
    timestamp TEXT NOT NULL,
    state TEXT NOT NULL
        CHECK (state IN ('objects_observed', 'observed_empty', 'uncertain', 'inconclusive')),
    observation_ids TEXT NOT NULL DEFAULT '[]',
    PRIMARY KEY (run_id, zone, frame_id),
    FOREIGN KEY (run_id, zone) REFERENCES zone_timelines (run_id, zone) ON DELETE CASCADE,
    FOREIGN KEY (run_id, frame_id) REFERENCES frames (run_id, frame_id)
);
CREATE TABLE zone_intervals (
    run_id TEXT NOT NULL,
    zone TEXT NOT NULL,
    pos INTEGER NOT NULL,
    start_time TEXT NOT NULL,
    end_time TEXT NOT NULL,
    start_frame_id TEXT NOT NULL,
    end_frame_id TEXT NOT NULL,
    kind TEXT NOT NULL CHECK (kind IN ('empty_span', 'monitoring_gap', 'unresolved')),
    gap_id TEXT,
    drone_gap_ids TEXT NOT NULL DEFAULT '[]',
    PRIMARY KEY (run_id, zone, pos),
    FOREIGN KEY (run_id, zone) REFERENCES zone_timelines (run_id, zone) ON DELETE CASCADE,
    FOREIGN KEY (run_id, start_frame_id) REFERENCES frames (run_id, frame_id),
    FOREIGN KEY (run_id, end_frame_id) REFERENCES frames (run_id, frame_id),
    FOREIGN KEY (run_id, gap_id) REFERENCES monitoring_gaps (run_id, gap_id)
);

-- findings (alert inputs) -------------------------------------------------------------------
CREATE TABLE loitering_findings (
    run_id TEXT NOT NULL REFERENCES runs (run_id) ON DELETE CASCADE,
    finding_id TEXT NOT NULL,
    entity_id TEXT NOT NULL,
    zone TEXT NOT NULL,
    object_type TEXT NOT NULL,
    dwell_event_id TEXT NOT NULL,
    trigger_observation_id TEXT NOT NULL,
    trigger_frame_id TEXT NOT NULL,
    trigger_time TEXT NOT NULL,
    run_start_time TEXT NOT NULL,
    duration_s REAL NOT NULL,
    threshold_s INTEGER NOT NULL,
    PRIMARY KEY (run_id, finding_id),
    FOREIGN KEY (run_id, entity_id) REFERENCES entities (run_id, entity_id),
    FOREIGN KEY (run_id, dwell_event_id) REFERENCES events (run_id, event_id),
    FOREIGN KEY (run_id, trigger_observation_id) REFERENCES observations (run_id, observation_id),
    FOREIGN KEY (run_id, trigger_frame_id) REFERENCES frames (run_id, frame_id)
);
CREATE TABLE restricted_zone_findings (
    run_id TEXT NOT NULL REFERENCES runs (run_id) ON DELETE CASCADE,
    finding_id TEXT NOT NULL,
    zone TEXT NOT NULL,
    observation_id TEXT NOT NULL,
    frame_id TEXT NOT NULL,
    time TEXT NOT NULL,
    object_type TEXT NOT NULL,
    confidence REAL,
    entity_id TEXT,
    entry_event_id TEXT,
    qualifies INTEGER NOT NULL CHECK (qualifies IN (0, 1)),
    reason TEXT NOT NULL,
    identity_ambiguous INTEGER NOT NULL CHECK (identity_ambiguous IN (0, 1)),
    presence_event_id TEXT,
    ambiguity_reason TEXT,
    entry_established INTEGER NOT NULL CHECK (entry_established IN (0, 1)),
    entry_basis TEXT,
    PRIMARY KEY (run_id, finding_id),
    FOREIGN KEY (run_id, observation_id) REFERENCES observations (run_id, observation_id),
    FOREIGN KEY (run_id, frame_id) REFERENCES frames (run_id, frame_id),
    FOREIGN KEY (run_id, entity_id) REFERENCES entities (run_id, entity_id),
    FOREIGN KEY (run_id, entry_event_id) REFERENCES events (run_id, event_id),
    FOREIGN KEY (run_id, presence_event_id) REFERENCES events (run_id, event_id)
);

-- alerts ------------------------------------------------------------------------------------
CREATE TABLE alerts (
    row_id INTEGER PRIMARY KEY,
    run_id TEXT NOT NULL REFERENCES runs (run_id) ON DELETE CASCADE,
    alert_id TEXT NOT NULL,
    rule_id TEXT NOT NULL,
    severity TEXT NOT NULL CHECK (severity IN ('low', 'medium', 'high')),
    alert_timestamp TEXT NOT NULL,
    zone TEXT,
    message TEXT NOT NULL,
    recommendation TEXT,
    status TEXT NOT NULL CHECK (status IN ('new', 'acknowledged', 'resolved')),
    incident_id TEXT NOT NULL,
    incident_key TEXT NOT NULL,
    finding_kind TEXT NOT NULL CHECK (finding_kind IN ('loitering', 'restricted_zone')),
    finding_id TEXT NOT NULL,            -- checked against the matching findings table on write
    trigger_frame_id TEXT NOT NULL,
    trigger_observation_id TEXT NOT NULL,
    first_occurrence TEXT NOT NULL,
    last_occurrence TEXT NOT NULL,
    occurrence_count INTEGER NOT NULL CHECK (occurrence_count >= 1),
    repeat_finding_ids TEXT NOT NULL DEFAULT '[]',
    reason TEXT NOT NULL,
    new_incident_because TEXT NOT NULL,
    severity_rationale TEXT NOT NULL,
    identity_confirmed INTEGER NOT NULL CHECK (identity_confirmed IN (0, 1)),
    requires_manual_review INTEGER NOT NULL CHECK (requires_manual_review IN (0, 1)),
    review_reason TEXT,
    evidence_caveats TEXT NOT NULL DEFAULT '[]',
    condition_ended_event_id TEXT,
    condition_ended_at TEXT,
    UNIQUE (run_id, alert_id),
    FOREIGN KEY (run_id, trigger_frame_id) REFERENCES frames (run_id, frame_id),
    FOREIGN KEY (run_id, trigger_observation_id) REFERENCES observations (run_id, observation_id),
    FOREIGN KEY (run_id, condition_ended_event_id) REFERENCES events (run_id, event_id)
);
CREATE INDEX idx_alerts_time ON alerts (alert_timestamp);
CREATE INDEX idx_alerts_status_sev ON alerts (status, severity);
CREATE INDEX idx_alerts_rule_zone ON alerts (run_id, rule_id, zone);

CREATE TABLE alert_history (
    run_id TEXT NOT NULL,
    alert_id TEXT NOT NULL,
    pos INTEGER NOT NULL,
    status TEXT NOT NULL CHECK (status IN ('new', 'acknowledged', 'resolved')),
    at TEXT NOT NULL,
    note TEXT NOT NULL,
    PRIMARY KEY (run_id, alert_id, pos),
    FOREIGN KEY (run_id, alert_id) REFERENCES alerts (run_id, alert_id) ON DELETE CASCADE
);

-- findings that did NOT become alerts, with the reason: nothing is dropped silently
CREATE TABLE suppressed_alerts (
    run_id TEXT NOT NULL REFERENCES runs (run_id) ON DELETE CASCADE,
    pos INTEGER NOT NULL,
    finding_id TEXT NOT NULL,
    rule_id TEXT NOT NULL,
    zone TEXT NOT NULL,
    frame_id TEXT NOT NULL,
    time TEXT NOT NULL,
    reason TEXT NOT NULL,
    detail TEXT NOT NULL,
    duplicate_of_alert_id TEXT,
    incident_id TEXT,
    PRIMARY KEY (run_id, pos),
    FOREIGN KEY (run_id, frame_id) REFERENCES frames (run_id, frame_id),
    FOREIGN KEY (run_id, duplicate_of_alert_id) REFERENCES alerts (run_id, alert_id)
);
"""


def migration_v1() -> str:
    parts = [_BASE, *(_relation_ddl(r) for r in RELATIONS)]
    parts += [_fts_ddl(*t) for t in FTS_TABLES]
    return "\n".join(parts)


# version -> script. Add ``2: "..."`` etc. later; ``initialize`` applies pending ones in order.
MIGRATIONS: dict[int, str] = {1: migration_v1()}
