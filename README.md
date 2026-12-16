# AERIS — Autonomous Environmental & Risk Intelligence System

AERIS is a **Drone Security Analyst Agent** prototype. A docked drone watches a small property with four zones (Parking Lot, Main Gate, Warehouse, Garage). AERIS reads its telemetry and video frames, remembers what was seen, raises rule-based alerts with evidence, indexes every frame, and answers questions about the past.

> **Everything is simulated.** Video frames are hand-written text descriptions and telemetry is hand-written JSON. There is no drone, camera, computer-vision model or live feed. The dashboard replays stored scenarios.

## Problem

A property owner cannot watch drone footage around the clock. Labelling single frames is not enough. A useful analyst must:

- connect frames over time (the same person is still at the gate six minutes later);
- tell "the area was empty" apart from "we were not watching";
- raise an alert only when a stated rule is met, and show why;
- answer "show all truck events" later, from stored records.

## Feature specification

**Value to the owner:** fewer hours spent reviewing footage, and alerts that can be checked in seconds because each one carries the frames that caused it.

| Key requirement | How AERIS meets it |
|---|---|
| Understand activity over time | Entity hypotheses, zone timelines, entry / dwell / exit / empty-period events |
| Alert without flooding | Configurable rules, one alert per incident, cooldown |
| Never overstate | Empty, detected, inferred and not observed are four separate states; uncertain readings are "candidates" and never alert |
| Look things up | SQLite + FTS5 index of every frame; search by time, zone, object; question answering with cited records |

## What is implemented, simulated, optional and not built

| | |
|---|---|
| **Implemented** | Ingestion and validation, temporal reasoning, alert engine and lifecycle, SQLite/FTS5 storage, ten read-only agent tools and the tool-calling loop, evidence grounding, Streamlit dashboard, read-only public demo mode |
| **Simulated** | Video frames (text), telemetry, the property, the three scenarios |
| **Rule-based stand-ins** | Perception is a deterministic text extractor. The default analyst model ("Mock") is a fixed planner, not a language model: it answers common security questions and says when it does not understand one |
| **Optional** | Google Gemini as the analyst's language model (local mode only, your own key) |
| **Not built** | Real video or a vision model, live monitoring, LLM-based perception, one-sentence video summary, follow-up questions that remember the previous one, notifications, authentication |

## Architecture

```mermaid
flowchart LR
    R[data/raw<br/>frames + telemetry] --> I[1 Ingestion<br/>validate, dedup, order, gaps]
    I --> P[2 Perception<br/>rule-based]
    P --> T[3 Temporal reasoning<br/>entities, events, findings]
    T --> A[5 Alert engine]
    T --> S[(4 SQLite + FTS5)]
    A --> S
    S --> G[6 Agent<br/>10 read-only tools]
    L[Mock or Gemini] <--> G
    S --> D[7 Streamlit dashboard]
    G --> D
```

The core is deterministic Python. A language model, when used, only chooses which read-only tool to call and words the answer. It cannot create events or alerts, change records or see data outside the selected scenario and reference time.

Design details: [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md).

**Stack:** Python 3.11+, Pydantic v2, SQLite + FTS5, Streamlit, pytest, Ruff, `google-genai` (optional). No agent framework: the tool loop is plain Python.

## Data flow

1. A scenario file holds frames (`id`, time, zone, description) and telemetry samples. It contains no answers.
2. Ingestion rejects invalid records, sets aside conflicting duplicates, orders by time, links telemetry and records monitoring gaps.
3. Perception turns each frame into detections, an explicit "empty", or "inconclusive".
4. Reasoning builds events and rule findings, keeping the frame IDs as evidence.
5. The alert engine re-checks each finding against `config/property.json` and creates alerts.
6. Everything is written to SQLite in one transaction. The dashboard and the agent read from there.

## Agentic workflow

`question → model asks for a tool → AERIS validates and runs it → result returns to the model → answer`

The ten tools are `search_frames`, `search_observations`, `get_events`, `get_candidate_events`, `get_vehicle_history`, `get_alerts`, `get_alert_evidence`, `get_monitoring_gaps`, `get_location_status` and `search_text`. Rounds and calls are capped. The evidence list and limitations under each answer are computed by code from the tool results, not written by the model, and an answer citing a record no tool returned is withheld.

## Scenarios

| Key | Scenario | Frames stored | Shows |
|---|---|---|---|
| A | Normal monitoring | 20 | Routine vehicles and people, no alerts |
| B | Security incidents | 23 | Loitering at the main gate, restricted-zone entry to the warehouse |
| C | Edge cases | 12 (of 13 delivered) | Missing frames, duplicates, uncertain sightings |

## Alert rules

| Rule | Condition | Severity |
|---|---|---|
| Loitering | A person at the main gate for at least 300 s, sightings no more than 180 s apart | medium |
| Restricted-zone entry | A person or vehicle enters the warehouse, and the transition is evidenced | high |
| Restricted-zone presence | Seen in the warehouse, but no transition is evidenced | high |
| Ambiguous identity | As above, but it is unclear which tracked entity it is | medium, manual review |

