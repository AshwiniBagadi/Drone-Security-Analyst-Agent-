# CLAUDE.md — AERIS (Autonomous Environmental & Risk Intelligence System)

Persistent instructions for Claude Code sessions. Read this first, then `docs/CLAUDE_HANDOFF.md` for the latest state.

> **Status legend:** **[APPROVED]** = user confirmed · **[DEFERRED]** = approved to postpone · **[PROPOSED]** = suggested, not yet approved · **[SCAFFOLDED]** = empty module/config exists, no logic · **[IMPLEMENTED]** = working and verified.
> **Current state (Phase 8 done, awaiting review):** architecture and stack are **[APPROVED]**. **[IMPLEMENTED]:** Pydantic data models, ground-truth schema, scenario loader/consistency checker, three hand-authored scenarios, the stage-1 ingestion pipeline, the stage-2 mock perceiver (rule-based, offline), and the stage-3 reasoning layer (entity hypotheses, zone-state timelines, events, candidate events, loitering / restricted-zone findings) and the stage-5 alert engine (in-memory alert records) with tests. The ingestion design choices (conflict quarantine, telemetry-link policy, first/last-frame gap policy) are **[PROPOSED]** until the user reviews them. and the stage-4 storage layer (SQLite + FTS5 persistence and historical queries). **[SCAFFOLDED]:** stages 6, 7 (and any LLM-backed perceiver). Wait for approval before the agent or any later stage.

## 1. Project overview

AERIS is a prototype of a **Drone Security Analyst Agent**. A docked drone monitors a fixed property daily. The agent ingests telemetry and video (simulated as timestamped text frame descriptions), recognises objects/activity, keeps context across the whole observation period, raises rule-based alerts, indexes every frame, and answers questions about what it saw.

Simulated property, four zones: **Parking Lot, Main Gate, Warehouse, Garage**.

Favour a working, well-explained prototype over breadth.

## 2. Core requirements

1. Process simulated drone telemetry (e.g. position, altitude) and video frames (text descriptions are acceptable).
2. Identify objects/events (vehicles, people) and log them with context.
3. Maintain contextual memory and temporal reasoning across frames; identify empty locations and periods of inactivity.
4. Raise configurable security/safety alerts from defined rules, without flooding the operator.
5. Index every frame; support queries by time and by object.
6. Answer questions about previously observed events and summarise monitored activity.
7. Deterministic tests with predetermined expected results.

Optional: a presentable dashboard (logs, alerts, indexed frames).

Distinctions that must always hold: **empty observations**, **object detections**, **inferred events**, and **monitoring gaps** are different things; handle missing/duplicate/out-of-order frames and missing/invalid telemetry.

## 3. Architecture — [APPROVED]

Seven-stage pipeline:

```
1 Ingestion & validation -> 2 Perception -> 3 Context & temporal reasoning -> 4 Persistent storage
   -> 5 Alert engine -> 6 Agent tools & retrieval -> 7 Streamlit dashboard
```

The temporal reasoning layer must distinguish four states: **empty observations**, **object detections**, **inferred events**, **monitoring gaps**. **Never interpret missing data as proof of an empty location.**

Principles:
- **Deterministic core, LLM at the edges.** Tracking, temporal reasoning, alerting and indexing are plain tested code. The LLM handles extraction from free text, Q&A, and summaries.
- **The app must work without an API key** via deterministic mock/fallback implementations (also used for API failure).
- **No LangChain / LangGraph initially.** Agent tools and orchestration = modular Python functions with explicit tool calling.
- Datasets keep **three separate artefacts**: input data (`data/raw/`), ground-truth annotations (`data/annotations/`), AI predictions/outputs (`data/processed/`).

## 4. Technology decisions

**[APPROVED]:** Python 3.11+ · Pydantic v2 · SQLite + FTS5 · Streamlit dashboard · pytest · Ruff (lint + format) · Anthropic Claude API behind an independent `LLMClient` abstraction · Docker · Render (initial deployment target).

