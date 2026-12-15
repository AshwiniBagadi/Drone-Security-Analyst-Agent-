# Claude → ChatGPT Handoff

## PHASE 8 - SQLite persistence, FTS5 indexing and historical queries (latest task; older sections below are unchanged history)
Date: 2026-12-15. Status: implemented and tested; design choices PROPOSED pending review. Phase 9 not started.

### 1. Work completed
New package `aeris.storage`: a versioned SQLite schema, atomic idempotent saving of a whole pipeline run (ingestion + perception status + reasoning + alerts), alert-lifecycle persistence, five FTS5 indexes, and a `HistoryQueries` layer (`search_frames`, `search_observations`, `get_events`, `get_candidate_events`, `get_vehicle_history`, `get_alerts`, `get_alert_evidence`, `get_monitoring_gaps`, `get_location_status`, `search_text`). Reasoning, alert rules, models, ground truth and config were NOT changed; nothing in them touches SQL. No dashboard, agent, LLM, API or deployment work.

### 2. Database schema and relationships
- `runs(run_id PK, label, content_hash, schema_version)`: every other table carries `run_id` (FK, ON DELETE CASCADE). Domain ids (`EV-001`, `ENT-001`) restart in each pipeline run, so primary/unique keys are `(run_id, id)`.
- Ingestion: `frames` (+arrival_index/out_of_order; `telemetry_ref` is the id the frame claimed and is not an FK), `telemetry`, `frame_telemetry_links`, `frame_perception` (empty/detections/inconclusive + warnings), `monitoring_gaps` (zone NULL = drone-wide; after/before frame FKs), `ingestion_issues`, `ingestion_conflicts` (all versions kept), `rejected_records`.
- Reasoning: `entities`, `observations` (FK frame, FK entity hypothesis; attributes as columns; derived `search_text`), `association_decisions`, `events` (+`event_evidence`), `candidate_events` (own table, own id space), `zone_timelines` / `zone_samples` / `zone_intervals` (so location status can be answered from the database), `loitering_findings`, `restricted_zone_findings` (`entry_established`, `entry_basis`, `identity_ambiguous`, `presence_event_id`, ...).
- Alerts: `alerts` (identity/review fields, status, incident, condition_ended_*), `alert_history` (append-only), `suppressed_alerts` (reason, duplicate-of).
- 19 ordered link tables `(run_id, owner_id, pos, target_id)` with both foreign keys carry the evidence relations: entity->observations, event->entities/observations/frames/gaps, candidate->entities/observations/frames/gaps, loitering finding->observations, restricted finding->compatible entities/entry-basis observations, alert->events/gaps/entities/observations/frames/compatible entities/ambiguity candidates. A candidate id cannot be stored where an event id is required (different tables).
- JSON only for small unjoined lists: caveats, warnings, missing sequence numbers, repeat finding ids, rejected candidates.
- Indexes: time, (run, zone, time), object type, entity, frame, alert status+severity, rule+zone, and every link-table target.
- FTS5 (external-content, no second copy of the text): `fts_frames(description)`, `fts_observations(search_text)`, `fts_events(summary)`, `fts_candidate_events(summary)`, `fts_alerts(message, reason)`. Triggers only mirror insert/update/delete rows into the index (no business logic).
- Findings referenced by alerts are polymorphic (loitering or restricted), so `alerts.finding_kind` + a write-time existence check replaces an FK.
- Not persisted (derivable or not needed for queries): `Visit`, `ZoneCoverage`, duplicate/late-arrival detail (the matching `ingestion_issues` rows are kept), per-event `frame_timestamps` (re-read from `frames`).

### 3. Files
Created: `src/aeris/storage/{schema,connection,codec,writers,readers,repositories,database,queries}.py`; `tests/unit/{storage_builders,test_storage_database,test_storage_fts,test_storage_queries}.py`; `tests/scenarios/test_storage_scenarios.py`.
Modified: `src/aeris/storage/__init__.py` (exports), `CLAUDE.md`, `README.md`, this file, `docs/PROJECT_NOTES.md` (local only, section 27). Deleted: none. `.gitignore` already ignores `*.db`/`*.sqlite*`; no model or rule file changed.

