# AERIS — Autonomous Environmental & Risk Intelligence System

AERIS is an agentic **Drone Security Analyst** prototype. The goal: watch a simulated commercial property through a docked drone's telemetry and video observations, remember what it has seen, raise rule-based alerts, index every frame, and answer questions about past events. *This describes the design target; see the status below for what exists today.*

> **Project status: stages 1 (ingestion and validation), 2 (mock perception), 3 (context and temporal reasoning) 5 (alert engine) and 4 (SQLite/FTS5 storage and historical queries) implemented (architecture approved).** The Pydantic data models, ground-truth schema, scenario loader, three hand-authored simulated scenarios and the ingestion pipeline (validation, duplicate/conflict detection, ordering, telemetry linking, monitoring gaps) exist and are tested. **Stage 2 (perception) exists as a deterministic rule-based mock only; no LLM backend is wired in.** **Stage 3 (reasoning) infers entity hypotheses, zone-state timelines and confirmed events with evidence, keeps uncertain interpretations as separate *candidate events*, and reports loitering and restricted-zone conditions as findings. Stage 5 (alerts) turns qualifying confirmed findings into in-memory alert records with de-duplication and cooldown (a confirmed restricted-zone presence whose entity identity is ambiguous still raises a medium-severity alert that requires manual review, with no identity assigned; an "entry" alert is raised only when the evidence shows a transition into the zone, otherwise the alert says the object was observed present); candidate events can never raise an alert, and nothing is delivered anywhere.** The remaining stages (storage, agent, dashboard) are not implemented yet. Everything marked *(planned)* is not working. See [Current status](#current-status).

## Problem statement

A property owner cannot watch camera or drone footage around the clock. A useful agent must do more than label single frames: it must remember that the same blue SUV entered at 03:41 and left at 03:56, notice that a person has been near the main gate for too long at midnight, tell "nothing was there" apart from "we were not watching", and later answer "show all SUV events".

## Objectives

- Process simulated drone telemetry and video frames (text descriptions).
- Detect and log objects (vehicles, people) and events with context.
- Keep context across the whole observation period (temporal reasoning).
- Raise configurable security/safety alerts without flooding the operator.
- Index every frame; query by time, zone or object.
- Answer follow-up questions and summarise a monitoring session.

## Core features

| Feature | Status |
|---|---|
| Four zones: Parking Lot, Main Gate, Warehouse, Garage | Modelled; used in 3 simulated scenarios |
| Data models separating *empty observations*, *detections*, *events*, *monitoring gaps* | **Implemented** (validation only) |
| Ground-truth annotations and three simulated scenarios | **Implemented** |
| Pipeline logic that produces those four from input frames | Planned |
| Entity tracking across frames (e.g. same SUV enters/parks/exits) | Planned |
| Configurable alert rules (loitering, after-hours presence, long dwell, repeated entry, telemetry faults, monitoring gap) with de-duplication | Planned |
| Frame-by-frame SQLite index queryable by time/object | Implemented (`aeris.storage`; FTS5 text search) |
| Q&A over history and one-sentence summary | Planned |
| Web dashboard (logs, alerts, indexed frames) | Planned |
| Graceful degradation if LLM/API is unavailable | Planned |

## Architecture (approved)

A seven-stage pipeline:

```
1 Ingestion & validation -> 2 Perception -> 3 Context & temporal reasoning -> 4 Persistent storage
   -> 5 Alert engine -> 6 Agent tools & retrieval -> 7 Streamlit dashboard
```

The temporal layer keeps four things apart: **empty observations**, **object detections**, **inferred events**, and **monitoring gaps** (missing data is never treated as "empty"). Tracking, reasoning, alerting and indexing are deterministic code; the LLM is used at the edges (extraction, Q&A, summaries) behind an `LLMClient` abstraction, and the app runs without an API key using a mock/fallback client. Agent orchestration uses plain Python functions with explicit tool calling (no LangChain/LangGraph initially).

## Technology stack

Approved: Python 3.11+, Pydantic v2, SQLite + FTS5, Streamlit, pytest, Ruff, Anthropic Claude API (via abstraction), Docker, Render (initial target).
Deferred: LangChain/LangGraph, real video/VLM perception, embeddings/vector search, larger dataset.

## Repository structure

```
config/property.json    property timezone (Asia/Kolkata) + rule parameters
src/aeris/models/       data models (implemented); timestamps stored in UTC
src/aeris/config.py, timeutil.py   configuration models, UTC<->local helpers (implemented)
src/aeris/datasets/     ground-truth schema + scenario loader (implemented)
src/aeris/ingestion/   stage 1: validation, dedup/conflicts, ordering, telemetry links, gaps (implemented)
src/aeris/perception/  stage 2: Perceiver interface + deterministic mock extractor + evaluator (implemented; no LLM backend)
src/aeris/reasoning/   stage 3: entity association, zone-state timelines, events with evidence, rule findings (implemented; no alerts)
src/aeris/alerts/   stage 5: eligibility, severity mapping, incident de-duplication / cooldown, alert records and lifecycle (implemented; in-memory only)
src/aeris/storage/   stage 4: SQLite persistence, FTS5 index, historical queries
src/aeris/{agent,llm}/   pipeline stages (scaffold only)
dashboard/            Streamlit app (scaffold only)
data/raw/ (3 scenarios)   data/annotations/ (3 answer keys)   data/processed/ (future predictions)
tests/{unit,integration,scenarios,edge_cases}/
docs/                 handoff notes
pyproject.toml  requirements.txt  Dockerfile  .env.example
```

## Setup

```powershell
python -m venv .venv
.venv\Scripts\python -m pip install -e ".[dev]"
```

Optional extras (needed once those stages are built): `".[llm]"` (Anthropic SDK), `".[dashboard]"` (Streamlit). Copy `.env.example` to `.env`; an API key is optional.

## Running the application *(pending)*

The dashboard (`dashboard/app.py`) is an empty placeholder. Docker image: *(pending — Dockerfile written but never built; Docker not available in the dev environment yet)*. Render deployment: *(pending)*.

## Testing

```powershell
.venv\Scripts\python -m pytest
.venv\Scripts\python -m ruff check .
.venv\Scripts\python -m ruff format --check .
```

Currently 584 tests cover the data models, timezone/config handling, rule-boundary definitions, the annotation schema, scenario-file consistency, the mock perception stage (empty/single/multiple objects, partial and uncertain wording, unsupported or ambiguous text, scoring against ground truth), the reasoning stage (entity association, zone-state timelines, event inference, loitering and restricted-zone findings, evidence, candidate events, scoring against the annotated events), the alert stage (eligibility, severity, de-duplication, cooldown, incident lifecycle, candidate isolation, ambiguous-identity alerts that require manual review, restricted-zone entry versus presence, scoring against the annotated alerts), and the ingestion stage (duplicates, conflicts, ordering, gap boundaries, telemetry linking, and agreement with the ground-truth `ingestion_issues` and `expected_gaps` of all three scenarios). Stages after alerts (storage, agent, dashboard) are unbuilt and untested; Docker and deployment remain untested. Scores on the three small hand-made scenarios (written by the same author as the rules) show agreement with those scenarios only; they are not evidence of real-world accuracy. The storage tests cover the SQLite schema, foreign keys, atomic and idempotent writes, alert-lifecycle persistence across reopening, FTS5 search/synchronisation and the historical queries, plus a round trip of scenarios A, B and C. Planned layers: unit, integration, chronological scenario, edge-case, ground-truth AI evaluation, agent-answer evaluation, manual dashboard checks. An LLM is never the sole evaluator of another LLM.

## Example expected outputs *(illustrative targets, not real output)*

```
LOG    03:41  Parking Lot  Blue SUV entered (entity E-001)
LOG    03:45  Parking Lot  Blue SUV remains parked (4 min)
LOG    03:56  Parking Lot  Blue SUV exited after 15 min
ALERT  00:01  Main Gate    [HIGH] Person loitering at main gate (> 5 min, after hours)
GAP    02:10–02:25  Warehouse  Monitoring gap: 15 min without data (not "empty")
QUERY  "show all SUV events" -> 1 visit (E-001: entered 03:41, parked, exited 03:56)
```

## Current status

- [x] Requirements analysed; architecture and stack approved
- [x] Repository scaffolded; smoke test, Ruff and pytest configured (no business logic)
- [x] Data models, annotation schema, loader; three hand-authored annotated scenarios (normal, security incidents, edge cases)
- [x] Stage 1 ingestion and validation (`aeris.ingestion`): rejects, duplicates/conflicts, ordering, telemetry links, monitoring gaps
- [x] Stage 2 perception, mock backend (`aeris.perception`): text frame -> observations; LLM backend not built
- [x] Stage 3 reasoning (`aeris.reasoning`): entity hypotheses, zone-state timelines, events, loitering / restricted-zone findings (no alerts)
- [x] Candidate events (`aeris.reasoning`): uncertain interpretations kept apart from confirmed events
- [x] Stage 5 alert engine (`aeris.alerts`): in-memory alert records; no storage, no notification delivery
- [x] Stage 4 storage (`aeris.storage`): SQLite persistence, FTS5 text index, historical query methods; no agent, dashboard or API yet
- [ ] Pipeline stage 6 (agent tools)
- [ ] Streamlit dashboard, Docker build, Render deployment
- [ ] Project write-up and demo

## Limitations *(by design of the plan)*

- Input is simulated text, not real video; perception quality is therefore not evaluated on pixels.
- Single process, single property; not horizontally scaled.
- Rule thresholds are hand-chosen, not learned.
- Today only the data models, configuration, and simulated datasets exist. The gap, loitering and restricted-zone rules are defined as an executable specification in the tests (`tests/reference_rules.py`), not yet as application code.

## Future scope

Real video ingestion with a vision-language model, multi-drone/multi-site streaming (queue + partitioned storage), vector search over frame embeddings, push notifications, operator feedback loop to tune rules.