**[DEFERRED]:** LangChain/LangGraph; FastAPI/REST layer (not in approved stack — add only if needed); real video/VLM perception; embeddings/vector search; full dataset expansion (start with 3 scenarios); Docker build verification (Docker not installed locally); Render deployment.

**Dependencies (pyproject.toml):** core `pydantic`, `tzdata` (IANA timezone data; required on Windows); extras `llm` (anthropic), `dashboard` (streamlit), `dev` (pytest, ruff). `requirements.txt` mirrors runtime deps for Docker. Streamlit/anthropic are declared but installed only when their stage is built.

## 5. Folder structure — [SCAFFOLDED]

```
config/property.json   timezone + rule parameters
pyproject.toml  requirements.txt  Dockerfile  .dockerignore  .gitignore  .env.example
src/aeris/
  config.py    [IMPLEMENTED] PropertyConfig/MonitoringRules (data only);  timeutil.py  UTC<->local helpers
  models/      [IMPLEMENTED] Frame, TelemetrySample, Observation, Entity, Event, Alert, MonitoringGap + enums
  datasets/    [IMPLEMENTED] GroundTruth schema, scenario loader, reference/consistency checks (no pipeline logic)
  ingestion/   stage 1 [IMPLEMENTED]: validation, dedup/conflicts, ordering, telemetry links, gaps -> IngestionReport
  perception/  stage 2 [IMPLEMENTED, mock only]: Perceiver protocol, MockPerceiver, perceive_report, evaluation vs ground truth
  reasoning/   stage 3 [IMPLEMENTED]: entity association, zone timelines, visits, events + evidence, loitering / restricted-zone findings (no alerts)
  storage/     stage 4 [IMPLEMENTED]: SQLite schema + migrations, connection/transactions, writers/readers, repositories, AerisDatabase, HistoryQueries, FTS5 indexes (no reasoning/alert logic, no LLM)
  alerts/      stage 5 [IMPLEMENTED]: eligibility re-checks, config severity map, incident dedup/cooldown, AlertRecord + lifecycle, evaluation (in-memory; no delivery)
  agent/       stage 6: tool functions, orchestration, Q&A, summary
  llm/         LLMClient interface, Anthropic client, mock client
dashboard/     stage 7: Streamlit app (app.py)
data/raw/          input scenarios: scenario_{a_normal,b_security,c_edge_cases}.json (frames + telemetry, no answers)
data/annotations/  ground truth with the same file names (simulated answer keys)
data/processed/    AI predictions / generated outputs (git-ignored contents)
tests/{unit,integration,scenarios,edge_cases}/
docs/          PROJECT_NOTES.md (local only), CLAUDE_HANDOFF.md
```

Three scenarios exist [IMPLEMENTED]: (A) normal monitoring, (B) security incidents, (C) edge cases & inconsistent inputs. Raw frames are text only (no extracted objects).

## 5a. Data-model rules [domain rules APPROVED by user; implementation choices IMPLEMENTED but awaiting review]
- Empty observation = frame received, nothing relevant seen. Detection = one object in a received frame. Event = inferred from observations. Monitoring gap = expected data not received. **A missing frame is never an empty observation; an empty period never spans a gap.**
- `None` means unknown; never guess attributes. Entity association is a hypothesis, not proof of identity.
- Timestamps are timezone-aware and **stored in UTC** (`UtcDatetime`); local time (`Asia/Kolkata` from `config/property.json`) is for display/local rules only via `aeris.timeutil`; never reinterpret UTC as local. Models are frozen and forbid unknown fields.
- Rule numbers (gap interval+grace, loitering threshold + sighting-spacing continuity tolerance, restricted-zone rule) live in `config/property.json` (`aeris.config`); annotations embed the same block and a test keeps them equal.
- Sparse sightings cannot prove continuous presence; dwell is `sampled_span` only if sightings are within the tolerance, else `estimated_span` (no definitive loitering alert). Zone-specific gaps need a zone; drone-wide sequence gaps have `zone=None` (never inferred).
- Raw inputs never contain answers; ground truth lives only in `data/annotations/`.
- Event `timing` **[PROPOSED by Claude, implemented, needs user review]**: `first_seen` (entry), `within_window` (exit), `sampled_span`/`estimated_span` (dwell), `sampled_span` (empty period); evidence frames define start/end. The reference rule definitions in `tests/reference_rules.py` are a test-only spec, not product code.

