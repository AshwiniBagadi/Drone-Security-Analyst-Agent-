# CLAUDE.md — AERIS (Autonomous Environmental & Risk Intelligence System)

Persistent instructions for Claude Code sessions. Read this first, then `docs/CLAUDE_HANDOFF.md` for the latest state.

> **Status legend:** **[APPROVED]** = user confirmed · **[DEFERRED]** = approved to postpone · **[PROPOSED]** = suggested, not yet approved · **[SCAFFOLDED]** = empty module/config exists, no logic · **[IMPLEMENTED]** = working and verified.
> **Current state (Phase 11H.1 done, awaiting review; see section 26):** architecture and stack are **[APPROVED]**. **[IMPLEMENTED]:** Pydantic data models, ground-truth schema, scenario loader/consistency checker, three hand-authored scenarios, the stage-1 ingestion pipeline, the stage-2 mock perceiver (rule-based, offline), and the stage-3 reasoning layer (entity hypotheses, zone-state timelines, events, candidate events, loitering / restricted-zone findings) and the stage-5 alert engine (in-memory alert records) with tests. The ingestion design choices (conflict quarantine, telemetry-link policy, first/last-frame gap policy) are **[PROPOSED]** until the user reviews them. and the stage-4 storage layer (SQLite + FTS5 persistence and historical queries). and the stage-6 agent (explicit tool calling over the stored history, deterministic mock LLM by default) and a Gemini provider adapter + provider factory (Phase 10A; unit-tested with a fake SDK; the two opt-in live tests passed, user-run, with `gemini-3.5-flash-lite` - that verifies this integration path only, not the application). **Stage 7 is partly implemented (11B and 11B.1 reviewed; 11C to 11E reviewed; 11F AI analyst awaiting review):** `aeris.app` composition layer and the dashboard shell with Security Overview and Data status; the Alerts page with acknowledge/resolve exists (11C); Monitoring (11D), Historical Search (11E) and the AI Analyst drawer (11F) exist. **[SCAFFOLDED]:** any LLM-backed perceiver. Wait for approval before the agent or any later stage.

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
  agent/       stage 6 [IMPLEMENTED, mock LLM only]: tool registry (10 read-only tools over HistoryQueries), agent loop, time parsing, evidence/limitations, grounding check
  llm/         LLMClient interface + message models [IMPLEMENTED], MockLLMClient [IMPLEMENTED, rule-based, default]; GeminiLLMClient + factory + errors [IMPLEMENTED Phase 10A]; Anthropic client [DEFERRED]
  app/         composition layer [IMPLEMENTED Phase 11B]: settings, pipeline runner, scenario seeding, DB session, overview view model (no Streamlit)
dashboard/     stage 7 [PARTLY IMPLEMENTED]: app.py, theme.py, components.py, screens/ (run: streamlit run dashboard/app.py)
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

Currently 1288 tests (+2 opt-in live tests skipped by default) (models, config/timezone, rule boundaries, annotation schema, scenario consistency, ingestion, perception, reasoning, candidates, alerts, ambiguous-identity alerts, entry vs presence, storage/FTS5/queries, agent tools/loop/evidence/time/mock, Gemini adapter/factory with a fake SDK, app layer, dashboard AppTest, client-facing presentation) pass.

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

## 17. Agent (Phase 9) — [IMPLEMENTED with a mock model; design choices PROPOSED pending review]
- `aeris.agent.Agent(llm, queries, timezone, clock).ask(question) -> AgentAnswer`. The loop is plain Python: model -> tool calls -> `ToolRegistry.execute` (closed set of 10 read-only tools wrapping `HistoryQueries`; Pydantic-validated, unknown/invalid/failing calls become structured errors) -> results back to the model -> final answer. Capped rounds (`max_rounds`) and calls per round; bounded output size.
- Provider-independent interface in `aeris.llm` (`LLMClient.complete(messages, tools) -> LLMResponse`: final text XOR tool calls). `MockLLMClient` is a deterministic rule-based planner/renderer for offline tests; it is NOT a language model. A real provider later = one adapter, no loop changes.
- Evidence and limitations are computed in code from tool outputs (`agent/evidence.py`); an answer citing record ids no tool returned is withheld. Tool results carry explicit labels (confirmed vs candidate, entry vs presence-only, identity unconfirmed, gap = unknown, empty only with explicit evidence).
- Time: the clock is injected (never read in logic). Periods (today, yesterday, this_morning, last_7_days, last_week, YYYY-MM-DD) and naive start/end are interpreted in the property timezone; results echo the interpreted range in UTC and local time.
- The agent cannot write: no tool deletes, replaces runs or changes alert status. Deterministic rules/alerts never depend on the LLM.

