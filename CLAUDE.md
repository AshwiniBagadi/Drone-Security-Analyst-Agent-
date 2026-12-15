# CLAUDE.md — AERIS (Autonomous Environmental & Risk Intelligence System)

Persistent instructions for Claude Code sessions. Read this first, then `docs/CLAUDE_HANDOFF.md` for the latest state.

> **Status legend:** **[APPROVED]** = user confirmed · **[DEFERRED]** = approved to postpone · **[PROPOSED]** = suggested, not yet approved · **[SCAFFOLDED]** = empty module/config exists, no logic · **[IMPLEMENTED]** = working and verified.
> **Current state (Phase 3.1 done, awaiting approval):** architecture and stack are **[APPROVED]**. **[IMPLEMENTED]:** Pydantic data models, ground-truth schema, scenario loader/consistency checker, three hand-authored scenarios, and their tests. **[SCAFFOLDED]:** the seven pipeline stages (empty). Wait for approval before ingestion or any other application logic.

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
  ingestion/   stage 1: load, validate, dedup, reorder
  perception/  stage 2: text -> structured observations (LLM / fallback)
  reasoning/   stage 3: entity tracking, zone state, events, gaps
  storage/     stage 4: SQLite schema, repos, FTS5 index
  alerts/      stage 5: rules engine, severity, dedup/cooldown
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

Currently 168 tests (models, config/timezone, rule boundaries, annotation schema, scenario consistency, smoke) pass.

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