## 6. Coding conventions — [APPROVED as working defaults]

- Type hints everywhere; Pydantic models at module boundaries.
- Small modules with one responsibility; no module imports "upward" (ingest → perception → memory → reasoning → alerts → store).
- Time is always an explicit parameter (no `datetime.now()` in logic) so tests are deterministic.
- LLM access only through `LLMClient`; every LLM output is validated against a schema; invalid output → fallback + logged warning.
- Alerts/events must carry the evidence (frame IDs) that produced them.
- Config (rules, zones, thresholds) lives in YAML, not hardcoded.
- Secrets only via environment variables; `.env` is git-ignored; never print or log keys.

## 7. Testing requirements

Layers: unit, integration, chronological scenario, edge-case, ground-truth AI evaluation, agent-answer evaluation, manual dashboard tests. Every important feature has predetermined expected results. An LLM is never the sole evaluator of another LLM.

Currently 584 tests (models, config/timezone, rule boundaries, annotation schema, scenario consistency, ingestion, perception, reasoning, candidates, alerts, ambiguous-identity alerts, entry vs presence, storage/FTS5/queries, smoke) pass.

Commands (use the project venv `.venv`): `python -m pytest` · `python -m ruff check .` · `python -m ruff format --check .`

- Every module ships with deterministic unit tests; no network calls in the default test run (LLM mocked/fake client).
- Scenario tests replay dataset files and compare against **ground-truth annotations** (precision/recall for events and alerts) — an LLM must never be the sole judge of its own output.
- Edge-case tests for every item in the edge-case table in `docs/PROJECT_NOTES.md` section 14.6.
- **Never claim tests passed unless they were run; paste/describe actual results.**

## 8. Development workflow

1. Work module by module; state the plan, implement, run tests, summarise, wait for review.
2. Keep changes small and reviewable. Explain important technical decisions.
3. Update docs in the same change as the code that makes them stale.
4. Work only inside the repo root; do not create duplicate projects.

## 9. Rules (binding)

- **Do not implement business logic, the dataset generator, or new modules beyond the approved scope without explicit user approval.** Install only dependencies needed for the stage being built.
- **Do not commit or push unless the user explicitly asks.**
- Never expose API keys/secrets.
- Do not claim a feature is implemented/tested unless it is.
- Do not invent requirements; ask the user when something is unspecified.
- Local-only reference material (anything excluded via `.git/info/exclude`, including `docs/PROJECT_NOTES.md`) must never be committed or quoted in public docs.

## 10. Rules for modifying files

- Read a file before editing it. Prefer targeted edits over rewrites.
- Do not delete or overwrite user files without asking.
- Do not add `docs/PROJECT_NOTES.md` to `.gitignore` or to Git; it is local-only (excluded via `.git/info/exclude`).
- Do not add features beyond the approved scope.

## 11. Rules for maintaining documentation

- `README.md`: public, professional; mark planned items as pending; never overstate status.
- `docs/PROJECT_NOTES.md`: user's private learning/interview doc; beginner-friendly; update on every important technical decision; clearly separate *proposed* from *implemented*; do not fabricate implementation details.
- `docs/CLAUDE_HANDOFF.md`: update at the end of every task (done / files / decisions / assumptions / tests actually run / issues / next task).
- This file: update status tags when the user approves or changes a decision.

