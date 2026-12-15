# AERIS — Autonomous Environmental & Risk Intelligence System

AERIS is an agentic **Drone Security Analyst** prototype. The goal: watch a simulated commercial property through a docked drone's telemetry and video observations, remember what it has seen, raise rule-based alerts, index every frame, and answer questions about past events. *This describes the design target; see the status below for what exists today.*

> **Project status: data models and initial scenarios complete (architecture approved).** The Pydantic data models, ground-truth schema, scenario loader and three hand-authored simulated scenarios exist and are tested. **The pipeline itself (ingestion, perception, reasoning, alerts, storage, agent, dashboard) is not implemented yet.** Everything marked *(planned)* is not working. See [Current status](#current-status).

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
| Frame-by-frame SQLite index queryable by time/object | Planned |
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
src/aeris/{ingestion,perception,reasoning,storage,alerts,agent,llm}/   pipeline stages (scaffold only)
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

Currently 168 tests cover the data models, timezone/config handling, rule-boundary definitions, the annotation schema, and scenario-file parsing/consistency (including ground-truth references); none yet test pipeline behaviour, which is unbuilt. Planned layers: unit, integration, chronological scenario, edge-case, ground-truth AI evaluation, agent-answer evaluation, manual dashboard checks. An LLM is never the sole evaluator of another LLM.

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
- [ ] Pipeline stages 1-6 (ingestion, perception, reasoning, storage, alerts, agent tools)
- [ ] Streamlit dashboard, Docker build, Render deployment
- [ ] Project write-up and demo

## Limitations *(by design of the plan)*

- Input is simulated text, not real video; perception quality is therefore not evaluated on pixels.
- Single process, single property; not horizontally scaled.
- Rule thresholds are hand-chosen, not learned.
- Today only the data models, configuration, and simulated datasets exist. The gap, loitering and restricted-zone rules are defined as an executable specification in the tests (`tests/reference_rules.py`), not yet as application code.

## Future scope

Real video ingestion with a vision-language model, multi-drone/multi-site streaming (queue + partitioned storage), vector search over frame embeddings, push notifications, operator feedback loop to tune rules.