- A repeat within the 1800 s cooldown joins the same incident.
- Alerts move `new → acknowledged → resolved`; history is append-only.
- Sparse sightings cannot prove continuous presence, so they produce no loitering alert.
- Unknown, uncertain or missing observations never raise an alert.
- There is no time-of-day ("after hours") rule.

Each alert stores its reason, recommended action, severity rationale, events, observations and frames.

## Screenshots

*To be added. Capture list in [docs/DEMO_SCRIPT.md](docs/DEMO_SCRIPT.md#screenshot-checklist).*

| Screen | Placeholder |
|---|---|
| Overview | `[screenshot: overview]` |
| Alert investigation with evidence | `[screenshot: alert]` |
| Activity History | `[screenshot: search]` |
| AI Security Analyst with evidence | `[screenshot: analyst]` |

## Installation

Prerequisites: Python 3.11 or newer and Git. Docker is needed only for the container.

Windows PowerShell, from the repository root:

```powershell
python -m venv .venv
```

```powershell
.venv\Scripts\python -m pip install -e ".[dashboard,gemini,dev]"
```

On macOS or Linux use `.venv/bin/python`. The `gemini` extra is only needed for Gemini and for two of the offline tests.

## Run locally

```powershell
.\run_dashboard.ps1
```

This runs `.venv\Scripts\python -m streamlit run dashboard/app.py` and refuses to start a second server on a busy port. The server lives in that terminal: **keep it open**. If it stops, the browser shows Streamlit's "Connection error" box; start it again and reload the page. Do not use a plain `streamlit run`: it may be a different, older installation that cannot run this app.

Open http://localhost:8501. No API key is needed. On first run the three scenarios are processed into `data/processed/aeris.db`. Existing runs are never replaced.

| Variable (real environment variable) | Meaning |
|---|---|
| `AERIS_DEMO_MODE` | `true` = read-only public demo |
| `AERIS_DB_PATH` | Database file (default `data/processed/aeris.db`) |
| `AERIS_DATA_DIR` | Scenario input directory (default `data/raw`) |
| `AERIS_CONFIG` | Property configuration (default `config/property.json`) |

Local mode allows alert acknowledge/resolve and has **no authentication**. Do not expose it to the internet.

## Optional: Gemini

Copy the template, then edit `.env` yourself. `.env` is git-ignored; never commit a key.

```powershell
Copy-Item .env.example .env
```

| Variable | Meaning |
|---|---|
| `GEMINI_API_KEY` | Your own Google AI Studio key |
| `AERIS_GEMINI_MODEL` | Model id (default `gemini-3.8-flash`) |
| `AERIS_GEMINI_API_VERSION` | Default `v1beta` |
| `AERIS_GEMINI_THINKING_LEVEL` | Optional: `minimal`, `low`, `medium`, `high` |

The analyst always starts on Mock. Choose Gemini in the analyst panel to send your question, and the records the tools return for it, to Google.

**Verification status:** automated tests use a fake SDK. The two opt-in live tests passed once, run by the project owner with `gemini-3.5-flash-lite`: one basic answer and one tool call. That checks the integration path only, not answer accuracy. The default model `gemini-3.8-flash` has not passed a live test (it returned HTTP 503).

## Public demo mode

Set `AERIS_DEMO_MODE` for any deployment that others can open:

```powershell
$env:AERIS_DEMO_MODE = "true"
```

- The database connection used by the app is read-only (`PRAGMA query_only`), so alert changes fail even if a button were forced.
- Only Mock is offered. No key or `.env` file is read, and Gemini cannot be built.
- Scenario selection, playback, Zone Monitoring, Security Alerts, Activity History and the AI Security Analyst all work.
- The setting is read from the server environment; nothing in the browser can change it. A misspelled value counts as on.

## Testing

```powershell
.venv\Scripts\python -m pytest -q
```

```powershell
.venv\Scripts\python -m ruff check .
```

```powershell
.venv\Scripts\python -m ruff format --check .
```

Last run (Python 3.13.9, Windows): **1027 passed, 2 skipped** (the opt-in live Gemini tests); Ruff check and format check clean. The default run makes no network calls.

The tests cover the models, ingestion, perception, reasoning, rule boundaries, alerts, storage and search, agent tools and loop, evidence, providers (fake SDK), dashboard pages, demo mode and error handling.

### Agreement with the annotated scenarios

These numbers compare pipeline output with hand-written answer keys for three small scenarios, written by the same author as the rules. They show that the rules behave as specified. **They are not real-world accuracy figures.**

| Measure (matched / expected) | A | B | C |
|---|---|---|---|
| Object detections | 6/6 | 9/9 | 4/4 |
| Confirmed events | 11/11 | 13/13 | 8/10 |
| Candidate events | none | none | 2/2 |
| Alerts | 0 expected, 0 raised | 2/2 | 0 expected, 0 raised |

No false positives were recorded in any row. The two C events not reported as confirmed are uncertain ones that AERIS reports as candidates by design. Latency, scale and language-model answer quality have not been measured.

## Docker

You need [Docker Desktop](https://www.docker.com/products/docker-desktop/) (or Docker Engine), running. No API key, `.env` file or local Python is needed. The image runs in demo mode by default, as a non-root user, with a health check.

Build it from the repository root. The first build downloads the Python base image and the pinned packages:

```powershell
docker build -t aeris .
```

Run it, then open http://localhost:8501 (stop your local dashboard first if it uses that port):

```powershell
docker run --rm -p 127.0.0.1:8501:8501 aeris
```

Check the health endpoint from a second terminal. It should print `ok`:

```powershell
curl.exe http://localhost:8501/_stcore/health
```

### Verify public demo mode

1. The log starts with three `created` lines and `Demo mode: on (read-only, mock only)`.
2. The banner on each page says "public demo, read-only" and that this is not a live drone feed.
3. Open an alert: there are no Acknowledge or Resolve buttons.
4. The AI Security Analyst offers only Mock.

**Last checked 2026-12-16** (Docker 29.10.2, Windows, Linux containers): the image built (about 880 MB) and ran healthy, the four checks above passed, and a direct database write was refused. With `--cpus 0.1 --memory 512m` it became healthy after about 87 seconds.

## Deployment (Render)

`render.yaml` is a Render Blueprint for one free Docker web service in demo mode. **AERIS has not been deployed, so the Blueprint has not been run by Render.**

1. Optionally run the Docker checks above. Then commit your changes and push them to the `main` branch on GitHub: Render builds what is on GitHub, not what is on your computer.
2. Create a [Render](https://render.com) account and sign in to the [dashboard](https://dashboard.render.com).
3. Choose **New > Blueprint**, then **Connect** next to this repository (allow Render to access it in GitHub if asked).
4. Give the Blueprint a name and pick the `main` branch. Leave the Blueprint path as `render.yaml`.
5. The list of changes should show one new web service, `aeris-demo`. Do **not** add `GEMINI_API_KEY` or any other secret.
6. Click **Deploy Blueprint**. This starts the first deploy.
7. Open the service's **Environment** page and confirm `AERIS_DEMO_MODE` is `true`. The service URL is shown at the top of the service page.

**Updating later.** Pushing code does not redeploy (`autoDeployTrigger: "off"`): use **Manual Deploy** on the service. A push that changes `render.yaml` is different: Render applies it automatically unless you set **Auto Sync** to **No** in the Blueprint's settings.

Render supplies `PORT` (10000 by default); the container reads it.

### Verify the deployment

Open the service URL in a private browser window and repeat the four demo-mode checks. `<service URL>/_stcore/health` should print `ok`. In the Render logs, look for `Demo mode: on (read-only, mock only)`.

### Free plan behaviour

As documented by Render on 2026-12-16 (see [Render's free plan page](https://render.com/docs/free)): 512 MB RAM and 0.1 CPU; the service sleeps after 15 minutes without traffic and takes about a minute to wake (AERIS also starts up again, so allow a little longer); the filesystem is temporary; 750 instance hours per month per workspace. AERIS rebuilds its database from the scenario files on each start, which is fine for a read-only demo but means it cannot keep operator alert history on such hosting. Open the site a few minutes before showing it to someone.

**Public demo URL:** *not deployed yet.*

## Repository structure

```
config/property.json     timezone and rule thresholds
data/raw/                three input scenarios
data/annotations/        answer keys, used only by tests
src/aeris/               ingestion, perception, reasoning, alerts, storage, agent, llm, app
dashboard/               Streamlit UI
tests/                   automated tests
docs/                    architecture, demo script, submission checklist, handoff
Dockerfile  render.yaml  requirements.txt  pyproject.toml
```

## Limitations

- Input is text, so visual perception is not evaluated at all.
- The text extractor and the Mock analyst understand only limited wording. Mock says when it does not understand a question, but it may also answer a narrower or broader question than the one asked, so check the evidence.
- Entity association is a hypothesis, not proof of identity.
- Three small scenarios; thresholds are hand-chosen.
- One property, one drone, one process; SQLite; not tested at scale.
- No authentication or user accounts. The public demo is read-only for that reason.
- No rate limiting on the public demo.
- Display fonts load from Google Fonts, with local fallbacks.

## Future work

Real video with a vision-language model, live ingestion from a drone, follow-up questions with conversation memory, a session summary in one sentence, notifications, authentication and roles, a larger independently annotated dataset, and persistent hosted storage.

## AI tool use

The project was built with AI coding assistance, directed and reviewed in phases. The process is described in the project report.