## 12. Ingestion rules (Phase 4) — [IMPLEMENTED, design choices PROPOSED pending review]
- Entry points `aeris.ingestion.ingest` (models) / `ingest_raw` (dicts) return an immutable `IngestionReport`; later stages consume only that.
- Identical duplicate ids: first delivery kept, rest recorded as duplicates. **Different content for one id: quarantined** (all versions kept in `conflicts`, none processed, never overwritten).
- Frames are ordered by (timestamp, sequence, frame_id), never by arrival order; arrival positions and late arrivals are recorded.
- Zone gaps: per zone, consecutive trusted frames more than `gap_limit_s` apart (strict). Sequence gaps: drone-wide, `zone=None`, one gap per consecutive missing run. No gap before a zone's first frame or after its last; nothing before/after the received sequence range counts as missing.
- Telemetry link only on solid evidence: a frame's `telemetry_id` reference (same drone, within `ingestion.telemetry_match_tolerance_s`), else a unique nearest same-drone sample within tolerance. Unusable reference, ambiguity or no candidate means no link plus a reason.

## 13. Perception rules (Phase 5) — [IMPLEMENTED mock; design choices PROPOSED pending review]
- `aeris.perception`: `Perceiver` protocol; `MockPerceiver` (deterministic, offline); `perceive_report(IngestionReport, perceiver)`.
- Per frame: EMPTY (explicit emptiness wording -> one empty Observation), DETECTIONS, or INCONCLUSIVE (no observation; unknown is never empty).
- Nothing is guessed: attributes/actions only from explicit words; hedged wording -> confidence 0.3 (< config uncertainty threshold); unsupported/unspecified objects -> `unknown` with a warning; person clothing is not an attribute.
- No tracking (`entity_id` stays None), events or alerts here. The C-F004 truck-action annotation was corrected in Phase 6 (action unstated, because the text states none); the mock and evaluator were not changed to get there.

## 14. Reasoning rules (Phase 6) — [IMPLEMENTED; design choices PROPOSED pending review]
- `aeris.reasoning.reason(IngestionReport, PerceptionReport, config)` -> `ReasoningReport`. Reuses `Entity`, `Event`, `Observation`, `MonitoringGap`; adds only result/trace types (`AssociationDecision`, `ZoneTimeline`, `Visit`, `EventEvidence`, `LoiteringFinding`, `RestrictedZoneFinding`).
- Entity association is a hypothesis: same type, no conflicting attribute, shared attribute value OR same-zone continuity (<= `reasoning.continuity_gap_s`, no empty frame between); <= `reasoning.max_association_gap_s`. Several candidates = ambiguous = `entity_id` unset. Uncertain / unknown-type observations are never associated.
- Zone state per frame (objects / observed empty / uncertain / inconclusive) and per interval (empty span / monitoring gap / unresolved). Empty spans never cross a zone gap or an overlapping drone-wide gap. A frame with detections never proves absence.
- Events: entry (first_seen), dwell (>= 2 sightings; sampled vs estimated by `loitering.max_sighting_spacing_s`), exit (only when a later explicit empty frame confirms absence with no gap/re-sighting before it), empty period (>= 2 consecutive empty samples). **No confirmed event is inferred from an uncertain observation** (user rule). Phase 7 keeps that rule and represents the annotation's two low-confidence events (C-EV09/10) as separate candidate events (section 15).
- Loitering and restricted-zone entry are *findings* (alert inputs), never alerts. Config keys: `reasoning.*` in `config/property.json` plus the existing `monitoring.*` rules.

