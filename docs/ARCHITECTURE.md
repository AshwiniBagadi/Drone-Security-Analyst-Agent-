# AERIS architecture

A short technical description. Setup and usage are in the [README](../README.md). All input data is simulated.

## Pipeline

```mermaid
flowchart TD
    subgraph Input
        R[Scenario JSON<br/>frames + telemetry]
    end
    subgraph Deterministic core
        I[Ingestion] --> P[Perception] --> T[Temporal reasoning] --> A[Alert engine]
    end
    R --> I
    A --> DB[(SQLite + FTS5)]
    T --> DB
    DB --> H[HistoryQueries]
    H --> APP[aeris.app<br/>composition]
    APP --> UI[Streamlit dashboard]
    APP --> SH[ScopedHistory<br/>scenario + reference time]
    SH --> TOOLS[Tool registry]
    TOOLS <--> AG[Agent loop] <--> LLM[LLMClient<br/>Mock or Gemini]
    AG --> UI
```

Dependencies point one way. Later stages consume the reports of earlier ones; `aeris.app` composes and never imports Streamlit; `dashboard/` only draws.

## Terms

| Term | Meaning |
|---|---|
| Observation / detection | One thing read from one received frame |
| Empty observation | A frame was received and says nothing relevant is there |
| Event | Inferred from observations, with evidence IDs |
| Monitoring gap | Expected data did not arrive. The state is unknown, never "empty" |
| Candidate event | A possible reading of uncertain evidence. Not confirmed, never alerts |
| Entity hypothesis | A possible "same object" grouping. Not proof of identity |

## Ingestion and validation (`aeris.ingestion`)

Invalid records are rejected with a reason. Identical duplicates are kept once. Records sharing an ID with different content are quarantined, none processed. Frames are ordered by timestamp, sequence and ID, not by arrival. Telemetry is linked only on solid evidence (a valid reference, or a unique nearest sample within 5 s). Gaps are recorded per zone (more than 1500 s between frames) and drone-wide from missing sequence numbers.

## Perception (`aeris.perception`)

A `Perceiver` protocol with one implementation, `MockPerceiver`: deterministic, offline, keyword and phrase rules over the frame text. Each frame yields detections, an explicit empty observation, or "inconclusive". Unstated attributes stay unknown; hedged wording lowers confidence below the certainty threshold. A vision or language model could replace it behind the same protocol; none is wired in.

## Temporal reasoning (`aeris.reasoning`)

Associates observations into entity hypotheses, builds zone-state timelines, and infers entry, dwell, exit and empty-period events. An exit needs a later explicit empty frame with no gap before it. Ambiguous association leaves the observation unassigned. No confirmed event comes from an uncertain observation. Rule conditions are reported as *findings*.

## Alerts (`aeris.alerts`)

Consumes findings only and re-checks zone, object type, confidence, threshold and evidence. Severity is a fixed per-rule mapping, not a risk score. An incident is (rule, zone, entity) with a cooldown. "Entry" is claimed only when the transition is evidenced; otherwise the alert says "presence". Lifecycle: new, acknowledged, resolved, with append-only history. Nothing is sent anywhere.

## Storage and search (`aeris.storage`)

SQLite is the history of record. A pipeline result is written in one transaction under a `run_id`; rewriting identical content does nothing, different content is refused unless a replacement is requested explicitly (the app never does). Evidence links are foreign-key checked. FTS5 indexes frame and record text; user input is tokenised and quoted, never passed as an FTS expression. Timestamps are stored in UTC and shown in the property timezone.

## Agent (`aeris.agent`, `aeris.llm`)

`Agent.ask` loops: model response → tool calls → `ToolRegistry` validates arguments and runs them → results back → final text. The ten tools are read-only, rounds and calls are capped, and unknown or invalid calls return structured errors. Code, not the model, builds the evidence list and limitations. The clock is passed in, so answers are reproducible.

**Providers.** `LLMClient` has two implementations. `MockLLMClient` is a rule-based planner for offline use. `GeminiLLMClient` uses the Gemini Interactions API in stateless mode, sends function declarations only, applies one retry and timeout policy, and maps failures to fixed, secret-free messages. There is no silent fallback from Gemini to Mock.

## Scenario and reference-time isolation

The analyst's tools receive `ScopedHistory`, not the full query object. It applies the selected scenario and reference time before the model sees anything; a record is visible only when all its supporting evidence is at or before that time. The dashboard pages apply the same rule, so playback does not reveal later events. Alert status is the exception: it is the current status.

## Dashboard (`dashboard/`)

Pages: Overview, Zone Monitoring, Security Alerts, Activity History, AI Security Analyst, and Demo & Settings. The analyst is also a floating button on the other pages. View models come from `aeris.app`; one database connection per rerun; all data is HTML-escaped; a simulation banner is always shown.

- `theme.py` holds the colour and spacing tokens (dark theme), `components.py` the escaped HTML building blocks, `labels.py` the plain-language wording.
- The zone layout (`screens/zones.py`) is a conceptual 2x2 schematic, not a map. Each strip shows the zone's latest timeline entries (received samples, stored gaps, unknown) from `aeris.app.monitoring`.

### Structured analyst answers

The agent returns text, evidence references and a record of its tool calls, but not what the tools returned. `aeris.app.analyst` passes the agent a `ToolRegistry` subclass that keeps each successful output; the tools and the agent loop are unchanged. `aeris.app.answer_view` turns those outputs into incidents, activity, unconfirmed readings, vehicles, gaps and cited samples, and `screens/answers.py` draws them. For the Mock the short answer is composed from these records; for a language model its own wording is shown and the tables still come from the records.

## Security and safety

| Concern | Measure |
|---|---|
| Public visitors changing data | `AERIS_DEMO_MODE`: `query_only` database sessions, refusal in the application layer, no action buttons |
| API key exposure | Server-side only; not read in demo mode; never logged or shown; `.env` git-ignored and excluded from the image |
| Model overreach | Closed set of read-only tools; grounding check; scoped history |
| Hostile text | HTML escaping, parameterised SQL, quoted FTS terms, question and search length limits |
| Failures | Short messages on screen; detail to the server log |

**Not covered:** authentication, authorisation, rate limiting, encryption at rest, concurrent-load testing. Prompt injection from stored frame text could affect a real model's wording; it cannot write data or reach records outside the scope.

## Deployment

One container: `python -m aeris.app.prepare` seeds the database, then Streamlit starts. Demo mode is the image default. The image was built and run locally on 2026-12-16; `render.yaml` has not been run by Render; hosted filesystems should be treated as temporary.