### 4. Repository architecture and query methods
`connection.py` (open, FK pragma, FTS5 check, `transaction()` with savepoints, migrations by `PRAGMA user_version`) is separate from the write side (`writers.py`), the read side (`readers.py`, rows -> the existing Pydantic models, re-validated), the repository classes (`RunRepository`, `IngestionRepository`, `ReasoningRepository`, `AlertRepository`) and `AerisDatabase` (owns the connection; `save_run`, `update_alert`, `delete_run`). `HistoryQueries(conn)` returns `InRun[...]` (record + run id) in deterministic order; all filters optional and bound as parameters: time (inclusive; overlap for intervals), zone, object type, kind, entity, frame id, event type, alert status/severity/rule/review flag, text, run id, limit. `local_day_bounds(date, tz)` converts a property-local day to UTC bounds ("today" is the caller's date; the layer never reads the clock).

### 5. FTS5 verification
`fts5_available()` creates a throw-away FTS5 table; `open_database` raises `Fts5UnavailableError` (with the SQLite version) if it fails. In this environment: SQLite 3.50.4, FTS5 available (checked by running it, plus a test that monkeypatches unavailability). User text is split into word tokens, each quoted, ANDed: operators, `*`, `:`, quotes, `NEAR`, SQL fragments and empty input cannot form a malformed query (empty/unsearchable text returns no results, not everything). `verify_text_index()` runs FTS5's integrity-check against the source tables.

### 6. Decisions and assumptions
- Run-scoped keys (above); a run is one pipeline output (scenario, day ...). Cross-run queries work; `entity_id` is only meaningful with its run.
- Idempotency by content fingerprint (SHA-256 of the canonical JSON of all inputs): identical re-save = no-op, so re-persisting fresh output never resets operator lifecycle changes; different content under one id = `RunConflictError`, overwrite only with `replace=True` (deletes the old run, including its alert history). All-or-nothing: any error (incl. a dangling reference found at commit by `PRAGMA foreign_key_check`) rolls back the whole run.
- Alert lifecycle: `acknowledge`/`resolve` stay pure functions in `aeris.alerts`; `db.update_alert(run_id, record)` persists the result. Stored history must be a prefix of the new history (append-only); unknown alerts are refused.
- Observation FTS text is derived at write time from stored fields (kind, type, attributes, action, visibility, zone words); unknown fields add nothing.
- `get_location_status` returns `confirmed_empty=True` only for explicit empty samples/spans; gaps, unknown intervals, never-observed zones and times outside the data are reported as such. `get_monitoring_gaps(zone=...)` also returns drone-wide gaps (zone unknown) unless excluded, and never assigns them a zone.
- `get_vehicle_history` groups only by the stored entity hypothesis; ambiguous/unassociated sightings are listed separately with their association outcome and compatible entity ids. Attribute filters match the sighting's own attribute or its entity's.
- Presence vs entry and ambiguous-identity metadata are stored as columns/link rows and round-trip unchanged (tested).
- Assumed: no secrets in the database; file path chosen by the caller (default in-memory). WAL mode and connection pooling were not added.

### 7. Commands executed
`python -m pytest`, `python -m ruff check .`, `python -m ruff format --check .` (project venv `.venv`), plus temporary mutation checks.

### 8. Results (actual)
- `python -m pytest` -> **584 passed, 0 failed** (507 before; +77 collected cases: database 18, FTS 31, queries 19, scenarios 9).
- Scenarios A/B/C: every persisted collection (frames, telemetry, gaps, observations, entities, events + evidence, candidates, timelines, findings, alerts, suppressed) read back equal to the pipeline output; alert evaluation against the annotations is identical before and after persisting (A 0/0, B 2/2, C 0/0); FK check clean; FTS index verified.
- Mutation checks (temporary, reverted, full suite green again): update trigger removed, foreign keys off, commit instead of rollback, gaps counted as empty, idempotence check removed, history append-only check removed, unquoted FTS input, zone filter ignoring drone-wide gaps: each failed at least one test (the last one only after I added a test with a second zone gap).

### 9. Ruff
`python -m ruff check .` -> All checks passed. `python -m ruff format --check .` -> 100 files already formatted.

### 10. Known issues and limitations
- No agent, dashboard, REST layer, notifications, LLM or deployment was built or tested. Docker was not built.
- Single-writer SQLite in-process; not tested under concurrent writers. `BEGIN IMMEDIATE` is used, WAL not enabled.
- The commit-time `foreign_key_check` scans the whole database: fine at prototype size, would need narrowing at scale.
- FTS ranking is bm25 per index and merged across kinds in `search_text`; it is a keyword search, not semantic search (no embeddings).
- Fields not persisted are listed in section 2. Queries over several runs mix runs whose ids collide; always read `run_id`.
- Schema v1 only; no real migration has been exercised (the mechanism and the "newer schema refused" path are tested).
- The same design choices as earlier phases (provisional 1800 s cooldown etc.) are untouched.

### 11. Recommended next step
Phase 9: agent tools and Q&A over `HistoryQueries` (explicit tool functions, mock LLM client first, answers always citing run/frame/alert ids and stating uncertainty, gaps and ambiguity), still without a dashboard.

### 12. Git status
Nothing staged, committed or pushed; branch `main`; `.git/info/exclude` untouched; `docs/PROJECT_NOTES.md` stays local-only; `*.db` files are git-ignored. All Phase 4-8 work is uncommitted.

---

## PHASE 7.2 - Restricted-zone presence vs entry (latest task; older sections below are unchanged history)
Date: 2026-12-15. Status: implemented and tested; PROPOSED pending review. Phase 8 not started.

### 1. Work completed
AERIS no longer calls a restricted-zone sighting an "entry" unless the evidence shows a transition. New rule id `restricted_zone_presence` (object observed inside; entry not established) next to `restricted_zone_entry` (transition established). Ambiguous identity works for both (medium, manual review, no entity id). Loitering, dedup, cooldown (1800 s, provisional), lifecycle and the candidate/eligibility safeguards are unchanged.

### 2. Files changed and purpose
- `src/aeris/reasoning/models.py`: `RestrictedZoneFinding` + `entry_established`, `entry_basis`, `entry_basis_observation_ids` (small metadata addition needed to carry the entry/presence distinction).
- `src/aeris/reasoning/rules.py` (+ `pipeline.py` passes timelines): `_entry_basis()`: entry iff the zone's previous sample was an explicit empty frame with no monitoring gap, or the associated entity was last seen in another zone; entity-less objects use the first criterion only.
- `src/aeris/reasoning/evaluation.py`: only entry findings are scored against annotated `restricted_zone_entry` alerts; presence-only findings are still checked against the annotated non-alerts.
- `src/aeris/config.py`, `config/property.json`: `restricted_zone_presence` added to `alerts.severity` (high, same as entry; the ambiguous-identity medium level is unchanged).
- `src/aeris/alerts/eligibility.py`: an entry claim requires its basis observations to exist (else `missing_evidence`).
- `src/aeris/alerts/engine.py`: rule id from `entry_established`; messages (entry text says "entered" with the basis; presence text says entry is not established and never says "entered"); basis observations/frames are added to the alert's evidence.
- `src/aeris/alerts/evaluation.py`: presence alerts are held to `restricted_zone_entry` non-alerts too.
- Tests: new `tests/unit/test_restricted_entry_vs_presence.py` (12 collected tests) plus 4 new entry/presence tests in `tests/unit/test_alerts_engine.py` (16 new in total); updated `tests/unit/test_alerts_engine.py`, `tests/unit/test_alerts_ambiguous_identity.py`, `tests/scenarios/test_alert_scenarios.py` where a lone first sighting was previously asserted to be an "entry".
- Docs: `CLAUDE.md`, `README.md`, `docs/PROJECT_NOTES.md` (local only, section 26), this file.
Deleted: none. Annotations and raw scenarios untouched; no ground truth edited.

### 3. Semantic decisions
- Entry = evidence of transition (empty-before, or seen in another zone before). Everything else that is certain and applicable = presence. A gap right before the sighting means presence.
- Severity: identified entry and identified presence both high (existing policy; restricted-zone violation either way); ambiguous identity medium + review for both. Please confirm presence-high is what you want; it is one config value (`alerts.severity.restricted_zone_presence`).
- The existing event type `ZONE_ENTRY` keeps its documented meaning "first observed in the zone"; the transition claim lives only in `entry_established`. Not renamed (avoid unrelated refactoring). `ZONE_PRESENCE` still never implies entry/exit/dwell.
- Rule id is part of the incident key: presence and entry incidents of one entity are separate.
- Scenario B's restricted alert is a true entry (B-F009 empty -> B-F020 person); its evidence now lists both frames.

### 4. Tests and exact results (repo root, project venv)
- `python -m pytest` -> **507 passed, 0 failed** (491 before this phase; +16).
- `python -m ruff check .` -> All checks passed.
- `python -m ruff format --check .` -> 87 files already formatted.
- Mutation checks (temporary, reverted, suite re-run green): always-entry rule -> 12 failed; gap check ignored -> 1; entry basis not required -> 1; always-presence -> 9; other-zone link ignored -> 1.
- Scenario evaluation (actual): A 0 expected / 0 produced; B 2 expected, 2 produced, TP 2 / FP 0 / FN 0, rule ids and severities match, no non-alert violated; C 0 / 0 with 2 candidates preserved. Confirmed-event and candidate scores unchanged. No scenario contains a presence-only alert (covered synthetically).
- Old rule id references checked: tests, config, evaluation and docs updated; the annotation's `restricted_zone_entry` rule id is unchanged and still valid.
- Not tested (not claimed): Docker, deployment, dashboard, storage, external APIs.

### 5. Remaining limitations
- A single sampled frame can never prove entry; entry is only as good as the sampling (the empty frame could be up to 1500 s earlier).
- `ZONE_ENTRY` is a misleading name (see above).
- No ground truth for presence alerts or ambiguous identity; only synthetic tests.
- Unresolved-identity incidents end only by cooldown; different unidentified objects of one type can merge within 1800 s.
- Severity remains a fixed mapping, not a risk score.

### 6. Recommended next step
Phase 8 - SQLite persistence and FTS5 indexing (not started). Persist findings with the entry/presence fields and alerts with rule id, review and identity fields.

### 7. Git status
Nothing staged, committed or pushed; branch `main`; `.git/info/exclude` untouched; `docs/PROJECT_NOTES.md` stays local-only. All Phase 4-7.2 work is uncommitted.

---

## PHASE 7.1 - Ambiguous-identity restricted-zone alerts (latest task; older sections below are unchanged history)
Date: 2026-12-15. Status: implemented and tested; PROPOSED pending your review. Phase 8 not started.

### 1. Task completed
A confirmed restricted-zone presence is no longer suppressed when entity association is ambiguous: it raises a **medium**, `requires_manual_review` alert with no entity id. Identified entries stay **high**; candidates still never alert; loitering, dedup, cooldown (1800 s, still provisional) and lifecycle behaviour are unchanged.

### 2. Files
Created: `tests/unit/test_alerts_ambiguous_identity.py` (19 tests).
Modified (purpose):
- `src/aeris/models/event.py`: new `EventType.ZONE_PRESENCE` (+ allowed timing `sampled_span`, shape rule: start == end, no entity). Needed because an ambiguous observation had no confirmed event and `Alert` requires one; the candidate must not be promoted.
- `src/aeris/reasoning/events.py`: emits a confirmed `ZONE_PRESENCE` event (+ evidence with an "identity unresolved" caveat) for each AMBIGUOUS decision; returns `presence_event_by_obs`.
- `src/aeris/reasoning/rules.py`, `pipeline.py`, `models.py`: restricted-zone finding qualifies on that presence event (`identity_ambiguous`, `presence_event_id`, `compatible_entity_ids`, `ambiguity_reason`).
- `src/aeris/reasoning/candidates.py`: wording of the possible-presence candidate (presence is now a confirmed event; identity undecidable). Candidate otherwise unchanged.
- `src/aeris/config.py`, `config/property.json`: `alerts.ambiguous_identity_severity` (medium).
- `src/aeris/alerts/{models,eligibility,severity,engine,evaluation}.py`: `AlertRecord` gets `identity_confirmed`, `requires_manual_review`, `review_reason`, `compatible_entity_ids`, `ambiguity_candidate_ids` (+ consistency validator); eligibility accepts an ambiguous finding only with a real confirmed presence event and no entity; severity rationale; incident family `unresolved:<object_type>`; `AlertSummary.review_required`; evaluation lists `review_required_alerts`. Removed the Phase 7 `SuppressionReason.AMBIGUOUS_ENTITY` and `SuppressedAlert.needs_review` (superseded).
- Tests: `tests/unit/test_alerts_engine.py` (one superseded test rewritten), `tests/scenarios/test_alert_scenarios.py` (review fields asserted 0/none).
- Docs: `CLAUDE.md`, `README.md`, `docs/PROJECT_NOTES.md` (local only; new section 25, outdated Phase 7 statements annotated), this file.
Deleted: none. Annotations and raw scenarios untouched.

### 3. Decisions and assumptions
- Event certainty, identity certainty, severity and review are separate concepts (documented in notes section 25 and CLAUDE.md section 15).
- A new confirmed event type was necessary: the policy requires the alert to rest on a confirmed event, but Phase 6 only produced events for associated entities, and the candidate may not be promoted. `ZONE_PRESENCE` asserts only "certainly present at this sample", never entry/exit/dwell. It is created for every ambiguous certain detection (any zone); only restricted-zone ones generate findings/alerts. **Please review this model addition.**
- Same `rule_id` (`restricted_zone_entry`) for ambiguous alerts, so annotation keys stay stable; distinguishable by `identity_confirmed=False`, `requires_manual_review`, medium severity and the `unresolved` incident key.
- Unresolved alerts dedup per (rule, zone, object type) and can end only by cooldown (no entity, so no exit can be attributed). Two different unidentified objects of one type within the cooldown merge into one alert (limitation).
- Alert message wording is generated per alert, not a fixed string.

### 4. Tests and validation (actual, repo root, project venv)
- `python -m pytest` -> **491 passed, 0 failed** (472 before this phase; +19 new, one rewritten; total +19).
- `python -m ruff check .` -> All checks passed.
- `python -m ruff format --check .` -> 86 files already formatted.
- Mutation checks (temporary, reverted, suite green afterwards): ambiguous severity forced to ordinary -> 3 failed; presence event type unchecked -> 1 failed (after strengthening a test that first let it survive); ambiguity requires entity -> 12 failed; ambiguous finding not qualifying -> 15 failed; invented entity id -> 14 failed.
- Scenario evaluation (actual): A 0 expected / 0 produced; B 2 expected, 2 produced, TP 2 / FP 0 / FN 0, severities match, no non-alert violated; C 0 / 0, 2 candidates preserved, no alert. `review_required` = 0 in all three (none of the scenarios contains an ambiguous-identity case). Confirmed-event and candidate scores unchanged (A/B 1.0; C certain 8/0/0, candidates 2/0/0).
- Not tested (not claimed): Docker, deployment, dashboard, storage, any external API.

### 5. Issues and remaining limitations
- No ground truth exists for ambiguous-identity alerts; behaviour is verified only with synthetic tests.
- Unresolved incidents cannot be ended by an exit; cooldown (1800 s, provisional) is the only separator, and different unidentified objects of one type can merge.
- Possible alert fatigue from medium review alerts; `ZONE_PRESENCE` events appear for ambiguity in any zone (harmless but new noise in `events`).
- Severity is still a fixed mapping, not a risk score. Loitering with an ambiguous entity is not handled (unchanged by design).

### 6. Recommended next step
Phase 8 - SQLite persistence and FTS5 indexing (not started). Persist frames, observations, entities, confirmed events (including `zone_presence`), candidates, findings, alerts (with review fields), suppressed records and evidence links.

### 7. Git status
Nothing staged, committed or pushed; branch `main`; `.git/info/exclude` untouched; `docs/PROJECT_NOTES.md` stays local-only. All Phase 4-7.1 work is uncommitted (modified tracked files plus new untracked source/test files).

---

## PHASE 7 - Candidate events + security alert engine (latest task; older sections below are unchanged history)
Date: 2026-12-15. Status: implemented and tested; design choices are **PROPOSED** (awaiting your review). Stopped before storage / agent / dashboard.

### 1. Task completed
- **Part A (validated first: 429 passed, Ruff clean):** `CandidateEvent` as a separate concept; C-EV09/C-EV10 reconciled as candidates; evaluation split.
- **Part B/C/D:** deterministic alert engine (`aeris.alerts`) consuming reasoning findings; severity map; incident de-duplication/cooldown; in-memory lifecycle; `AlertReport` pipeline output; alert evaluation; tests; docs. No external API, key, database, delivery, agent or dashboard.

### 2. Files
Created: `src/aeris/reasoning/candidates.py`; `src/aeris/alerts/{models,eligibility,severity,engine,lifecycle,evaluation}.py`; tests `tests/unit/test_reasoning_candidates.py` (19), `tests/unit/test_alerts_engine.py` (33), `tests/scenarios/test_alert_scenarios.py` (10).
Modified: `src/aeris/reasoning/{models,pipeline,evaluation,__init__}.py` (candidate model/inference/score; `ReasoningReport.candidate_events` and `summary.candidate_events` default empty); `src/aeris/config.py` (+`AlertSettings`, `PropertyConfig.alerts`); `config/property.json` (+`alerts` block: severity map, `cooldown_s` 1800); `src/aeris/alerts/__init__.py`; `tests/scenarios/test_reasoning_scenarios.py` (+3 tests); `README.md`, `CLAUDE.md` (status, counts, section 15), `docs/PROJECT_NOTES.md` (section 24, local only), this file.
Deleted: none. Annotations, raw scenarios, mock perceiver, ingestion and the existing `Event`/`Alert` models were NOT changed (the Part A annotation fix from Phase 6 is still the only annotation edit).

### 3. Decisions and assumptions (PROPOSED)
- `Alert` model reused unchanged inside a new `AlertRecord` (status, incident id/key, finding id, trigger frame/observation, occurrence count, observation/frame ids, reason, new-incident reason, severity rationale, caveats, condition-ended event, status history). The old model has no status, so lifecycle lives on the wrapper.
- Severity = fixed per-rule map in config (loitering medium, restricted_zone_entry high); evidence certainty is enforced by eligibility, not by down-ranking. Not a risk score.
- Incident key = (rule, zone, entity). Duplicate = same key, no confirmed exit since the incident began, within `cooldown_s` of its latest evidence (inclusive, each repeat extends the window). Confirmed exit -> new incident; cooldown elapsed without confirmed end -> new incident, flagged. `cooldown_s` 1800 is my default, not user-approved.
- Eligibility re-checks every finding against config/evidence and ignores the finding's own `qualifies` flag. Thresholds are read from `monitoring.*`; none duplicated in alert code.
- **Open decision:** a certain person/vehicle in the warehouse whose entity association is ambiguous gets no definitive alert (suppressed `ambiguous_entity`, `needs_review=True`). Safe against false identity claims, but a possible missed incident; tell me if you want an "unconfirmed entity" lower-severity alert instead.
- A monitoring gap has no rule and cannot start an incident; gap ids appear only as context on alerts that a finding caused.

### 4. Candidate events and C-EV09 / C-EV10
- Separate type (`CandidateEvent`, `CAND-nnn`, `CandidateType` possible_zone_entry/exit/dwell/presence, `UncertaintyReason` low_confidence/ambiguous_association). Fields: zone, object type, entity hypotheses (only for ambiguity), observation/frame ids and timestamps, start/end/timing, local times, uncertainty reasons + detail, not-confirmed explanation, min ordinal confidence (explicitly not a probability), caveats, overlapping drone-wide gap ids.
- Created for: uncertain known-type detections (entry; dwell if consecutive within 180 s; exit if next zone sample is an explicit empty frame with no monitoring gap) and certain detections with ambiguous association (possible presence). Not for unknown-type, inconclusive or missing frames. Never enters `events`/`entities`/findings.
- C-F007 produces CAND-001 possible_zone_entry (first_seen, C-F007) and CAND-002 possible_zone_exit (within_window C-F007..C-F008), matching C-EV09/C-EV10 on type, zone, times, timing and evidence frames.
- **Before / after (Scenario C):** confirmed events vs all annotated: 8 TP / 0 FP / 2 FN (recall 0.8, F1 0.889), vs certain annotated: 8/0/0 -> **unchanged after**. Candidates vs the two uncertain annotated events: n/a before -> 2 TP / 0 FP / 0 FN (P=R=F1=1.0) after. Scored separately, never pooled.

### 5. Alert engine architecture and policies
`generate_alerts(ReasoningReport, config) -> AlertReport` (alerts, suppressed, plus confirmed events, candidates and findings carried through; summary counts). Flow: eligibility -> chronological sort -> incident decision (new / duplicate / new-after-exit / new-after-cooldown) -> `AlertRecord`. Suppression reasons: not_qualifying, below_threshold, zone_not_configured, object_type_not_applicable, low_confidence, ambiguous_entity, missing_evidence, duplicate_incident. `AlertReport` validator rejects any alert citing a non-confirmed event id. Lifecycle: `acknowledge`/`resolve`/`replace_record` (new -> acknowledged -> resolved; illegal or backwards transitions raise). In-memory only; nothing delivered or stored.

### 6. Tests written vs executed
Written this phase: 65 new tests (19 candidate unit, 33 alert-engine unit, 10 alert scenario, 3 candidate scenario checks). Executed: all of them, in the full suite.
Mutation checks (temporary, reverted, suite re-run green): dedup off -> 3 failed; ignoring confirmed exits -> 1; entity ignored in key -> 3; low-confidence check skipped -> 1; ambiguity check skipped -> 1; candidate guard removed -> 1; exclusive cooldown -> 1.
Not tested (not claimed): Docker, deployment, dashboard, storage, any LLM/API path.

### 7. Commands and results (repo root, project venv)
- `python -m pytest` -> **472 passed, 0 failed** (407 before this phase; 429 after Part A alone).
- `python -m ruff check .` -> All checks passed.
- `python -m ruff format --check .` -> 85 files already formatted.

### 8. Scenario evaluation (ingestion -> mock perception -> reasoning -> alerts)
- **A:** 11 confirmed events (11/11, F1 1.0), 0 candidates, 0 findings, 0 alerts expected / 0 produced, 0 suppressed.
- **B:** 13 confirmed events (13/13, F1 1.0), 0 candidates; alerts 2 expected / 2 produced, TP 2, FP 0, FN 0, P=R=F1=1.0; loitering ALR-001 at B-F016 medium (frames B-F013..B-F016; 240 s at B-F015 did not alert; B-F017 not a repeat), restricted-zone ALR-002 at B-F020 high; severities match; no annotated non-alert violated; 0 duplicates suppressed (none arise).
- **C:** 8 confirmed events (8/8 certain, F1 1.0; recall vs all 0.8 as before); 2 candidates (2/0/0); 0 alerts expected / 0 produced; no non-alert violated; candidates preserved through the alert stage; gaps, duplicate delivery and missing telemetry created no alert.
- Duplicate-alert suppression and cooldown are exercised only by synthetic tests (the scenarios contain no duplicate finding). False positives: none; false negatives: none. Scores show agreement with 3 small hand-made scenarios written by the same author as the rules; no real-world security accuracy is claimed.

### 9. Known limitations
Fixed severity map; the ambiguous-entity case above; dedup depends on entity hypotheses (a wrongly split entity could yield two alerts); cooldown default unapproved; candidate grouping is by zone/type/time only; no persistence, notification, escalation, allow-lists; no alert for monitoring gaps (no such rule exists); annotation `event_refs` of alerts are checked only indirectly (event kinds), not by id.

### 10. Recommended next phase
Phase 8: stage 4 persistence (SQLite + FTS5) storing frames, observations, entities, confirmed events, candidates, findings, alerts, suppressed records and evidence links, with time/object queries - then stage 6 agent tools on top. First please decide the ambiguous-entity alert question and review the cooldown/severity defaults.

### 11. Git status
Nothing staged (0 files), committed or pushed; branch `main` unchanged; `.git/info/exclude` untouched; `docs/PROJECT_NOTES.md` remains local and git-ignored/excluded. All work from Phases 4-7 is uncommitted: modified tracked files (`CLAUDE.md`, `README.md`, `config/property.json`, `data/annotations/scenario_c_edge_cases.json`, `docs/CLAUDE_HANDOFF.md`, `src/aeris/alerts/__init__.py`, `src/aeris/config.py`, `src/aeris/datasets/loader.py`, `src/aeris/ingestion/__init__.py`, `src/aeris/perception/__init__.py`, `src/aeris/reasoning/__init__.py`) plus new untracked ingestion, perception, reasoning, alerts modules and their tests.

---

## PHASE 6 - C-F004 annotation correction + context and temporal reasoning (latest task; older sections below are unchanged history)
Date: 2026-12-15. Status: implemented and tested; design choices are **PROPOSED** (awaiting your review). Stopped before alerts / storage.

### 1. Task completed
- **Part A:** corrected the C-F004 truck-action annotation (no code changed to get there).
- **Part B/C:** stage 3 reasoning: conservative entity association, zone-state reconstruction, event inference with evidence trails, loitering and restricted-zone *findings* (not alerts), reasoning evaluator, tests. No alerts, SQLite/FTS5, agent, dashboard, LLM or external API.

### 2. Files
Created (`src/aeris/reasoning/`): `models.py` (result/trace types only), `association.py`, `zone_state.py`, `visits.py`, `events.py`, `rules.py` (findings), `pipeline.py` (`reason`), `evaluation.py` (scoring vs ground truth); `__init__.py` rewritten. Existing models `Entity`, `Event`, `Observation`, `MonitoringGap` were reused unchanged.
Tests created: `tests/unit/test_reasoning_association.py` (18), `test_reasoning_zone_state.py` (14), `test_reasoning_events.py` (55), `reasoning_builders.py` (helper), `tests/scenarios/test_reasoning_scenarios.py` (20).
Modified: `data/annotations/scenario_c_edge_cases.json` (Part A only, one entry); `src/aeris/config.py` (+`ReasoningSettings`), `config/property.json` (+`reasoning` block: `max_association_gap_s` 1800, `continuity_gap_s` 180); `tests/scenarios/test_perception_scenarios.py` (the test that pinned the old mismatch now requires full agreement, plus one test for the truck); `README.md`, `CLAUDE.md` (status, counts, section 14, stale C-F004 sentence), `docs/PROJECT_NOTES.md` (section 23; stale C-F004 sentence in section 22), this file.
Deleted: none. Raw scenario files, mock perceiver, perception evaluator and ingestion code were NOT changed.

### 3. C-F004 correction (Part A)
- Why: the description says only that a *person* is standing next to the truck; nothing states the truck's action, so the annotation's `stationary` was an unsupported inference. Actions are nullable in the schema, so the smallest correction was to delete that one field and record the reason in the entry's `note`. No other annotation, raw text, mock or evaluator was changed.
- Before (Phase 5): Scenario C perception 4 matched detections, action field 3/4, 1 mismatch ("C-F004 truck: action expected stationary, got None"). After: action 4/4, 0 mismatches; detection P/R/F1 1.0 in both. Part A validated on its own first: 300 passed, Ruff clean.

### 4. Technical decisions and assumptions (PROPOSED)
- **Association:** same type; no conflicting color/make/model/plate; needs a shared attribute OR same-zone continuity (<= 180 s, no empty frame of that zone between); <= 1800 s since last sighting; several candidates (or several observations competing for one in a frame) = ambiguous, `entity_id` unset; uncertain (<0.6) and unknown-type observations never associated. `association_confidence` 0.8/0.5 are ordinal labels. Every decision is stored with compatible/rejected candidates and supporting observations.
- **Zone state:** sample states + interval kinds; empty spans only between two explicit empties within the gap limit and with no overlapping drone-wide gap (my choice: a missing sequence of unknown zone could have been that zone); detection frames never prove absence; INCONCLUSIVE and UNCERTAIN frames break emptiness; `state_at(t)` for queries.
- **Events:** entry (first_seen); dwell (>= 2 sightings; sampled/estimated by `loitering.max_sighting_spacing_s`); exit only if a later explicit empty frame confirms absence with no gap or re-sighting first; empty period needs >= 2 consecutive empties. Visits split on zone change, an empty frame, or a gap. Chronological ids EV-001... Drone-wide gap overlap adds a caveat (events still emitted).
- **No event from an uncertain observation** (your rule). Consequence: two annotated events are not produced (below).
- **Findings:** loitering per continuous run, once, inclusive threshold, first-to-current duration; restricted-zone finding per entry event plus non-qualifying observation-level findings (unknown type, low confidence, ambiguous association) with reasons. Config-driven; nothing hard-coded.
- Persons without attributes are linked only by same-zone continuity, never across zones (B-F020 person is NOT asserted equal to the gate person, as annotated).

### 5. Tests
Written: 4 files, 107 new tests (+1 net from Part A). Executed (repo root, project venv):
- `python -m pytest` -> **407 passed, 0 failed** (299 before Phase 6; Part A ran first at 300 passed).
- `python -m ruff check .` -> All checks passed.
- `python -m ruff format --check .` -> 75 files already formatted.
Mutation checks (temporary, reverted, suite re-run green): exit across a gap -> 1 failed; ignoring color conflict -> 2 failed; empty span across a gap -> 5 failed; exclusive loitering threshold -> 3 failed.
Not tested (not claimed): Docker, deployment, dashboard, any LLM/API path.

### 6. Scenario evaluation (ingestion -> mock perception -> reasoning -> evaluator)
- **A:** 1 entity (blue SUV, 6 sightings, 3 visits); 11 events; vs annotation: 11/11 events P=R=F1=1.0; entity pairs 15/15; loitering and restricted findings: none (annotated non-alerts respected).
- **B:** 3 entities; 13 events; 13/13 events F1 1.0; entity pairs 12/12; loitering finding at B-F016 (duration 360 s; 240 s at B-F015 did not trigger); restricted-zone finding at B-F020; no annotated non-alert violated; the local-midnight empty period (parking lot) is one event with one UTC date.
- **C:** 3 entities (person, truck, partial vehicle, not merged), 1 not associable (uncertain person), 8 events (3 entries, 3 exits, 2 empty periods); warehouse gap never filled (state_at mid-gap = monitoring_gap, no warehouse event); the 3 exits carry the drone-wide-gap caveat; 8/8 of the events this stage is meant to produce match (F1 1.0). Against ALL annotated events: 8 TP, 0 FP, 2 FN -> recall 0.8, F1 0.889.
- **The two C mismatches (C-EV09 entry, C-EV10 exit):** annotation expects low-confidence events for the uncertain "maybe a person" (C-F007). This is **annotation-vs-policy**, not an implementation defect: the annotation is legitimate, but your rule for this phase forbids events from uncertain observations. Not changed; pinned in a test. **Decision for you:** keep the rule and relax those two annotations, or add an explicit low-confidence-event option.
- Entity pair-F1 is undefined for C (no multi-sighting entities); non-merging is tested directly instead.
- All scores show agreement with 3 small hand-made scenarios written by the same author as the rules; no real-world tracking accuracy is claimed.

### 7. Known issues and limitations
- Association from text attributes and zone/time only; attribute-less people close together in a zone are merged as a hypothesis; a person who leaves and returns with no empty frame between may be merged; no cross-zone linking for attribute-less people; no re-identification.
- Exit requires an explicit empty frame, so many exits stay open (reported in `visits[].exit_status`).
- Drone-wide gaps cannot be attributed to a zone: they only add caveats and block empty spans.
- Ambiguous observations in the restricted zone get a non-qualifying finding (no entry event); an alert stage may want to treat that differently.
- Thresholds `max_association_gap_s` (1800) and `continuity_gap_s` (180) are my defaults in config, not user-approved values.
- Association confidence numbers are ordinal, not probabilities. Docker still untested.

### 8. Recommended next step
Review the PROPOSED rules and decide on C-EV09/C-EV10. Then Phase 7: stage 5 alert engine (findings -> alerts with severity, de-duplication/cooldown, evidence), or stage 4 storage first if you prefer to persist before alerting (SQLite + FTS5 index of frames/observations/events). I recommend alerts first since the findings are ready, then storage.

### 9. Git status
Nothing staged, committed or pushed by me; no branch change; `.git/info/exclude` untouched; `docs/PROJECT_NOTES.md` remains local and excluded. Everything from Phases 4, 5 and 6 is uncommitted (modified tracked files: `CLAUDE.md`, `README.md`, `config/property.json`, `data/annotations/scenario_c_edge_cases.json`, `docs/CLAUDE_HANDOFF.md`, `src/aeris/config.py`, `src/aeris/datasets/loader.py`, `src/aeris/ingestion/__init__.py`, `src/aeris/perception/__init__.py`, `src/aeris/reasoning/__init__.py`; plus new untracked ingestion, perception, reasoning modules and their tests).

---

## PHASE 5 - Perception layer, mock only (latest task; older sections below are unchanged history)
Date: 2026-12-15. Status: implemented and tested; design choices are **PROPOSED** (awaiting your review). Stopped before entity tracking.

### 1. Task completed
Stage 2: deterministic, offline rule-based perception turning frame text into structured `Observation`s (existing model reused, no new observation schema), a `Perceiver` interface for a future LLM backend, a pipeline over `IngestionReport`, and a ground-truth evaluator (precision/recall/F1 + field agreement). No API key, network, new dependency, tracking, events, alerts, storage, agent, dashboard or video code.

### 2. Files
Created (`src/aeris/perception/`): `base.py` (Perceiver protocol, `FramePerception`, `PerceptionStatus`, warnings), `lexicon.py` (vocabulary/cue tables, data only), `mock.py` (`MockPerceiver`), `pipeline.py` (`perceive_report`, `PerceptionReport`), `evaluation.py` (`evaluate_perception`). Rewritten: `perception/__init__.py` (exports).
Tests created: `tests/unit/test_perception_mock.py`, `tests/unit/test_perception_evaluation.py`, `tests/scenarios/test_perception_scenarios.py`.
Modified: `README.md` and `CLAUDE.md` (status, test count, section 13), `docs/PROJECT_NOTES.md` (new section 22; corrected stale Scenario C facts in 19.5/19.6/19.7 and the table near line 462 - warehouse gap is 09:01->09:27 local, missing telemetry is `C-F011`/`C-T099`, late frame is `C-F013`), this file.
Deleted: none. Scenario files, annotations, config and earlier source modules were NOT changed.

### 3. Decisions and assumptions (PROPOSED)
- Three per-frame outcomes: EMPTY (explicit emptiness wording), DETECTIONS, INCONCLUSIVE (no observation; unknown is never treated as empty).
- Clause-level negation ("nobody is visible", "no longer visible") yields nothing, so "the pickup truck and the person are no longer visible" is an empty frame.
- Attributes only from words before the noun; only for vehicles; person clothing is not an attribute (annotations agree). Known makes list is small.
- Actions only from explicit cues after the object; entering/exiting beat plain moving; conflicting or negated cues -> action None plus warning. Nothing inferred: the C-F004 truck gets no action.
- Hedged wording or unnumbered plurals -> confidence 0.3 (below the configured 0.6); otherwise confidence is None (not scored).
- Unlisted objects and "something" -> `unknown` with a warning. Numbers (two..five) give several observations.
- Zone/timestamp copied from the frame; observation ids `OBS-<frame>-<n>`; `entity_id` None.
- Evaluator counts duplicate annotation entries (C-F005 listed twice) once, matching ingestion's dedup.

### 4. Tests
Written: 3 files, 63 new tests. Executed (repo root, project venv):
- `python -m pytest` -> **299 passed, 0 failed** (236 before + 63 new).
- `python -m ruff check .` -> All checks passed.
- `python -m ruff format --check .` -> 62 files already formatted.
Mutation checks (temporary, reverted, suite re-run green): removing the "no longer visible" rule -> 6 tests failed; hedged confidence 0.9 -> 7 failed; letting "exit" the noun count as a verb -> 2 failed.

### 5. Scenario results (ingestion -> mock perception -> evaluator)
- **A:** 20 frames: 14 empty, 6 detections; precision/recall/F1 = 1.0; no mismatches.
- **B:** 23 frames: 14 empty, 9 detections; 1.0/1.0/1.0; no mismatches.
- **C:** 12 frames (duplicate collapsed): 9 empty, 3 with detections, 13 observations (4 detections); 1.0/1.0/1.0; 1 mismatch: C-F004 truck action expected `stationary` (annotation), mock returns None because the text only says the person is standing. Annotation left unchanged - this is a judgement call for you: either accept the annotation as an annotator inference and relax it, or keep the stricter mock.
- All frame statuses correct; 0 inconclusive; 0 invented attributes.

### 6. Limitations
- Perfect scores are weak evidence: 3 tiny hand-made scenarios and I wrote the rules while reading them. Mitigation: ~35 unit tests on other sentences. No paraphrase-robustness or real-world accuracy measurement.
- Fixed vocabulary; no coreference (an object mentioned twice in a frame gives two observations); action stated before its subject is missed; "clear" in a non-emptiness sense could mislead; confidence is not calibrated.
- No LLM backend exists; the Protocol is the only groundwork (no `LLMClient` code written - deliberately deferred).
- Docker still untested.

### 7. Recommended next step
Review the PROPOSED rules and decide on the C-F004 truck action. Then Phase 6: stage 3 context/temporal reasoning (entity tracking as hypotheses, zone state, empty periods that never span gaps, events), consuming `PerceptionReport.observations` + `IngestionReport.gaps`. Optional later: LLM-backed `Perceiver` behind `LLMClient` with mock fallback.

### 8. Git status
Nothing staged, committed or pushed by me; `.git/info/exclude` untouched; `docs/PROJECT_NOTES.md` remains excluded. Uncommitted: Phase 4 files (if not yet committed by you) plus Phase 5 changes listed above.

---

## PHASE 4 — Ingestion and validation pipeline (latest task; older sections below are unchanged history)
Date: 2026-12-15. Status: implemented and tested; design choices below are **PROPOSED** (awaiting your review). Stopped before perception.

### 1. Task completed
Stage 1 of the pipeline: raw frames + telemetry -> `IngestionReport` (validated, de-duplicated, chronologically ordered frames; duplicate / conflict / late / rejected evidence; telemetry links; monitoring gaps; issues). No perception, tracking, events, alerts, SQLite, FTS5, agent tools, dashboard or LLM code was added.

### 2. Files
Created (`src/aeris/ingestion/`): `validation.py` (raw dict -> model, `RejectedRecord`), `dedup.py` (duplicates/conflicts), `ordering.py` (sort key, late detection), `frames.py` (frame stage + sequence sanity), `telemetry.py` (telemetry stage + linking), `gaps.py` (zone gaps, sequence gaps, coverage), `models.py` (result types), `pipeline.py` (`ingest`, `ingest_raw`); `__init__.py` rewritten to export them.
Created (tests): `tests/scenarios/test_ingestion_scenarios.py`, `tests/unit/test_ingestion_frames.py`, `tests/unit/test_ingestion_gaps.py`, `tests/unit/test_ingestion_telemetry.py`, `tests/unit/ingestion_builders.py` (helper).
Modified: `src/aeris/config.py` (+`IngestionSettings.telemetry_match_tolerance_s`, default 5, on `PropertyConfig.ingestion`), `config/property.json` (+`ingestion` block), `src/aeris/datasets/loader.py` (now reuses `ingestion.validation` instead of its own copy; `RejectedRecord` moved to `aeris.ingestion.validation`, still importable from the loader), `README.md`, `CLAUDE.md` (status + section 12), `docs/PROJECT_NOTES.md` (section 21, local only), this file.
Deleted: none. Scenario files and annotations were NOT changed.
Why this layout: one responsibility per module, shared dedup for frames and telemetry, models separate from logic so later stages import only `aeris.ingestion`.

### 3. Decisions (PROPOSED unless stated)
- Conflicting duplicate ids are **quarantined**: every version kept in `conflicts`, none processed; their timestamps cannot bound gaps, but their sequence numbers count as "received" so no false missing-sequence gap appears.
- Identical duplicates: first delivery kept; extra delivery positions recorded.
- Order key (timestamp, sequence, frame_id); arrival position kept per frame; a frame is "late" if an earlier-accepted frame has a later timestamp.
- Telemetry linking: reference first (same drone, within tolerance, not rejected/conflicted), else unique nearest same-drone sample within tolerance; ties -> ambiguous, no link; a bad reference never falls back to a timestamp guess. Tolerance configurable (inclusive; 0 = exact).
- Gaps use the existing rule: silence strictly greater than 1200+300 = 1500 s. Sequence gaps: `zone=None`, one gap per consecutive missing run, bounded by trusted frames on both sides.
- **First-frame-late policy (was undefined):** no gap before a zone's first received frame or after its last; no invented start. Zone coverage (first/last frame) is reported instead; a zone never observed gets a `zone_never_observed` issue. Sequence numbers outside the received range are not "missing".
- Empty frames are received frames: they are coverage, never gaps.
- Not enforced here (assumption): a telemetry sample's own `zone` label is not cross-checked against the frame zone.

### 4. Tests actually executed
Commands run from the repo root with the project venv:
- `python -m pytest` -> **236 passed, 0 failed** (168 existing + 68 new).
- `python -m ruff check .` -> All checks passed.
- `python -m ruff format --check .` -> 54 files already formatted.
Mutation sanity (temporary, reverted): changing the gap test to `>=` fails the boundary test; disabling the ambiguity check fails the ambiguity test.

### 5. Scenario results (default config, tolerance 5 s)
- **A normal:** 20 frames, 0 issues, 0 gaps, 20/20 linked by reference.
- **B security:** 23 frames, 0 issues, 0 gaps, 23/23 linked.
- **C edge cases:** 13 deliveries -> 12 accepted; 1 identical duplicate (C-F005); 1 out-of-order (C-F009, re-ordered); 1 rejected telemetry (C-T006); 2 gaps: warehouse 03:31:00-03:57:00Z (C-F003 -> C-F013) and drone-wide missing sequence [6] (C-F005 -> C-F007, zone None); 9 frames linked, 3 unlinked with reasons: C-F007 no reference/no candidate, C-F008 reference rejected, C-F011 reference missing. Output equals the annotation's `ingestion_issues` and `expected_gaps` exactly; ground truth was not changed.

### 6. Known limitations
- Batch only: whole input processed at once; no streaming/incremental ingestion.
- A conflicting id discards both versions (conservative, loses possibly-good data); no tie-breaking policy.
- Nearest-sample linking has no interpolation and no check of the telemetry `zone`; telemetry arrival lateness is reported but does not affect linking.
- Gap detection cannot know when monitoring should have started or ended.
- Ground truth does not annotate conflicts, ambiguous telemetry or first-frame-late, so those are covered by synthetic unit tests only.
- Frame `description` content is not inspected here (that is perception).
- Dockerfile still untested.

### 7. Recommended next step
Review the PROPOSED policies above (esp. quarantine of conflicts and the first-frame policy). On approval: Phase 5, stage 2 perception (text frame -> structured observations with a mock/fallback extractor, `LLMClient` interface), consuming `IngestionReport.ordered_frames`.

### 8. Git status
Nothing staged, committed or pushed by me; no branch, remote or ignore-rule changes. Working tree has the Phase 4 changes (modified: `CLAUDE.md`, `README.md`, `config/property.json`, `docs/CLAUDE_HANDOFF.md`, `src/aeris/config.py`, `src/aeris/datasets/loader.py`, `src/aeris/ingestion/__init__.py`; new: the ingestion modules and test files above). `docs/PROJECT_NOTES.md` stays excluded from Git.

---

Phase: **3.1 — Review and refine temporal and domain assumptions**, plus **pre-commit preparation** (section above). Date: 2026-12-15.
Legend: APPROVED (user confirmed) · PROPOSED (my choice, awaiting review) · IMPLEMENTED (exists and verified by tests below).
Earlier phases: 1 planning, 2 scaffolding, 3 models + scenarios (see `CLAUDE.md` for standing decisions). No ingestion or other application logic was added.

## Pre-commit preparation (latest task; the Phase 3.1 report follows below, unchanged)
The user will personally stage, commit and push. I ran no `git add`, `git commit` or `git push`, created/switched no branch, and did not touch the remote.

**User decisions recorded (final pre-push review)**
1. `CLAUDE.md` and `docs/CLAUDE_HANDOFF.md` stay in the repository; documenting the AI-assisted workflow is intended.
2. Commit author = the user's configured GitHub identity.
3. Keep the existing `first commit`; the user's commit is the next commit on `main`.
4. No change for Windows line-ending warnings.
5. Keep the Dockerfile and document it as untested: its first line says "NOT yet built or tested", and the README says the image has never been built (Docker is not installed in the dev environment). Nothing else was changed in this step.
Final checks after these decisions: 168 tests passed, ruff check and format check clean, 0 files staged, 57 files would be committed, secret/personal/employer-name scan of those files clean after rewording two lines of this handoff.

**Changes made**
- `.gitignore`: added a generic pattern for the local assignment PDF (`*Assignment*.pdf`; the exact filename stays only in `.git/info/exclude`), `*.pem`, `*.key`, `.claude/settings.local.json`, `*.log`, `*.tmp`, `*.bak`, `tmp/`, `temp/`, `.mypy_cache/`, `.hypothesis/`, `.coverage.*`. Already present and kept: `.venv/`, `.env`, `.env.*` with `!.env.example`, `__pycache__/`, `*.py[cod]`, `*.egg-info/`, caches, `*.db/*.sqlite*`, `data/processed/*`. `docs/PROJECT_NOTES.md` was deliberately NOT added to `.gitignore`; it remains excluded only via `.git/info/exclude`. `docs/CLAUDE_HANDOFF.md` is not ignored.
- `README.md`: opening sentence now says it describes the design target rather than present capability; Limitations now states that the gap/loitering/restricted-zone rules exist only as a test-side specification. No other claims needed changing (status banner, feature table and checklist already distinguish implemented from planned).

**Security review (files that would be committed: 57)**
- Credential scan (patterns for API keys, common API-key prefixes, tokens, passwords, private keys, AWS/GitHub token formats) over all untracked, non-ignored files: no matches.
- `.env.example`: placeholders only (`ANTHROPIC_API_KEY=` empty, `AERIS_LLM_PROVIDER=mock`). No `.env` exists.
- Personal/local-path scan (user name, email, drive paths): no matches in committable files. The git remote URL contains no embedded credentials.
- The assignment PDF and `docs/PROJECT_NOTES.md` are untracked and ignored; neither is in the commit list. `.venv/` (~67 MB), `src/aeris.egg-info/`, `.pytest_cache/`, `.ruff_cache/` are ignored.
- Largest committable file is ~16 KB; no binaries.

**Scrub of assignment references (done at the user's request)**
- `CLAUDE.md`: removed the employer name, the PDF filename, the "confidential/hiring assignment" wording, the paraphrased deliverables, optional extras and evaluation weights, and two example output strings. Section 2 now lists generic project requirements taken from the project brief; the rules section no longer names the PDF.
- `pyproject.toml`: description no longer mentions the employer or assignment.
- `.gitignore`: the employer-named PDF patterns were replaced by the generic `*Assignment*.pdf`.
- `README.md`: "Assignment analysed" -> "Requirements analysed"; the walkthrough-video checklist item became "Project write-up and demo"; the example query no longer uses the assignment's wording.
- Not changed: `data/` still uses a blue Ford F150 pickup in Scenario C (a generic vehicle; say if you want a different model); `docs/PROJECT_NOTES.md` is local-only and still discusses the assignment; `.dockerignore` keeps `*.pdf`.
- A repo-wide search of committable files for the employer name, `assignment`, `pdf`, `hiring`, `evaluator`, `confidential`, `brownie`, `weight`, `walkthrough` was re-run; remaining hits are listed under "Remaining concerns".

**Remaining concerns for the user**
1. `CLAUDE.md` and `docs/CLAUDE_HANDOFF.md` still show your AI-assisted workflow (including "ChatGPT" handoffs). Fine if intended; otherwise keep them local.
2. The commit author name/email come from your Git config and will be public on GitHub.
3. The local repo already has one commit (`057c971 first commit`), so yours will be the second commit on `main`.
4. Windows may print LF/CRLF warnings on `git add`; harmless.
5. Dockerfile, Render and Streamlit remain unverified; the README says so.

**Validation (run after the edits, `.venv`)**
- `python -m pytest` -> 168 passed, 0 failed (0.37 s).
- `python -m ruff check .` -> All checks passed.
- `python -m ruff format --check .` -> 41 files already formatted.
- `git status --short`: ` M README.md`; untracked: `.dockerignore .env.example .gitignore CLAUDE.md Dockerfile config/ dashboard/ data/ docs/ pyproject.toml requirements.txt src/ tests/`. Nothing staged (`git diff --cached` empty).
- `git check-ignore`: PDF -> `.gitignore` line for `*Assignment*.pdf`; `PROJECT_NOTES.md` -> `.git/info/exclude`; `.env`, `.venv`, `*.egg-info`, `data/processed/*.db` ignored; `.env.example`, `docs/CLAUDE_HANDOFF.md`, `config/property.json` not ignored.

**Remaining issues:** the concerns above; all Phase 3.1 open items below.

---

## 1. What changed
1. **Timezones.** All timestamps are stored as timezone-aware UTC (`UtcDatetime`: naive rejected, other offsets converted to the same UTC instant). Explicit property timezone `Asia/Kolkata` in new `config/property.json`. `aeris.timeutil.to_local` / `local_date` for display/local rules only (refuse naive input). Scenario instants were shifted −5 h 30 min so the story is unchanged in local time (A 14:00–14:43 IST, B 23:45→00:20 IST, C 09:00–09:27 IST); descriptions no longer say "UTC treated as local".
2. **Loitering vs sampling.** Audit of Scenario B: gate sightings at +0/120/240/360/450 s; 360 s at B-F016 and 240 s at B-F015 were arithmetically right, but nothing defined when sparse sightings count as continuous presence, and the 1500 s coverage interval is unrelated to presence. Added `loitering.max_sighting_spacing_s = 180` (continuity tolerance), threshold 300 s inclusive, one alert per continuous run. **Scenario B was not changed** (its sightings are 90–120 s apart). Sparse evidence yields an `estimated_span` dwell and no definitive alert.
3. **Gap tolerance.** `expected_frame_interval_s = 1200` + `gap_grace_period_s = 300` → limit 1500 s (gap iff silence strictly greater). One property-wide setting replaces the old per-scenario 1200/1500/900. Model now enforces: `no_frames_in_interval` needs a zone and no sequence numbers; `missing_sequence` must have `zone=None` and list the numbers (zone never inferred).
4. **Event timing.** New `Event.timing` (`first_seen`, `within_window`, `sampled_span`, `estimated_span`) with legality per event type; times remain evidence timestamps. Same validation reused by the annotation schema.
5. **Restricted-zone rule** documented and configured (separate from `Event`): zone warehouse; person/car/suv/truck/van/vehicle (not `unknown`); `min_confidence` 0.6, unscored (None) not treated as uncertain; no exceptions; triggered by `zone_entry`.
6. **Scenario C restructured** (necessary consequence of item 3): the 1020 s warehouse silence fell inside the new 1500 s limit, so the late warehouse frame moved 09:18 → 09:27 (silence 1560 s) and IDs were renumbered: `C-F011` main_gate 09:19 (refs absent telemetry `C-T099`), `C-F012` garage 09:20 (`C-T009`), `C-F013` warehouse 09:27 (`C-T010`). Same planted problems remain.
7. New dependency **`tzdata`** (Windows has no IANA database; `Asia/Kolkata` failed without it).

## 2. Files changed and why
Created: `config/property.json` (timezone + rule parameters); `src/aeris/config.py` (`PropertyConfig`, `MonitoringRules`, `LoiteringRule`, `RestrictedZoneRule`, `load_config` — data only); `src/aeris/timeutil.py`; `tests/reference_rules.py` (test-only executable spec of loitering/gap/sequence/restricted-zone semantics); `tests/unit/test_reference_rules.py`, `tests/unit/test_timezone_and_config.py`, `tests/scenarios/test_scenario_time.py`.
Modified: `src/aeris/models/{common,frame,telemetry,observation,entity,event,alert,gap,__init__}.py` (UtcDatetime; `EventTiming`; gap scope validator); `src/aeris/datasets/annotations.py` (assumptions = `MonitoringRules`, `ExpectedEvent.timing`, gap scope validation; `RuleAssumptions` removed); `data/raw/*.json` and `data/annotations/*.json` (all six: UTC shift, descriptions, timing, assumptions block; C restructure); `tests/unit/test_models.py`, `tests/unit/test_annotation_models.py`, `tests/scenarios/test_scenario_files.py` (rewritten against new rules); `pyproject.toml`, `requirements.txt` (tzdata), `Dockerfile` (copies `config/`); `CLAUDE.md`, `README.md`, `docs/PROJECT_NOTES.md` (new §20, decision log; still git-excluded), this file.
Deleted: none. `src/aeris/datasets/loader.py` unchanged (its checks still pass). A backup of the pre-change `data/` was copied to the system temp folder (outside the repo).

## 3. Decisions made and assumptions retained
PROPOSED (my choices, need your review): continuity tolerance 180 s; grace 300 s on a 1200 s interval; `EventTiming` set and which types may use which value; empty periods are always `sampled_span`; restricted-zone applicability/confidence treatment; `ObjectType.unknown` not applicable; one alert per run / per `zone_entry`.
Retained from Phase 3: domain distinctions (empty observation / detection / event / gap) and their separate models; `None` = unknown; entity association is a hypothesis; raw frames carry no objects; annotations separate from inputs; loitering applies to people at `main_gate`, restricted zone = warehouse; ground truth is simulated, hand-authored.
Authoring honesty: the UTC shift, Scenario C restructure and annotation `timing`/`assumptions` edits were applied by a one-off script (not kept) operating on the existing files; every output was re-validated by the loader and tests. Rule definitions exist **only in tests** (`tests/reference_rules.py`); product code implements none of them.

## 4. Tests written vs executed
All tests written were executed. Commands (venv `.venv/Scripts/python`), final results:
- `python -m pytest` → **168 passed, 0 failed** (0.40 s). Per file: test_scenario_files 63, test_scenario_time 8, test_models 45, test_reference_rules 27, test_timezone_and_config 9, test_annotation_models 7, test_smoke 9. (Phase 3 baseline was 107.)
- `python -m ruff check .` → **All checks passed** (E501 and import-order issues found along the way were fixed).
- `python -m ruff format --check .` → **41 files already formatted**.
- `python -m pip check` → No broken requirements found.
Covered: UTC normalisation of `+05:30` input, naive rejection, local-date conversion at the 18:30Z boundary (both directions), unknown timezone rejected, config validation; loitering below/exactly at/above threshold (299/300/301 s), sparse sightings (400 s apart; 200 s spacing; hole splitting runs), spacing tolerance boundary (180 vs 181 s), repeated and duplicate-delivered sightings → one alert; gap boundaries (1200/1201/1400/1500/1501 s, with and without grace); zone-specific vs drone-wide gap validation; event-timing legality; restricted-zone rule table; scenario-level re-derivation of expected gaps, loitering alert (B-F016), restricted alert (B-EV12), dwell timing (A parked SUV = `estimated_span`), A's warehouse silence exactly 1200 s; all stored timestamps end in `Z`; B spans local dates 16th→17th but one UTC date.
Mutation sanity checks run by hand (then reverted, 168 passed again): changing B-AL01's trigger frame to B-F015 failed 2 tests; moving the C warehouse frame to 09:21 failed 3 tests.
Not tested: any pipeline behaviour (does not exist), Docker, Streamlit, API.

## 5. Remaining issues
- Rule semantics are specified only in test code; a divergence between that spec and the future implementation is possible until Phase 4/5 reuses it.
- The 180 s / 300 s numbers are assumptions with no empirical basis; scenario realism is limited (56 frames, hand-made).
- Gaps are evaluated per zone from received frame times only; how to handle a zone whose *first* frame is late (no preceding frame) is undefined.
- `uncertain_confidence_below` (0.6) and `restricted_zone.min_confidence` (0.6) are separate settings with the same value; consolidating is undecided.
- Sequence gaps assume the reorder window has closed; the window size is not defined yet.
- Dockerfile still unbuilt; Render and Streamlit unverified.
- Scenario C IDs/times changed, so any notes you took on the previous C-F011/F012/F013 or 09:18 are stale.

## 6. Recommended next step
After you approve or amend the above: Phase 4 — stage 1 ingestion/validation: dedup (identical vs conflicting), timestamp reordering, sequence-gap and zone-gap detection producing `MonitoringGap`s using `config/property.json`, telemetry linking — turning `tests/reference_rules.py` into real code and checking output against each scenario's `ingestion_issues` and `expected_gaps`.

## 7. Git status
Nothing was committed or pushed. `git log` still shows only the original "first commit". `git status --short`: `README.md` modified; untracked: `.dockerignore .env.example .gitignore CLAUDE.md Dockerfile config/ dashboard/ data/ docs/ pyproject.toml requirements.txt src/ tests/`. `docs/PROJECT_NOTES.md` remains excluded via `.git/info/exclude` (verified with `git check-ignore -v`); the assignment PDF is also still excluded.