## 18. Gemini provider (Phase 10A) — [IMPLEMENTED; fake-SDK tests plus 2 user-run live tests passed on gemini-3.5-flash-lite; design choices PROPOSED pending review]
- `aeris.llm.GeminiLLMClient` implements `LLMClient` with the official `google-genai` SDK (>= 2.3.0, optional extra `gemini`) through the **Interactions API in stateless mode** (`store=False`, full history in `input` each call). Chosen because it is Google's recommended API and maps 1:1 to AERIS messages; it is Beta (generateContent is the stable alternative). Default model `gemini-3.8-flash` (from Google's Interactions model list; override with `AERIS_GEMINI_MODEL`).
- Settings only via env/`.env`: `AERIS_LLM_PROVIDER=mock|gemini` (mock default), `GEMINI_API_KEY`, `AERIS_GEMINI_MODEL`. `aeris.llm.factory` validates and builds the client; the agent never knows the provider. Missing key / bad provider / bad model = `LLMConfigurationError`.
- The adapter never executes tools: functions are sent as plain declarations (no callables) and a `function_call` becomes a `ToolCall` REQUEST; `Agent` + `ToolRegistry` validate/run/refuse. Unknown tool names from Gemini are rejected by the registry.
- Errors map to `LLMProviderError.kind` (authentication, rate_limit, timeout, network, provider, invalid_request, invalid_model, empty_response, malformed_response) with fixed secret-free messages (original exception not chained, key redacted). Bounded retries (default 2) only for rate_limit/timeout/network/provider. The agent shows `user_message` in `llm_error` answers.
- Provider limits handled explicitly: Gemini "thought" steps/signatures are cached per tool-call ids and echoed back verbatim (cache miss -> rebuilt `function_call`, unverified live); narration text that arrives together with tool calls is not forwarded; tool JSON-Schema is reduced to Gemini's subset (registry still enforces constraints).
- No provider change touches reasoning, alerts, storage, tools or the mock.
- **Live-failure fix (Phase 10A.1):** the Interactions SDK raises `APIStatusError` subclasses with `status_code` (not `code`); classification now reads both, so 401/404/429/400 keep their category and permanent errors are not retried. The SDK's own retries are switched off (`HttpRetryOptions(attempts=1)`): ONE policy lives in `GeminiLLMClient._send` (max 2 retries, backoff 1/2/4/8 s capped, per-request timeout 60 s, total deadline 120 s). Requests use API version `v1beta` (documented path; SDK default was `v1`; override `AERIS_GEMINI_API_VERSION`). Failures carry sanitized `diagnostics` (kind, exception class, HTTP status, provider status/message capped at 300 chars, model, api version, attempts, elapsed) on `LLMProviderError` and `AgentAnswer.llm_diagnostics`, logged at WARNING; never keys, headers or request contents.
- **Live status:** the two opt-in live tests passed (run by the user, `gemini-3.5-flash-lite`): a basic answer, and a successful tool call through the agent with evidence and limitations. NOT verified: default model `gemini-3.8-flash` (HTTP 503), other questions/tools, answer accuracy, live error/retry behaviour, the application as a whole.
- Optional `AERIS_GEMINI_THINKING_LEVEL` (minimal|low|medium|high; unset = nothing sent) becomes `generation_config.thinking_level`; no sampling parameters are sent. `gemini-3.5-flash-lite` is a documented alternative model (test via `.env`); the default stays `gemini-3.8-flash`.

## 19. Dashboard (Phase 11B) — [IMPLEMENTED foundation; design choices PROPOSED pending review]
- `dashboard/` is UI only; it calls `aeris.app`, which composes existing parts and decides nothing. `aeris.app` never imports Streamlit.
- One DB connection per rerun (`database_session`); never cache it. Seeding never passes `replace=True`; a conflict is shown and the stored run is kept.
- Reference time = playback: records whose evidence is complete by T (gaps: started by T). Retrospective view; alert status is the current one. "Active" = new + acknowledged.
- All data is HTML-escaped in `dashboard/components.py`. Candidates are shown apart, labelled "CANDIDATE — NOT CONFIRMED". The simulation banner is always shown.
- Streamlit reloads only `app.py` on change: restart the server after editing other dashboard modules.

## 20. Product direction for the dashboard [APPROVED as direction; floating Analyst done in 11F; live modes NOT implemented]
- Visual identity approved: dark charcoal / deep purple with lilac accents. Do not replace it with a light theme (user correction, Phase 11H.1). Pixel font for the logo, banner label and large numbers only; Inter SemiBold headings and Inter text; JetBrains Mono for tables and technical values.
- **Phase 11F: floating "AERIS Analyst"** button (bottom right, all pages) opening a right-hand chat panel; existing agent and read-only tools only; answers show evidence and limitations. No fake or decorative chat UI before then.
- **Three modes, clearly separated:** Historical Analysis (exists), Live Simulation (replay scenario frames/telemetry through the real pipeline; label SIMULATED LIVE; never invent events or animate numbers), Live Monitoring (future real sources). Never label anything LIVE without a connected data source.

## 21. Alert management (Phase 11C) — [IMPLEMENTED; design choices PROPOSED pending review]
- `aeris.app.alerts` (views + `change_alert_status`) over `HistoryQueries`, `aeris.alerts.lifecycle` and `AerisDatabase.update_alert`; `dashboard/screens/alerts.py` only draws.
- Alerts are addressed by `(run_id, alert_id)`. Actions need a confirmation; resolve needs a note (<= 500 chars). The confirmation carries the history length seen; any change since = "stale", nothing written.
- No delete, no bulk or automatic status changes. Operator time (wall clock) is shown apart from scenario time.