## 15. Candidate events and alerts (Phase 7) — [IMPLEMENTED; design choices PROPOSED pending review]
- **Candidate events** (`aeris.reasoning.CandidateEvent`, ids `CAND-nnn`) are possible interpretations of uncertain evidence (low-confidence known-type detections; certain detections whose entity association is ambiguous). They live in `ReasoningReport.candidate_events`, never in `events`, carry uncertainty reasons, why they were not confirmed, evidence ids and gap caveats, and use only an ordinal confidence label (not a probability). Unknown-type, inconclusive and missing frames produce none. Scored separately (`candidate_events` in `evaluate_reasoning`); the confirmed-event scores are unchanged.
- **Alert engine** (`aeris.alerts.generate_alerts(ReasoningReport, config)` -> `AlertReport`) consumes findings only; it never reads raw frames or candidates. It re-checks every finding (zone, object type, confidence, threshold, evidence existence, single entity) against `config/property.json` before alerting; ineligible or duplicate findings become `SuppressedAlert` records with a reason. The existing `Alert` model is reused inside `AlertRecord` (status, incident id, finding id, observation/frame ids, reason, history).
- Severity: fixed per-rule mapping in `alerts.severity` (loitering medium, restricted_zone_entry high, restricted_zone_presence high); not a risk score. Dedup: incident = (rule, zone, entity); repeated finding within `alerts.cooldown_s` of the latest evidence and without a confirmed exit is a duplicate; a confirmed exit or a longer silence starts a new incident. Lifecycle: new -> acknowledged -> resolved (operator actions, time passed in). No delivery, storage, LLM or clock.
- **Ambiguous identity (Phase 7.1)** — event certainty, identity certainty, severity and review are separate: a certain, applicable detection in the restricted zone whose entity association is ambiguous becomes a confirmed `ZONE_PRESENCE` event (no entity; not an entry/exit/dwell), a qualifying finding (`identity_ambiguous=True`, compatible hypotheses kept unmerged) and a **medium** (`alerts.ambiguous_identity_severity`) alert with `identity_confirmed=False`, `requires_manual_review=True`, a review reason, no entity id, and the same evidence. Identified entries stay high. Candidates still never alert (`CandidateEvent` is not promoted; the alert cites the confirmed presence event, the CAND ids are context only); uncertain/unknown detections still fail eligibility. Dedup: unresolved incidents key on (rule, zone, object type), end only by cooldown (no entity, no exit); the 1800 s cooldown is still provisional.
- **Entry vs presence (Phase 7.2)** — rule ids `restricted_zone_entry` and `restricted_zone_presence` are different claims. A `RestrictedZoneFinding` has `entry_established` (+ `entry_basis`, `entry_basis_observation_ids`): true only if the zone's previous sample was an explicit empty frame with no monitoring gap between, or the associated entity was last seen in another zone. Otherwise the evidence shows presence at that observation only (e.g. the zone's first-ever frame, or a gap before it) and the alert is `restricted_zone_presence`, whose message never says "entered". Severity: identified -> high for both (`alerts.severity`), ambiguous identity -> medium + manual review for both. The `ZONE_ENTRY` event type means "first observed in the zone" (`first_seen`, no later than); it does NOT by itself establish a transition: only `entry_established` does. Presence alerts are held to the annotated `restricted_zone_entry` non-alerts in evaluation.

## 16. Storage (Phase 8) — [IMPLEMENTED; design choices PROPOSED pending review]
- `aeris.storage`: `AerisDatabase(path).save_run(run_id, ingestion, reasoning, alerts, perception=None)` writes one pipeline result in ONE transaction; `HistoryQueries(db.conn)` reads. SQLite is the source of truth for history; reasoning/alert logic never touches SQL, and storage never runs rules or an LLM.
- Every record belongs to a **run** (`run_id`); domain ids (EV-001, ENT-001) restart per run, so keys are `(run_id, id)`. Evidence lists (alert -> events/observations/frames, event -> observations ...) are FK-checked link tables; JSON only for small unjoined lists. Timestamps are fixed-width UTC text; local display via `aeris.timeutil` / `local_day_bounds`.
- Same run id + identical content = no-op (never resets alert lifecycle); different content = `RunConflictError` unless `replace=True`. Alert status changes persist through `update_alert` (history append-only). Candidate events have their own table and query; `ZONE_PRESENCE` and `entry_established/entry_basis/...` are preserved.
- FTS5 is checked at open (`Fts5UnavailableError` otherwise); external-content FTS tables with mirror-only triggers; user text is tokenised and quoted, never passed as an FTS expression. Schema version = `PRAGMA user_version`; migrations in `storage/schema.py` (`MIGRATIONS`). `*.db` is git-ignored.
- Queries never turn missing data into "empty": `get_location_status` answers only from stored explicit evidence; vehicle history groups only by stored entity hypotheses and lists unassociated/ambiguous sightings separately.