## 22. Monitoring (Phase 11D) — [IMPLEMENTED; design choices PROPOSED pending review]
- `aeris.app.monitoring` (zone cards, zone timeline; read-only) and `dashboard/screens/monitoring.py` (drawing only). `aeris.app.zone_state` is the one place the state at the reference time is decided (Overview and Monitoring share it): "empty between samples" needs a later frame, so playback reports it as unknown.
- Timeline entries are received frames, stored gaps, or explicit "unknown". Drone-wide gaps appear on every zone as unknown, never assigned. Event/finding references appear only once the evidence behind them is complete by the reference time. Nothing is interpolated.

## 23. Historical Search (Phase 11E) — [IMPLEMENTED; design choices PROPOSED pending review]
- `aeris.app.search` (filters, five views, evidence; read-only) over `HistoryQueries`; `dashboard/screens/search.py` only draws. No new queries or schema.
- Playback: an event or candidate appears only when all its supporting frames are at or before the reference time. Vehicle history shows sightings only, never the stored entity summary (it may rest on later frames).
- Views offer only filters their query supports. Results: newest first, capped at 50 with the total stated; gaps in the range are listed as unknown.

## 24. AI Analyst (Phase 11F) — [IMPLEMENTED; design choices PROPOSED pending review]
- Floating button (`st.bottom`) opening a native right drawer (`st.dialog(position="right")`); `dashboard/screens/analyst.py` draws, `aeris.app.analyst` composes. Implements the section 20 floating-Analyst direction.
- The tools get `aeris.app.scoped_history.ScopedHistory`, never `HistoryQueries`: scenario scope and reference time are applied before the model sees anything; it is not a subclass, so unlisted methods are unreachable. A record is visible only when all its evidence is at or before the reference time.
- Small agent changes: `Agent(context=...)` adds a system line; a gap not ended by `now` is reported `still_open` without its end.
- Mock is the default; Gemini only when configured; no silent fallback; questions are independent; history only in the browser session.

## 25. Hardening, demo mode and deployment (Phase 11G) — [IMPLEMENTED; design choices PROPOSED pending review]
- `AERIS_DEMO_MODE` (real environment variable; any value other than empty/0/false/no/off is on): UI database sessions are `query_only`, `change_alert_status` refuses, no action buttons, Mock only, no key or `.env` read. Only startup seeding opens a writable session (`database_session(seeding=True)`).
- `python -m aeris.app.prepare` seeds idempotently (never `replace=True`) before Streamlit starts in the image.
- Docker image (demo mode by default, non-root, health check) and `render.yaml` exist but are **UNBUILT / NOT DEPLOYED**. Hosted filesystems are treated as temporary.
- Public docs: `README.md`, `docs/ARCHITECTURE.md`, `docs/DEMO_SCRIPT.md`, `docs/SUBMISSION_CHECKLIST.md`.

## 26. Client experience (Phase 11H) — [IMPLEMENTED; design choices PROPOSED pending review]
- 11H.1: the original dark theme was restored; 11H layout, wording and analyst changes are kept.
- Navigation: Overview, Zone Monitoring, Security Alerts, Activity History, AI Security Analyst; Demo & Settings apart. URL paths unchanged.
- Client wording lives in `dashboard/labels.py`: "Unconfirmed" for candidates, "playback time", no internal IDs by default. Only an established entry is worded "entered".
- Zone layout is a conceptual schematic and is labelled as not a map; no positions, routes or imagery.
- Analyst answers are drawn from captured tool outputs (`aeris.app.answer_view`); the agent, tools, reasoning, alert rules and schema are unchanged. Recommendations come only from alert records.

## 27. Analyst question understanding (Phase 11I) — [IMPLEMENTED; design choices PROPOSED pending review]
- `aeris.llm.intents`: deterministic question -> one `Intent` -> tool requests; no records, no agent imports. Unknown requests are `unsupported`: no look-up, never reported as "no records".
- Answers keep four cases apart: no matching records, not understood, look-up failed, partial result.
- 11I.2: filters are applied or the question refused, never dropped; several values are OR-ed (one look-up each). A named scenario narrows both providers via `ScopedHistory` and never widens scope.
- Only for the Mock: larger look-up limits (200 records) and focusing on a named alert/event. Gemini's tool loop, prompt and wording are unchanged.
- 11I.2.1: for a non-Mock provider, filters read from the question are enforced by `aeris.app.filter_guard` (model arguments discarded, other tools blocked) or the question is refused before the model is called.
- 11I.2.2: for a non-Mock provider, any word `intents.unrecognised_words` cannot account for refuses the question (allowlist, errs towards refusing). The Mock is unaffected.
- Never drop a stated time or place in a way that silently widens an answer.
- 11I.1: negated questions are refused, never answered as positive. Several subjects are all answered or the question is refused naming the part. Record ids repeat per run: label by scenario, never assume global uniqueness.
