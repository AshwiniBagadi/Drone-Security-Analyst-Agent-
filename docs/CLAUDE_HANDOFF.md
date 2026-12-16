# Claude → ChatGPT Handoff

## Current state (as of the deployment audit, 2026-12-16) — read this first

Sections further down are a dated history. Where they disagree with this block, this block is right.

| | |
|---|---|
| Tests | `pytest -q`: **1288 passed, 2 skipped** (opt-in live Gemini tests); `ruff check .` passed; `ruff format --check .`: 174 files formatted |
| Git | `main` at `b90eb2b`, equal to GitHub. Uncommitted: the audit's changes (see the audit section) |
| Gemini | tested with a fake SDK only since the two Phase 10A live tests; analyst filter safety never tried against the live service |
| Deployment | Docker image built and run locally; **not deployed to Render** |

**Analyst filters**
| | Mock | Gemini |
|---|---|---|
| Scenario scope and playback time | enforced | enforced |
| Filters in the question (severity, status, vehicle type, colour, activity, alert rule, zone, period) | applied; several values OR-ed, different filters AND-ed | **enforced by AERIS**: the same look-ups as the Mock; the model's own arguments are discarded |
| Filters that cannot be read or applied | refused | refused before the model is called |
| A word AERIS cannot account for ("riskiest", "dent") | ignored | refused before the model is called |
| Question with no filter | unfiltered | the model chooses; labelled "Filters chosen by the model, not enforced" |
| The wording of the answer | composed from records | the model's own words; **not** verified against the filters |


## Final review of the audit changes (latest; 2026-12-16; awaiting your Git review)

**Reviewed:** the full diff of `Dockerfile`, `render.yaml`, `README.md`, `CLAUDE.md`, `docs/ARCHITECTURE.md`, `docs/CLAUDE_HANDOFF.md`, `docs/SUBMISSION_CHECKLIST.md`. No functionality removed; no application code or tests changed.

**Corrections:**
- README said later pushes do not deploy. True for code only: Render syncs `render.yaml` changes automatically unless the Blueprint's Auto Sync is off ([Render docs](https://render.com/docs/infrastructure-as-code)). README, the `render.yaml` comment and the local notes now say so.
- README Render steps rewritten for a beginner (account, Connect, branch, Deploy Blueprint, where to confirm demo mode).
- README wake-up time now matches Render's wording (about a minute).
- `CLAUDE.md` still listed Docker verification as deferred; removed.
- Checklist said to leave `.claude/` out; `.claude/launch.json` is already tracked.

**Rechecked:** image has `AERIS_DEMO_MODE=true`, user `aeris`, `$PORT` in both start command and health check; `render.yaml` sets demo mode and no secret; 0 staged, 194 tracked, 0 untracked; `.env`, database, `.venv` and `PROJECT_NOTES.md` are ignored and untracked. No test reads any of the changed files.

**Commands:** `.venv/Scripts/python.exe -m pytest -q`: **1288 passed, 2 skipped**; `ruff check .` passed; `ruff format --check .`: 174 files already formatted. Docker was not rebuilt: since the audit's build, the only change to a build or deploy file is a `render.yaml` comment.

**Not validated:** Render has not read the Blueprint and nothing is deployed. The dashboard button names come from Render's documentation, not from clicking through.

**Remaining:** commit and push; create the Blueprint; verify the public URL; screenshots, report and demo video (none exist yet).

**Git status:** `main` at `b90eb2b`; modified, unstaged: the seven files above.

---

## Deployment readiness audit (2026-12-16)

### 1. Summary
The repository is ready for a manual Render Blueprint deployment once the changes below are committed and pushed. The Docker image was built and run. Nothing was deployed.

### 2. Repository
`HEAD` `b90eb2b` equals GitHub `refs/heads/main` (`git ls-remote`). The tree was clean at the start: no untracked files, 194 tracked. Ignored local files: `.env`, `.venv`, caches, `aeris.egg-info`, `data/processed/aeris.db`, the assignment PDF, `docs/PROJECT_NOTES.md`. None of these should be published. `.claude/launch.json`, `CLAUDE.md` and this handoff are tracked and public; keep them only if you want reviewers to see them.

### 3. Required files
Present and tracked: `Dockerfile`, `.dockerignore`, `render.yaml`, `.streamlit/config.toml`, `src/`, `tests/`, `docs/`, `requirements.txt`, `pyproject.toml`, `README.md`, `config/property.json`, `data/raw/`.

### 4. Security
- `.env` is ignored (`.gitignore:18`), not tracked, and no `.env` other than `.env.example` appears in any commit. It was not opened.
- Pattern scan of all 223 file versions in 6 commits (Google, OpenAI/Anthropic, GitHub, AWS, Slack keys, private keys, assigned keys): matches only in three test files, all labelled fake. gitleaks/trufflehog are not installed, so this is a regex scan, not a full scanner.
- No key in source, config, Docker or Render files. `.env` is excluded from the build context and none was found in the image.
- An earlier GitHub alert on a fake test key may still show in old history; close it as "Used in tests" if still open.

### 5. Docker
Correct: Python 3.13 slim, pinned dependencies, `/app`, demo mode default, user 10001, `0.0.0.0`, `$PORT`, health check. **Changed:** the image kept a leftover `build/` copy of the source; the install step now removes it.

### 6. Render
`type: web`, `runtime: docker`, `plan: free`, `healthCheckPath`, `envVars` match Render's Blueprint reference. **Changed:** deprecated `autoDeploy: false` to `autoDeployTrigger: "off"`. No secret is needed. Render has not validated the file.

### 7. Public demo (checked in the container)
Six pages loaded without exceptions; banner says read-only and not live; analyst offers only Mock; both alerts show "cannot be acknowledged or resolved" with no buttons; a direct `DELETE` failed ("attempt to write a readonly database"); re-running preparation reported all three scenarios unchanged; no `.env` is read in demo mode (code) or present (image).

### 8. Dependencies and startup
`pip check` clean; installed versions equal `requirements.txt`. Container healthy on `PORT=10000`, also after a restart; with 0.1 CPU and 512 MB healthy after about 87 s, about 81 MB used, no out-of-memory kill. `google-genai` is installed but unused in demo mode; removing it would shrink the image and break optional Gemini there.

### 9. Commands and results
- `.venv/Scripts/python.exe -m pytest -q`: **1288 passed, 2 skipped** (opt-in live tests).
- `.venv/Scripts/python.exe -m ruff check .`: passed. `ruff format --check .`: 174 files already formatted.
- `.venv/Scripts/python.exe -m pip check`: no broken requirements.
- `docker build -t aeris:audit .` (succeeded), `docker run` with `-e PORT=10000`, and again with `--cpus 0.1 --memory 512m`; `curl .../_stcore/health` returned `ok`.
- Test containers removed. The image `aeris:audit` remains on this machine.

### 10. Verified and not verified
Verified: local build and run, demo restrictions, desktop 1440x900, the alerts list at 375x812. Not verified: Render itself (build, health check, wake-up), other pages at mobile width in the container, concurrent visitors, live Gemini.

### 11. Blockers
None found in code or configuration. Deployment needs your commit and push first.

Known and accepted: no authentication or rate limiting on the public demo; sleeping free instance; temporary filesystem.

### 12. Next steps
Review, commit, push, create the Blueprint (README, "Deployment"), verify the URL, then add it to `README.md` and `docs/SUBMISSION_CHECKLIST.md`.

### 13. Git status
Nothing staged, committed or pushed by Claude. Modified: `Dockerfile`, `render.yaml`, `README.md`, `CLAUDE.md`, `docs/ARCHITECTURE.md`, `docs/CLAUDE_HANDOFF.md`, `docs/SUBMISSION_CHECKLIST.md`. `docs/PROJECT_NOTES.md` stays ignored.

---

## Phase 11I.2.2 — Unrecognised conditions are refused for Gemini (awaiting review)

> **Historical record.** Its Git status and the "Docker unverified" note are as of that phase. See **Current state**.

### 1. Work completed
A question containing a word AERIS cannot account for is now refused before Gemini is called, and the word is named. Before, "Show the riskiest alerts" went to Gemini, which could rank by its own idea of risk.

### 2. Files
| File | Change | Why |
|---|---|---|
| `src/aeris/llm/intents.py` | `unrecognised_words` and its word list | find words that are neither a known value, place, time, subject nor grammar |
| `src/aeris/app/filter_guard.py` | refusal uses it; new message lists supported filters | refuse and explain |
| `tests/unit/test_analyst_unrecognised.py` (new) | 46 test cases, fake SDK | the required cases and boundaries |
| `CLAUDE.md`, this file, `docs/PROJECT_NOTES.md` (local only) | records | |
None deleted. No change to the Mock, scoping, evidence handling, tools, agent loop, dashboard code, rules, schema or data.

### 3. Decisions and assumptions
- **A list of understood words, not a list of banned ones.** A banned list only stops modifiers someone thought of.
- The check is for non-Mock providers only. The Mock was left as it was.
- A time word counts as understood only if the time was actually read, so "overnight" or "after 09:00" is refused.
- "restricted" counts only with a place or the entry/presence rule; "restricted zone alerts" alone is refused, because it would otherwise include loitering alerts.
- A keyword search's own words are accepted: they are applied as keywords.
- It errs towards refusing. A harmless unlisted word also refuses the question.

### 4. Tests actually run
- `.venv/Scripts/python.exe -m pytest -q`: **1288 passed, 2 skipped**, 0 failed.
- `.venv/Scripts/python.exe -m ruff check .`: passed.
- `.venv/Scripts/python.exe -m ruff format --check .`: 174 files already formatted.
- No live API request.

### 5. Browser checks performed
Fake Gemini SDK and key, nonexistent `.env` path, throwaway database, full Analyst page; removed afterwards.
| Question | 1440x900 | 375x812 |
|---|---|---|
| "Show high-severity alerts" | enforced | enforced |
| "Show high and medium alerts" | both enforced | both enforced |
| "What alerts were raised?" | answered, "not enforced" | same |
| Unsupported condition | "riskiest" refused | "vehicles with a dent" refused |
No page overflow or Streamlit exception. The server log showed 12 fake model calls: two for each of the six answered questions, none for the refusals.

### 6. Limitations and untested cases
- **Ordinary questions can be refused** when they use a word not on the list, for example "What should I investigate first?" (ranking), "What happened while I was away?", "List the alerts from the weekend". The user can rephrase or use Mock.
- A listed word used with a narrowing meaning is not caught: e.g. "did anyone look inside?" or a word order that changes meaning. The check looks at words, not sentences.
- Some questions were already refused by the parser and still are ("When did the blue truck arrive?").
- Gemini's prose is still not verified; live behaviour is untested.
- English only. Not checked in the browser this phase: drawer, Mock, provider errors, scenario refusals.

### 7. Next steps
Your review, then `docs/SUBMISSION_CHECKLIST.md`. Docker and deployment remain unverified.

### 8. Git status
Branch `main`, last commit `6f15145`. Nothing staged, committed or pushed by Claude. Modified: `CLAUDE.md`, `dashboard/screens/answers.py`, `docs/CLAUDE_HANDOFF.md`, `src/aeris/app/analyst.py`, `src/aeris/app/answer_view.py`, `src/aeris/llm/intents.py`, `tests/unit/test_analyst_filters.py`. New: `src/aeris/app/filter_guard.py`, `tests/unit/test_analyst_gemini_filters.py`, `tests/unit/test_analyst_unrecognised.py`. `docs/PROJECT_NOTES.md` stays ignored.

---

## Phase 11I.2.1 — Gemini filter safety (awaiting review)

> **Historical record.** Its limitation about unknown qualifying words is addressed by 11I.2.2; its test count and Git status are as of that phase. See **Current state**.

**Problem.** Gemini chose its own tool arguments, so "high and medium severity alerts" could return every alert, or only the high ones.

**Changes**
| File | Change |
|---|---|
| `src/aeris/app/filter_guard.py` (new) | refusal rule; `FilterGuard` tool registry that runs the required look-ups |
| `src/aeris/app/analyst.py` | uses the guard for non-Mock providers |
| `src/aeris/app/answer_view.py` | `Records.enforced` and `Records.ran` (what actually ran) |
| `src/aeris/llm/intents.py` | `mentions_filter` |
| `dashboard/screens/answers.py` | disclosure wording; a blocked look-up is not shown as "could not be retrieved" |
| `tests/unit/test_analyst_gemini_filters.py` (new) | 31 test cases, fake SDK |
| `CLAUDE.md`, this file, `docs/PROJECT_NOTES.md` (local only) | records |

Also uncommitted from the previous task: `tests/unit/test_analyst_filters.py`. No change to ingestion, perception, reasoning, alert rules, schema, data, the agent loop, tool definitions, the system prompt or the theme. No new dependency.

**How enforcement works (Gemini)**
1. The question is read by the same deterministic rules as the Mock (`aeris.llm.intents`).
2. If it has filters, each tool Gemini asks for runs with the arguments from the question, one run per value, results combined without repeats. Gemini's arguments are ignored, including extra narrowing ones.
3. A tool that cannot apply the filters is blocked and returns no records.
4. Alert evidence is returned only for an alert those filters match.
5. If Gemini runs no look-up that applies the filters, its reply is not shown.
6. A required look-up Gemini skipped is named under Limitations.
All of this happens above `ScopedHistory`, which still applies scenario and playback time first.

**Refused before Gemini is called** ("Not searched"): "blue cars and trucks", "show high vehicles", "alerts for a person", "show the latest alert", "vehicles with plate KA01", "alerts but not at the gate", "alerts in the last 2 hours", "high alerts and vehicles at the gate" (different filters for two subjects), an invalid or split scenario list, and any question the rules cannot classify that contains a filter word. The message suggests a rewording or Mock.

**Tests actually run:** results in "Current state" above. No live API request.

**Browser (performed):** temporary launcher with a fake Gemini SDK and key, nonexistent `.env` path and throwaway database, removed afterwards. Full Analyst page only. 1440x900: enforced severities, multi-subject refusal, unfiltered question. 375x812: severity in scenario B, "show high vehicles" refusal, enforced severities. No page overflow, exception or false "Partial result". Not checked this time: the drawer, the Mock, provider errors.

**Limitations**
- Gemini can now answer fewer questions: anything with filters the rules cannot read is refused.
- The rules are keyword lists. A qualifying word they do not know ("riskiest", "with a dent") is not recognised as a filter: a question with no other filter goes to Gemini unrestricted and is labelled "not enforced"; with one, only the known filter is enforced.
- Gemini's prose is not checked against the filters. Tables, evidence and the filter line come from records.
- Questions about one record id are not narrowed to it for Gemini.
- Changing page resets the provider choice to Mock.

**Next:** your review, then `docs/SUBMISSION_CHECKLIST.md`.

---

## Phase 11I.2 final refinements (awaiting review)

> **Historical record.** Superseded by 11I.2.1: Gemini filters are now enforced or refused; the test count and Git status below are those of that time. See **Current state** at the top.

### 1. Task completed
The brief was checked against the existing Phase 11I.2 work (below). Multi-value filters and scenario scoping for both providers already existed. Only these gaps were fixed:
- Answers did not state which filters were applied. They now do.
- A scenario list such as "B as well as C" or "B and D" was partly read; with Gemini the rest was silently ignored. Lists are now read in full, and a scenario that does not exist refuses the question.
- "Scenario B alerts and scenario A vehicles" searched both scenarios for both subjects. It is now refused.
- "latest/first/oldest alert", a plate number and a vehicle make were silently ignored by the Mock. They are now refused.

### 2. Files (none created or deleted)
| File | Change |
|---|---|
| `dashboard/screens/answers.py` | "Filters applied" line, built from the arguments of the look-ups that ran |
| `src/aeris/llm/intents.py` | scenario list parsing; refusal of asks no look-up can express |
| `src/aeris/app/analyst.py` | "scenarios B and C" wording in the context line |
| `tests/unit/test_analyst_filters.py` | 30 new test cases |
| `CLAUDE.md` | test count only |
| `docs/CLAUDE_HANDOFF.md`, `docs/PROJECT_NOTES.md` (local only) | this record |

### 3. Decisions and assumptions
- The filter line reports what actually ran, not what was asked. For Gemini it is headed "Filters the model used"; only scenario and playback time are enforced for Gemini, so it may say "none" for a severity question. That is shown, not hidden.
- Scenario and time scope stay enforced in `ScopedHistory` (tool layer), before any model call. Gemini is narrowed, not refused, because this is enforceable.
- A scenario is named once, as one list. Two separate mentions are refused rather than guessed.
- No change to ingestion, perception, reasoning, alert rules, schema, data, tools, agent loop or theme. No new dependencies.

### 4. Tests actually run
- `.venv/Scripts/python.exe -m pytest -q`: **1211 passed, 2 skipped** (opt-in live Gemini tests), 0 failed.
- `.venv/Scripts/python.exe -m ruff check .`: passed.
- `.venv/Scripts/python.exe -m ruff format --check .`: 171 files already formatted.
- No live API request.

### 5. Browser checks performed
A temporary launcher ran the real `dashboard/app.py` with `AERIS_ENV_FILE` pointed at a nonexistent file, so `.env` was never read. Launcher, temporary database and `launch.json` entries were removed afterwards. Text and widths were measured by script, with some screenshots.

| Feature | 1440x900 | 375x812 |
|---|---|---|
| Mock: two severities, two zones, "scenarios B and C" | pass (full page) | pass (full page) |
| Mock: two vehicle types, "scenario B", "vehicles in scenario A" | pass | scenario B pass (drawer); other two not run |
| Mock: unsupported combination, invalid scenario | pass | pass |
| Mock: "latest alert" refusal | pass | not run |
| Scenario outside selection (scope A, ask B) | pass | not run |
| Invalid Gemini model setting (config error) | message shown, Gemini hidden | overflow measured 0; message not viewed (sidebar covered it) |
| Fake Gemini: scenario B, invalid scenario, rate-limit error | pass (full page) | error view seen after resizing; not re-asked |

No page or drawer horizontal overflow, no Streamlit exception, no page control outside the viewport where measured. On mobile, wide tables scroll inside their own box. The normal Mock run used the existing `data/processed/aeris.db` (questions only; no alert actions). Demo mode was not re-checked.

### 6. Limitations
- The Mock is keyword rules. Words it does not know (other adjectives, other makes) are still ignored; the "Filters applied" line shows that nothing was narrowed by them.
- Scenario words used in another sense are refused.
- Gemini is tested with a fake SDK only; live behaviour is unverified, and its severity/zone/type choices are not enforced.
- Changing page resets the provider choice to Mock (seen in an earlier check; unchanged).

### 7. Remaining work
Final project verification: review this, then the submission checklist (`docs/SUBMISSION_CHECKLIST.md`). Docker build and deployment remain unverified.

### 8. Git status
Branch `main`. Nothing staged, committed or pushed by Claude. The earlier secret-alert fix has since been committed by the user (`6f15145`). Modified, uncommitted: the four code/test files above, `CLAUDE.md` and this handoff. `docs/PROJECT_NOTES.md` stays ignored.

## Security — GitHub secret-scanning alert, "Google API Key" (awaiting review; since committed as 6f15145)

> **Historical record.** Since committed as `6f15145`; "not committed" and the 1181 count below are as of that task. See **Current state** at the top.

**Alert:** `tests/unit/gemini_fakes.py` line 5, commit `10145ff9` (on `main` and `origin/main`). No secret values are recorded here.

**Outcome: not a real credential.** A test constant in the Google key format. It contains the word "fake" and a counting digit run, and has very low randomness (11 distinct characters). `.env` was not opened, so it was not compared with any real key; the key was not tried against any service.

**History:** all four commits were scanned. Three distinct key-prefixed strings exist, all fabricated test values, all only in `10145ff9`: the flagged one, one in `test_gemini_client.py` and one in `test_gemini_diagnostics.py`. No other credential shapes were found in tracked files; `.env` is not tracked and `.env.example` key lines are empty.

**Changed (not committed):** the three test files above. Fake values are now labelled "NOT-A-REAL-KEY" and joined at run time, so the files hold no key-shaped text while redaction is still exercised. History still contains the old fake values; no rewrite was done or is needed.

**Tests actually run:** Gemini and factory tests 127 passed; full suite 1181 passed, 2 skipped (live tests, not run); `ruff check .` passed; `ruff format` applied to one of the edited files.

**To do in GitHub (user):** Security tab, Secret scanning, open the alert, Close as "Used in tests", with a comment that the value was fabricated. No key rotation is needed for this alert.

## Phase 11I.2 — Strict filter semantics and provider scope (awaiting review)

> **Historical record.** Superseded by 11I.2.1 for Gemini filters; "latest" and "first" are now refused by the Mock. Test count and Git status are as of that phase. See **Current state** at the top.

**Done**
- Several values for one filter are OR-ed: one look-up per value, records de-duplicated. Severity, status, vehicle type, colour, event type, alert rule, zone. Different filters stay AND-ed; time, scenario and playback scope are unchanged. "blue cars and red trucks" looks up those two pairs, not the four combinations.
- A filter that cannot be applied refuses the question (no look-up): it is unclear which part it belongs to ("blue cars and trucks"), the subject has no such filter ("show high vehicles", "alerts for a person", "low confidence alerts"), a place or time on a keyword search, or more than 20 look-ups.
- Words that were silently ignored are now read: unresolved/open/active/outstanding (= new or acknowledged), severe, minor, purple/pink/maroon/beige.
- A date after two places ("gate and warehouse on 17 January") is no longer read as an unknown part.
- A named scenario now narrows Mock **and** Gemini, before any model call, through `ScopedHistory`. A scenario outside the dashboard scope is refused without calling the model. Naming one never widens the scope. The answer's "Context" line names the scenario searched.
- An unclear scenario mention ("scenarios a to c", "the second scenario", "B scenario", or a negation next to a scenario) is refused for both providers.

**Supersedes 11I.1:** two values no longer drop the filter; Gemini is now narrowed.

**Files:** `src/aeris/llm/intents.py`, `src/aeris/app/analyst.py`, `src/aeris/app/answer_view.py` (merges one vehicle's sightings across look-ups; `refused` flag), `dashboard/screens/analyst.py` (context line), `dashboard/screens/answers.py` (per-subject counts, "Not searched" chip, partial-failure wording), `tests/unit/test_analyst_filters.py` (new), `test_analyst_safety.py`, `test_dashboard_analyst.py`. No change to ingestion, perception, reasoning, alert rules, data, ground truth, schema, tools, agent loop or theme. No new dependencies.

**Tests actually run:** `python -m pytest -q` 1181 passed, 2 skipped (opt-in live Gemini tests); `ruff check .` passed; `ruff format --check .` 171 files formatted.

**Browser checks (performed):** temporary local harness on port 8611 with a **fake** Gemini SDK, a fake key, `.env` reading stubbed out and a throwaway database; no live request. Harness, database and temporary `launch.json` entry removed afterwards.
- 1440x900, full page: multi severity, multi vehicle type, two zones, scenario B under All, unsupported combinations, multi-subject (Mock); scenario B, unclear scenario, provider rate-limit error (fake Gemini); scenario B under scope A refused.
- 1440x900 drawer: scenario C (Mock and fake Gemini), provider error.
- 375x812 drawer: scenario B, unclear scenario and provider error (fake Gemini); multi severity, types, zones, refusal, multi-subject (Mock). 375x812 full page: severity + zones, refusal, scenario B.
- No page or drawer overflow measured, no Streamlit exception. Checks were mostly scripted text and width measurements, with a few screenshots.

**Limitations**
- The Mock is still keyword rules. Words it does not know as filters (for example "latest", "first", adjectives outside the lists) are ignored, so a question using them can get the unfiltered list.
- Negation next to a scenario name is refused for Gemini too, even if the negation is about something else.
- "scenario" used in another sense is refused.
- Filters other than scenario are only enforced for the Mock; Gemini chooses its own tool arguments.
- Gemini was tested with a fake SDK only; live behaviour is unverified.
- Moving to another page resets the provider choice to Mock (seen in the browser; not changed here).

**Git:** branch `main`, nothing staged, nothing committed or pushed. `git status --short`: 65 entries. Restart a running dashboard to load the changes.

**Next:** your review.

## Phase 11I.1 — Analyst query safety and several subjects (awaiting review)

> **Historical record.** Superseded by 11I.2 and later: two values are now OR-ed instead of dropped, and a named scenario now narrows Gemini too. The test count and Git section are as of that phase. See **Current state** at the top.

Offline Mock only, unless stated. Supersedes these 11I limitations: negations answered as positive, one of two subjects answered, two places widened to all zones.

### 1. Negations
Any negating wording is refused before any look-up: not, no, n't (also "dont", "wasnt"), never, none, nothing, without, except, excluding, but, outside, other than, apart from, rather than, instead of, zero, free of, clear of, omit, ignore, skip, hide, lacking, unaffected, non-.
This is deliberately blunt: "periods that were not monitored" and "alerts not acknowledged" are refused too (say "monitoring gaps", "unacknowledged alerts"). It is a word list, so a negation phrased without these words can still slip through.

### 2. Several subjects
- The question is split at "and", "or", commas, "?", "plus", "also", "then", "as well as", "along with", "versus". A piece that only qualifies ("warehouse", "high") stays with its neighbour.
- Can be combined: summary, suspicious activity, alerts, events, gaps, unconfirmed activity, vehicles, sightings. One labelled statement and a table per subject; identical calls made once; records de-duplicated by (run, id).
- Refused with the part named: an unknown part ("alerts and the weather"), zone-empty / explanation / evidence / frames / search together with another subject, two subjects in one phrase ("vehicle alerts", "suspicious vehicles"), two different periods, two record ids, more than 20 look-ups. Nothing is half-answered.
- Places: every named zone is searched. A place applies only to the part it was said with ("alerts at the gate and gaps": gaps cover all zones, stated in the answer), except after a bare verb ("who entered or left the warehouse").
- Two values for one filter ("high and medium", "cars and trucks") drop that filter, so the result is wider; rows show the values.

### 3. Repeated ids across scenarios
- Tools and alert evidence were already addressed by (run id, record id).
- An id that matches in several scenarios is shown once per scenario with a note saying they are different records; the evidence table now has a Scenario column.
- "in scenario B" (or "scenarios A and C") narrows the search to those runs. A scenario outside the selected scope is refused; naming one never widens the scope. Gemini is not narrowed this way.

### Files
Modified: `src/aeris/llm/intents.py`, `src/aeris/llm/mock.py`, `src/aeris/app/analyst.py`, `dashboard/screens/answers.py`, `tests/unit/test_analyst_questions.py`, this file, `CLAUDE.md`, `docs/PROJECT_NOTES.md` (local only). Created: `tests/unit/test_analyst_safety.py`. No change to ingestion, perception, reasoning, alert rules, tools, data, ground truth, schema, dependencies or theme.
Also fixed: an All-scenario "suspicious activity" answer drew a "Confirmed 0" column although events were never looked up.

### Tests
`pytest -q`: **1130 passed, 2 skipped** (opt-in live Gemini tests). `ruff check .` passed; `ruff format --check .`: 170 files already formatted.

### Browser checks (demo mode, port 8611, Mock, All scenarios)
- 1440x900: "Show alerts not in the warehouse." gave "Question not understood"; "Summarise vehicles and security alerts." gave both statements and both tables; no exception or page overflow.
- 375x812: "Show evidence for EV-003" showed three labelled matches and, after the evidence-column fix, a Scenario column in both tables; no page overflow. Wide tables scroll sideways.
- Not checked in the browser: the drawer, refusals for unsupported combinations, naming a scenario, failure states.

### Git
Branch `main`; nothing staged, committed or pushed. Phase 8 onward is still uncommitted. `.env` not read; no live request.

---

## Phase 11I — AI Security Analyst: question understanding and answers (awaiting review)

> **Historical record.** Several limitations below were fixed in 11I.1 to 11I.2.1 (negations, two subjects, two places, several values, scenario names, Gemini filters). Test counts are as of that phase. See **Current state** at the top.

### Why
"summarize everything" matched no rule, fell through to a keyword search for those two words, found nothing and was reported as "No matching records". Any unrecognised question could do the same.

### Supported intents (offline Mock)
| Intent | Example wording | Tools |
|---|---|---|
| summary (optionally one zone / period) | summarise everything; what happened today / near the gate / between 23:45 and 00:10 | alerts, events, candidates, gaps, then observations |
| suspicious | was there suspicious activity; any intruders; anything wrong | alerts, candidates, gaps |
| alerts | what alerts were raised; high-priority alerts; anyone loitering | alerts |
| alert_explain | explain ALR-002; why was the warehouse alert raised | alerts, then alert evidence |
| events / event_evidence | show events; who entered the warehouse; evidence for EV-003 | events |
| zone_status | is the warehouse empty (at 09:10) | observations + gaps, or location status |
| vehicles | which vehicles were detected; vehicle history | vehicle history |
| gaps | monitoring gaps; blind spots; was the camera offline | gaps |
| candidates / observations / frames / search | unconfirmed events; who was seen; frames mentioning a van; search for a forklift | the matching tool |

### Question understanding decisions
- Rules live in `aeris.llm.intents` (provider-independent, no records). The Mock uses them; Gemini plans its own calls as before.
- A bare unknown word ("forklift") is no longer searched; ask "search for a forklift". This changes earlier behaviour on purpose.
- Refused as not understood: change requests ("delete all alerts": the analyst is read-only), times it cannot read ("last night", "past 2 hours"), and a single clock time anywhere except "was <zone> empty at".
- Two places in one question: no zone filter (the answer is wider, never silently narrower).
- A clock-only range is placed on the reference day, crossing midnight if needed; with All scenarios that is the last scenario's date, and an empty result states the dates searched.

### How answers are built
- Summary: counts and alert headlines from the records; with All, a per-scenario findings table and a Scenario column. Sections with no records are not drawn. Order: summary, counts, by scenario, alerts, important activity, unconfirmed, vehicles, zone activity, monitoring gaps, evidence, recommended review (only from alert records), limitations, method.
- Four separate cases: no matching records; question not understood; could not retrieve; partial result (names what is missing).
- Candidates stay in their own table; only an established entry is worded "entered"; a gap is "Unknown, not empty"; "empty" describes one sample only.
- Record ids appear only in the evidence and method sections.
- Gemini: its text is shown as written; the tables come from whatever its tool calls returned. Mock only: look-up limits raised to 200 records (the default 25 would have cut later scenarios out of an All summary), and a named alert/event is the only one drawn.

### Files
Created: `src/aeris/llm/intents.py`, `tests/unit/test_analyst_questions.py`. Modified: `src/aeris/llm/mock.py`, `src/aeris/agent/evidence.py` (a failed look-up adds an "incomplete" limitation), `src/aeris/app/analyst.py`, `src/aeris/app/answer_view.py`, `dashboard/screens/analyst.py` (examples; hidden once a question is asked), `dashboard/screens/answers.py`, `tests/unit/test_llm_mock.py`, `test_agent_evidence.py`, `test_app_analyst.py`, `test_client_experience.py`, `README.md`, `CLAUDE.md` (section 27), this file, `docs/PROJECT_NOTES.md` (local only). No change to ingestion, perception, reasoning, alert rules, tools, data, ground truth, schema, dependencies or theme.

### Tests
`pytest -q`: **1071 passed, 2 skipped** (skips are the opt-in live Gemini tests). `ruff check .` passed; `ruff format --check .`: 169 files already formatted. Gemini paths were tested with the fake SDK only.

### Browser checks (demo mode, port 8611, Mock)
- 1440x900: analyst page with the six examples; "Summarise all security activity" on All scenarios; no exception or page-level overflow; original dark theme.
- 375x812: analyst drawer; an unsupported question showed "Question not understood"; "summarize everything" showed the summary. No page or drawer overflow; wide tables scroll sideways inside their own box.
- After these checks two small text changes were made (the punctuation of the example list in the "not understood" reply, and refusing a single clock time). They are covered by tests, not re-checked in the browser.
- Not checked in the browser: other intents, tool-failure and partial states, scenarios A/B/C separately, Gemini.

### Known limitations
- Rule-based: unusual wording is refused, and a question mixing two subjects is answered for one ("vehicles and alerts" answers alerts).
- Negations ("alerts not in the warehouse") are not understood and may be answered as if positive.
- Event ids repeat per scenario, so "evidence for EV-003" on All shows one per scenario.
- Findings tables show 8 rows (zone activity is never cut); the evidence table shows 20 samples.
- On a phone, tables need sideways scrolling.

### Git
Branch `main`; nothing staged, committed or pushed. The Phase 8 onward work is still uncommitted. `.env` not read; no live request.

---

## BUG FIX — Streamlit Connection Stability (awaiting review)

### 1. Root cause
The popup means the browser cannot reach a Streamlit server. In the case that could be examined, **no server was running**: the Browser pane still had tabs on port 8502, a preview server that Claude started for verification, stopped with `preview_stop`, and did not close the tabs for. That was a process/verification mistake, not an application defect. **Not confirmed:** that every occurrence the user saw was this one. The screenshot mentioned in the report did not reach the session, so its URL and time are unknown.

### 2. Evidence
- No Python process and no listener on ports 8500-8510 when the report arrived.
- The open tab showed the popup on `localhost:8502`; its console had repeated `ERR_CONNECTION_REFUSED`; the preview log says that server was stopped 14 minutes earlier.
- Reproduced deliberately: stopping a running server produced the same popup within 20 seconds.
- User's terminal tab 3: (a) plain `streamlit run` used a global Streamlit **1.52.1** and crashed every run with `TypeError: ... unexpected keyword argument 'position'`; (b) the venv run (1.68.0) started normally. Both sessions end in `Stopping...`, so after that no server was left.
- Preview logs contain `ConnectionResetError [WinError 10054]` from asyncio when a page is reloaded or navigated away. The server stayed healthy through it; it is Windows noise, not a crash.
- Code review found no rerun loop, no cached or cross-thread SQLite connection, and no file-watcher or auto-reload setting that restarts the process.

### 3. Files
Created: `run_dashboard.ps1`, `tests/unit/test_run_script.py`. Modified: `README.md` (run instructions), this file, `docs/PROJECT_NOTES.md` (local only). No application code, theme, data, schema or dependency change.

### 4. Fix
`run_dashboard.ps1` starts the app with the project's own interpreter, refuses to start on a port already in use, and says that the server stops when its window closes. Nothing hides the popup or reloads the page. Preview tabs are now closed when a verification server is stopped.
The script does **not** keep a server alive after its window closes, and does not stop anyone from typing plain `streamlit run`.

### 5. Tests
`pytest -q`: **1029 passed, 2 skipped** (opt-in live tests). `ruff check .` passed; `ruff format --check .`: 167 files. The script was also run for real: it refused busy port 8501, and on port 8611 it served `/_stcore/health` = ok before being stopped.

### 6. Browser and stability checks
One server, local mode, with `AERIS_ENV_FILE` pointed at a non-existent file so `.env` was never read:
- 1440x900: 3 scripted rounds (93 steps): all six pages under scenarios A, B, C and All, a Mock question, an alert's details, the analyst drawer opened and closed. Then playback slider moved both ways and one keyword search.
- 375x812: 1 round (31 steps).
- Idle about 6 minutes, then navigated: still connected.
- Health polled every 5 s for 10 minutes: 117 of 117 ok, same server process throughout.
- A page watcher recorded no connection error or traceback.
Not tested: hours-long idle, sleep/hibernate, network changes, other browsers, Gemini requests, a deployed host.

### 7. Remaining risks
- Closing the terminal, Ctrl+C, sleep or shutdown ends the server and the popup will appear. That is expected.
- A browser reconnecting after a laptop sleep or network change may show the popup briefly; not tested.
- The machine's global Streamlit is still old. Using the script or the venv command avoids it.
- Streamlit also listens on the local network address by default, and local mode has no authentication. Unchanged here.

### 8. Git status
Branch `main`; nothing staged, committed or pushed. Earlier phases' changes remain uncommitted; this fix adds two untracked files and edits `README.md` and this file.


## PHASE 11H.1 — Original Theme Restoration (awaiting review)

The light theme of 11H was not the intended direction. The original dark identity is restored; this is a styling correction only. Nothing staged, committed, pushed or deployed; no live Gemini request; `.env` not read; no backend, data, schema or dependency change.

### Theme changes
- `.streamlit/config.toml`: restored to the pre-11H content (base dark, primary `#a78bfa`, background `#0d0c12`, secondary `#171324`, text `#e9e6f5`, border `#3b3159`).
- `dashboard/theme.py`: rebuilt from the pre-11H stylesheet (dot-grid background, pixel shadows, square borders, original severity colours). The 11H elements (callout, 2x2 zone layout, sample marks and legend, answer sections, tables) are restyled on the same tokens.
- Logo colours restored (`#a78bfa`, `#ffd166`, wordmark `#e9e6f5`). Status tones restored (new yellow, acknowledged blue). Decorative blue/teal chips are lilac; blue still means "activity detected" and low severity.
- The originals were never committed to Git; they were recovered verbatim from this session's own earlier file output.

### Typography
Page headings Inter 600; section headings Inter 600 (were pixel font), keeping the small pixel-square marker; body, buttons and chips Inter; tables and timestamps JetBrains Mono; pixel font only in the logo, banner label, large numbers and severity counts. No new font family.

### Files modified
`.streamlit/config.toml`, `dashboard/theme.py`, `components.py`, `labels.py`, `screens/` (alerts, analyst, answers, search: chip tones only), `CLAUDE.md`, `docs/ARCHITECTURE.md`, this file, `docs/PROJECT_NOTES.md` (local only). `.claude/launch.json` changed temporarily for the browser run and restored.

### Preserved from 11H
Navigation and wording, Overview content, zone layout, alert investigation, Activity History, structured analyst answers, responsive layout.

### Tests and Ruff
`pytest -q`: **1027 passed, 2 skipped** (opt-in live tests). `ruff check .` passed; `ruff format --check .`: 166 files already formatted. No test changed.

### Browser checks (demo mode)
- 1440x900: Overview, Zone Monitoring, Security Alerts (list), Activity History, Demo & Settings, AI Security Analyst with one Mock question. All dark. On Overview: no light backgrounds found, no horizontal overflow, fonts as above.
- 375x812: all six pages, one alert's details, analyst with evidence expanded. Measured no page-level horizontal overflow; wide tables scroll inside their box.
- Not checked: the pop-out analyst drawer, expanded filters and date pickers, hover and keyboard focus states, a measured contrast audit, 768 and 1600 wide after restoration.

### Remaining issues
As listed under 11H (except the theme). Screenshots still to be captured.

### Git status
Branch `main`; nothing staged. Earlier phases' changes remain uncommitted (modified and untracked files). Database logical hash unchanged (`699c7a686428f155`).


## PHASE 11H — Client Experience and Visual Refinement (light theme superseded by 11H.1)

### 1. What changed
Light client-facing design, client navigation and wording, a conceptual zone layout, clearer alert investigation and activity history, and structured AI Analyst answers. No change to ingestion, reasoning, association, alert rules, ground truth, scenario data or the schema. Nothing staged, committed, pushed or deployed. No live Gemini/API request. `.env` not opened or printed.

### 2. Files
Created: `dashboard/labels.py`, `dashboard/screens/zones.py`, `dashboard/screens/answers.py`, `src/aeris/app/answer_view.py`, `tests/unit/test_client_experience.py`.
Modified: `.streamlit/config.toml`, `dashboard/app.py`, `theme.py`, `components.py`, `screens/` (overview, monitoring, alerts, search, analyst, data_status), `src/aeris/app/analyst.py`, `overview.py` (`observed_types`, read-only), five dashboard/demo test files, `README.md`, `docs/ARCHITECTURE.md`, `docs/DEMO_SCRIPT.md`, `docs/SUBMISSION_CHECKLIST.md`, `CLAUDE.md`, this file, `docs/PROJECT_NOTES.md` (local only).
Deleted: none. `.claude/launch.json` was changed temporarily for the demo-mode browser run and restored.

### 3. Design decisions
Light neutral background, navy text, blue/teal accents, fixed severity colours; pixel style kept only in the logo (this replaces the earlier approved dark identity, at the brief's request). Technical terms and record IDs sit behind toggles or expanders.

### 4. Navigation
Overview, Zone Monitoring, Security Alerts, Activity History, AI Security Analyst (new full page; the floating button remains elsewhere), then Demo & Settings. "Reference time" is now "Playback time".

### 5. Zone visualization
`screens/zones.py`: four tiles, labelled "conceptual layout, not a map or floor plan". Data: `build_zone_cards` and the last 16 `build_zone_timeline` entries up to the playback time, plus open alert counts. Legend: activity, confirmed empty, uncertain, unclear, gap, unknown.

### 6. Structured AI Analyst
`aeris.app.analyst.ask_with_records` injects a `ToolRegistry` subclass that keeps successful tool outputs; `answer_view.build_records` structures them; `screens/answers.py` draws short answer, findings, evidence, recommended review, limitations and "How AERIS investigated". `ask()` keeps its signature. With Mock the short answer is composed from the records; with Gemini the model's text is shown (not tried live). Recommendations appear only when an alert record has one.

### 7. Tests
`pytest -q`: **1027 passed, 2 skipped** (opt-in live tests). Ten existing assertions failed only because wording changed and were updated to the new wording; monitoring technical details are now asserted behind their toggle. New: `test_client_experience.py` (9 tests).

### 8. Ruff
`ruff check .`: passed. `ruff format --check .`: 166 files already formatted.

### 9. Browser checks
Demo mode: 1440x900 (Overview, opening the top alert and its evidence, Analyst), 1600x900 (Zone Monitoring, Activity History top), 768x1024 (Overview), 375x812 (Overview, Analyst with a question and the evidence expanded; tables scroll internally). No page-level horizontal overflow where measured (1600, 768, 375).
Local mode, 1440x900: an alert showed Acknowledge and Resolve (**not clicked**).
Database logical hash unchanged (`699c7a686428f155`).

### 10. Known limitations
- Not checked in the browser: Demo & Settings, the drawer version of the analyst, Activity History results and evidence, Security Alerts below 1440 wide, keyboard focus order and a measured contrast audit.
- Suggested questions stay visible under the first answer until the next interaction.
- Gemini answers in the new layout are untested live.
- Screenshots are still not captured. Docker remains unbuilt and nothing is deployed.

### 11. Git status
Branch `main`; nothing staged. Changes from earlier phases are still uncommitted (modified and untracked files).

### 12. Next steps
User review (see the pages in the browser), then commit, capture screenshots, and decide on deployment.


## PHASE 11G — Final Hardening and Submission Preparation (awaiting review)

### Summary
Added a read-only public demo mode, hardened startup and error handling, rewrote the Docker setup, added a Render blueprint, fixed two UI faults found in the browser, and wrote the public documentation. No change to reasoning, alert rules, ground truth, scenario data or the storage schema. Nothing staged, committed, pushed or deployed. No live Gemini/API request. `.env` not read.

### Issues found before changes
1. No public demo mode. 2. `.dockerignore` would have copied `data/processed/aeris.db` into the image. 3. Dockerfile did not copy `.streamlit/`, ran as root, had no health check and installed the unused `anthropic`. 4. Alert recommendations were stored but never shown. 5. No catch-all for unexpected dashboard errors. 6. README badly outdated. Also: a first-visit seeding race on a fresh deployment.

### Files
Created: `src/aeris/app/prepare.py` (seed before serving), `tests/unit/test_demo_mode.py` (20 tests), `render.yaml`, `docs/ARCHITECTURE.md`, `docs/DEMO_SCRIPT.md`, `docs/SUBMISSION_CHECKLIST.md`.
Modified: `src/aeris/app/settings.py` (`demo_mode`), `session.py` (read-only sessions, `is_read_only`), `alerts.py` (refusal), `analyst.py` (Mock only in demo); `dashboard/app.py` (demo label, seeding session, catch-all), `screens/analyst.py` (demo, history capped at 20), `screens/alerts.py` (read-only notice and wording, recommended action shown), `theme.py` (slider label overlap); `Dockerfile`, `.dockerignore`, `requirements.txt` (pinned to tested versions, `anthropic` removed), `pyproject.toml` (comment), `.env.example` (comments), `README.md` (rewritten), `CLAUDE.md` (section 25, status, test count), this file, `docs/PROJECT_NOTES.md` (local only).
Deleted: none. (`.claude/launch.json` was changed temporarily for the demo-mode browser run and restored.)

### Demo mode and enforcement
`AERIS_DEMO_MODE`, read from the server environment only; unrecognised values count as on. Enforced in layers: SQLite `PRAGMA query_only` on every UI session; `change_alert_status` returns `read_only`; no action buttons; `provider_options`/`make_client` allow Mock only and read nothing; `.env` is not loaded. Startup seeding is the only writable session. Tests cover direct writes, forged session state and a forged pending action.

### Docker and deployment
Docker is **not installed** here: the image was **not built or run**. `render.yaml` was not validated by Render; nothing deployed. Partial substitute: the files the Dockerfile copies were placed in an empty directory and `aeris.app.prepare` was run there twice in demo mode (created, then unchanged, exit 0). Unverified: image build, `pip install` on Linux/Python 3.13-slim, container start, health check, `PORT` handling, Render blueprint. Hosted filesystems are to be treated as temporary; no persistent alert history is claimed.

### Tests and Ruff (Python 3.13.9, Windows)
`pytest -q`: **1018 passed, 2 skipped** (opt-in live Gemini tests, not run). `ruff check .`: all checks passed. `ruff format --check .`: 158 files already formatted. No existing test weakened.

### Browser checks
Demo mode, existing database:
- 1440x900: Overview; scenarios A/All, B, C; Monitoring cards and Parking Lot timeline; Alerts B and ALR-001 with evidence, recommended action and no action buttons; Search (frames, observations, candidates, vehicle history); Data; Analyst with Mock; reference time moved back to 00:09, chat cleared and no alerts returned; simulation banner present on the pages viewed.
- 375x812: Overview, Alerts and ALR-001, Monitoring, Search, Data, Analyst; measured no horizontal overflow.
- Not done: ALR-002 was not opened in the browser; the analyst tool-trace expander was found but not opened; the slider fix was not rechecked at 375x812.
Local mode, 1440x900: ALR-001 shows Acknowledge and Resolve (**not clicked**); analyst offers Mock and Gemini (Gemini **not selected**). Lifecycle writes are covered by automated tests only.
Database logical hash `699c7a686428f155` before and after: unchanged.

### Documentation and demo
README, architecture, a timed 7:30 demo script with backup plan and screenshot list, and a submission checklist with blank link placeholders. Metrics quoted are agreement with the three self-written scenarios only.

### Limitations and risks
Text-only simulated input; rule-based perception; Mock understands limited wording and can answer a narrower question than asked (e.g. "Is the warehouse empty?" lists past empty observations and gaps, not current state); no one-sentence video summary; no follow-up memory; no authentication or rate limiting; screenshots missing; deployment unverified.

### Next steps for the user
1. Review this section and the diff; decide whether `.claude/` is committed.
2. Commit and push.
3. On a machine with Docker: `docker build -t aeris .` then `docker run --rm -p 8501:8501 aeris`; confirm the read-only banner.
4. Deploy from `render.yaml`; check it in a private window.
5. Capture screenshots, record the video, write the report, fill in the three links.

### Git status
Branch `main`, nothing staged. All work since the last commit (Phases 9 to 11G) is uncommitted: modified `.dockerignore`, `.env.example`, `CLAUDE.md`, `Dockerfile`, `README.md`, `dashboard/app.py`, `docs/CLAUDE_HANDOFF.md`, `pyproject.toml`, `requirements.txt`, `src/aeris/agent/__init__.py`, `src/aeris/llm/__init__.py`, `src/aeris/storage/repositories.py`; untracked `.claude/`, `.streamlit/`, `render.yaml`, the new docs, `dashboard/` modules, `src/aeris/app/`, agent and LLM modules, and their tests.

## PHASE 11F.1 — Final Verification (awaiting review)

### 1. Full test suite
`.venv\Scripts\python -m pytest -q` -> **998 passed, 0 failed, 2 skipped** (43 s). Both skips are the opt-in live Gemini tests (`tests/live_gemini_test.py`, need `AERIS_RUN_LIVE_LLM=1` and a key); not run.

### 2. Ruff
`ruff check .` -> "All checks passed!". `ruff format --check .` -> "156 files already formatted".

### 3. Fixes
No code, test, style or data change; no defect found in this pass. The only edit is documentation: the 11F section said the chip-wrapping change came after the last full test run. That was wrong (the suite was run again after it), and the line is corrected. The change (`[role="dialog"] .ae-chip { white-space: normal; }` in `dashboard/theme.py`) was checked at both widths.

### 4. Browser checks (normal project command `aeris-dashboard`, existing `data/processed/aeris.db`)
Desktop 1440x900: drawer opens; Mock selected by default; Scenario B question "What alerts were raised?" answered with ALR-001 and ALR-002; limitations; 21 evidence records, all `scenario_b_security`; tool trace (`get_alerts`, ok, 2 of 2); New chat empties the conversation; switching to scenario C cleared it with the notice; Escape closes.
Mobile 375x812: drawer, provider buttons and input usable; no-result question "zebra giraffe"; limitations state no matching records; tool trace (`search_text`); no page-level horizontal overflow and no drawer control past the edge; the tool table scrolls inside its own box; context label wraps.
Database: logical content hash identical before and after the browser session.

### 5. Gemini configuration (no API request made)
- With the existing local configuration the app offers Gemini, model `gemini-3.5-flash-lite`; Mock stays the selected default. `.env` was not opened, printed or edited by the developer; the running app loads it itself.
- Gemini was selected once to read its notice, then switched back to Mock without submitting anything.
- Missing configuration: the reason is shown (tests; seen in the browser in 11F with no key).
- Errors, no silent fallback, explicit **Switch to Mock**: code review and AppTest with the fake SDK only.
- Key exposure: the options object and page hold no key; tests assert a fake key never reaches answers, page, session history or logs. The real key was not searched for.

### 6. Not verified
Any real Gemini request through the dashboard; Gemini error display and Switch to Mock in a real browser; answer wording or accuracy with a real model; moving the reference-time slider in the browser; candidate / presence / ambiguity answers in the browser; tablet width; keyboard-only use; closing the drawer during a request.

### 7. User-run Gemini smoke test (optional; uses your own configuration and quota)
Never paste a key or `.env` contents anywhere.
1. Start the dashboard, choose scenario **B**, open **AERIS Analyst**, select **Gemini**, check the shown model.
2. Ask "What alerts were raised?". Expect status Answered, a `get_alerts` tool call, evidence with ALR-001 and ALR-002 from `scenario_b_security`, and limitations. Compare the wording with the Alerts page.
3. Ask "Show the evidence for ALR-002". The answer should say a restricted-zone entry, with frame ids that also appear in the evidence list.
4. Choose scenario **A** and ask about alerts again: the old chat is cleared and no alert should be reported.
5. Back in B, move the reference time before 00:16 and ask again: ALR-002 must not appear.
6. If "Model error" appears, check that **Switch to Mock** is offered and nothing switched by itself.
Please report the status, tool calls and any wrong statement, not the configuration.

### 8. Git status
Branch `main`, nothing staged, no commit, push or branch change; `.git/info/exclude` and `.env` untouched; `.claude/launch.json` unchanged in this pass; `docs/PROJECT_NOTES.md` local-only and not updated (no new technical lesson).
Modified: `.env.example`, `CLAUDE.md`, `README.md`, `dashboard/app.py`, `docs/CLAUDE_HANDOFF.md`, `pyproject.toml`, `requirements.txt`, `src/aeris/agent/__init__.py`, `src/aeris/llm/__init__.py`, `src/aeris/storage/repositories.py`.
Untracked: `.claude/`, `.streamlit/`, `dashboard/{components.py,theme.py,screens/}`, `src/aeris/app/`, the agent and LLM modules, and the new tests. These include all work since the last commit, not only 11F.

---

## PHASE 11F - AI Security Analyst (awaiting review; older sections below unchanged)

### 1. Task completed
A floating **AERIS Analyst** button on every page opens a right-hand drawer: ask a question, see the answer, evidence, limitations and tool calls; choose Mock or Gemini; start a new chat. Phase 11G not started.

### 2. Files
| File | Change | Purpose |
| --- | --- | --- |
| `src/aeris/app/scoped_history.py` | new | the only history the analyst's tools see: scope + reference time |
| `src/aeris/app/analyst.py` | new | provider options, client creation, context, `ask` |
| `dashboard/screens/analyst.py` | new | button, drawer, conversation |
| `dashboard/app.py` | modified | launches the analyst; `AERIS_ENV_FILE` overrides the `.env` path |
| `dashboard/theme.py` | modified | message styles; wrapping chips in the drawer |
| `src/aeris/agent/agent.py` | modified | optional `context` added to the system prompt |
| `src/aeris/agent/tools.py` | modified | a gap not ended by `now` is `still_open`, end hidden |
| `tests/unit/test_app_analyst.py`, `test_dashboard_analyst.py` | new | 35 test cases |
| `README.md`, `CLAUDE.md`, this file, `docs/PROJECT_NOTES.md` | modified | documentation |

Nothing deleted. No change to reasoning, alert rules, storage schema or queries, LLM adapters, ground truth or dependencies.

### 3. Architecture
Drawer (UI) -> `aeris.app.analyst.ask` -> existing `Agent` -> existing `ToolRegistry` (10 read-only tools) -> `ScopedHistory` -> `HistoryQueries`. The model is reached through the existing `LLMClient` / factory. Side panel: Streamlit 1.68 has a native right drawer (`st.dialog(position="right")`) and a pinned bottom area (`st.bottom`), so no positioning CSS was needed.

### 4. How scope and reference time are enforced
- Tools receive `ScopedHistory`. It wraps (does not subclass) `HistoryQueries`, so a method it does not define cannot be called.
- Out-of-scope run ids behave as nonexistent. The agent clock is the reference time, so "today" means that day.
- A record is visible only when all its evidence is at or before the reference time (events, candidates, alerts, alert evidence, text hits).
- Rebuilt from visible records: entity summaries, vehicle attribute filters, alert repeat counts and endings, empty spans, "arrived out of order".
- Gaps appear once started; an unfinished one has no end and location status says monitoring gap, never empty.
- Operator notes are replaced with "(not shared)" before reaching the model. Alert status is the current one (stated in the limitations).
- Stricter than the dashboard pages: an alert whose cited event ends after the reference time is withheld from the analyst even though the Alerts page lists it.

### 5. Provider selection and errors
- Mock is always the default, whatever `AERIS_LLM_PROVIDER` says.
- Gemini is offered only if the existing factory validates the configuration and `google-genai` is installed; otherwise the reason is shown. The configured model is used.
- `.env` is read by the app only while the drawer is open. The key is passed to the client and not stored in session state or shown.
- A Gemini failure shows the adapter's fixed message and a **Switch to Mock** button. Nothing switches or resends automatically. Diagnostics are not shown.

### 6. Conversation
Each question is independent (the Agent is single-turn; the drawer says so). Past questions and answers are kept in the browser session only, not in SQLite. They are cleared when the scenario or reference time changes, or with **New chat**. Questions are limited to 500 characters.

### 7. Tests (written and run)
- `python -m pytest -q` -> **998 passed, 2 skipped** (opt-in live Gemini tests, not run). `python -m ruff check .` and `python -m ruff format .` clean.
- Includes a leak check: every tool, scopes A/B/C/All, every playback time (no out-of-scope run, no later timestamp or frame).
- Gemini is exercised only with the fake SDK. **No real API request was made.**
- (Corrected in 11F.1: the chip-wrapping style change was made before the last full test run, not after it.)

### 8. Browser checks
Server started with no `.env` and no key, so Gemini could not be called. 1440x900: button, drawer, mock question, evidence table, New chat, Escape, scenario change clearing the conversation. 375x812: button, drawer, no-result question, limitations, tool trace, New chat; no overflow after fixing the context chip.
Not checked in the browser: the Gemini-configured selector, Gemini errors and Switch to Mock (AppTest only), reference-slider change, candidate / presence / ambiguity answers, tablet width, keyboard-only use, closing the drawer while a request is running.

### 9. Known issues and unverified behaviour
- Gemini has not been tried through the dashboard. Its answers may be worded wrongly even when evidence and limitations are correct.
- The grounding check only catches record ids that no tool returned; it does not verify claims.
- The mock understands few question shapes and prints tool arguments in its answer.
- A request blocks the app session until it returns (Gemini: up to about 120 s).
- A gap is recorded only once a later frame arrives, so reporting a started gap as open carries that much hindsight (same as the dashboard pages).
- In scope All, "today" is the latest scenario's day.
- Carried over: no authentication, fonts from Google Fonts, `data-testid` styling, Dockerfile does not copy `.streamlit/`, README testing paragraph stale.

### 10. Next steps
11G hardening, only after review. A user-run Gemini check of the drawer would cover the largest gap.

### 11. Git status
Nothing staged, committed, pushed or branch-switched; `.git/info/exclude` untouched; `.env` not modified and not read during development; branch `main`. `.claude/launch.json` was changed temporarily for the browser check and restored. Phases 9 to 11F remain uncommitted. New in 11F (untracked): `src/aeris/app/{analyst,scoped_history}.py`, `dashboard/screens/analyst.py`, two test files. `docs/PROJECT_NOTES.md` stays local-only.

---

## PHASE 11E - Historical Search (reviewed; older sections below unchanged)

### 1. Task completed
New **Historical Search** page with five separate views: Frames, Observations, Confirmed events, Candidate events, Vehicle history. Read-only. Phase 11F not started.

### 2. Files
| File | Change | Purpose |
| --- | --- | --- |
| `src/aeris/app/search.py` | new | filters, local-time ranges, five views, coverage (frames, gaps), supporting evidence |
| `dashboard/screens/search.py` | new | the page |
| `dashboard/app.py` | modified | navigation entry |
| `dashboard/components.py`, `theme.py` | modified | `table(..., wide=True)` keeps long cells readable |
| `tests/unit/test_app_search.py`, `test_dashboard_search.py` | new | 66 test cases |
| `README.md`, `CLAUDE.md`, this file, `docs/PROJECT_NOTES.md` | modified | documentation |

Nothing deleted. No change to queries, repositories, schema, ingestion, perception, reasoning, alerts, LLM code, scenarios, ground truth or dependencies.

### 3. Technical decisions and assumptions
- Uses `search_frames`, `search_observations`, `get_events`, `get_candidate_events`, `get_vehicle_history`, `get_monitoring_gaps`. `search_text` is **not** used: it has no zone or time filter and also returns alerts.
- Filters per view match what the query supports: zone and time everywhere; object type on observations and vehicle history; event type on confirmed events; text everywhere except vehicle history (its query has none). Vehicle attribute filters (colour, plate) are not offered: they can match through the stored entity summary, which may rest on later frames.
- Reference time: end of range = min(chosen end, reference). Events and candidates additionally require every supporting observation to be at or before it.
- Event/candidate time ranges match by **overlap**; frames and observations by their timestamp.
- Dates are property-local (`local_day_bounds`); a date without a time covers the whole day; an end time includes its whole minute.
- Newest first; at most 50 rows with the total stated. All matches are read and then capped, so the total is exact.
- Observation text search covers type, attributes, action and zone, **not** frame descriptions (the page says so).
- Text is limited to 200 characters and tokenised/quoted by the existing `fts_match_expression`. Punctuation-only input is explained, not reported as "no results".
- A range that starts after the reference time gives a message, not an empty result.

### 4. Tests
- Written and run: `python -m pytest -q` -> **963 passed, 2 skipped** (the opt-in live Gemini tests were not run). `python -m ruff check .` and `python -m ruff format .` clean.
- Covered: five views; A/B/C/All; zone, object and event type filters; text and hostile input (database dump unchanged); local day and midnight-crossing ranges; reference-time filtering including late evidence; confirmed vs candidate; vehicle hypotheses; empty vs never-observed; truncation; escaping; read-only; AppTest view switching, filters, result selection and messages.
- Not covered by AppTest: moving between pages through the navigation (AppTest cannot switch to function pages); only that the app starts with the entry registered.
- The last change (vehicle grouping wording) was followed by tests and Ruff only.

### 5. Browser checks
Local app, existing database (read-only page). 1440x900: page, truncation notice, candidate table and evidence. Pane width (about 800 px screenshot): text search, date filter, vehicle history, confirmed events, observations (text content). 375x812: candidate view with evidence, no page overflow, no control outside the viewport (the table scrolls inside its box). Found and fixed: long cells squeezed into very tall rows; four date/time fields clipped the date. The two-row date layout was seen only partly (first row).
Not checked: tablet width, keyboard-only use, changing the reference slider on this page, monitoring-gap expander contents.

### 6. Known limitations
- Keyword search only (no stemming, synonyms or semantic search); all words must match.
- No pagination: older results beyond 50 are reachable only by narrowing filters.
- Reads all matches per run, plus all observations for events/candidates; fine for these scenarios, not for long recordings.
- Filters reset when leaving the page; the search text resets after visiting Vehicle history.
- Alerts are not searchable here (they have their own page).
- Wide tables need horizontal scrolling.
- Carried over: fonts from Google Fonts, `data-testid` styling, Dockerfile does not copy `.streamlit/`, README testing paragraph stale, no authentication.

### 7. Next steps
11F (AI Analyst), only after review.

### 8. Git status
Nothing staged, committed, pushed or branch-switched; history and `.git/info/exclude` untouched; `.env` not read or modified; no API calls; branch `main`. Phases 9 to 11E remain uncommitted. New in 11E (untracked): `src/aeris/app/search.py`, `dashboard/screens/search.py`, two test files. `docs/PROJECT_NOTES.md` stays local-only.

---

## PHASE 11D - Monitoring dashboard and zone timelines (reviewed; older sections below unchanged)

### 1. Done
New **Monitoring** page: four zone cards and a selectable per-zone timeline. Follows the sidebar scenario and reference time. Phase 11E not started.

### 2. Files
| File | Purpose |
| --- | --- |
| `src/aeris/app/monitoring.py` (new) | `build_zone_cards`, `build_zone_timeline` and view models |
| `src/aeris/app/zone_state.py` (new) | state of a zone at the reference time, shared with the Overview |
| `src/aeris/app/overview.py` | uses `zone_state` (same behaviour, one copy) |
| `src/aeris/storage/repositories.py` | one read-only method: `telemetry_links(run_id)` |
| `dashboard/screens/monitoring.py` (new) | the page |
| `dashboard/app.py` | navigation entry |
| `dashboard/components.py`, `theme.py` | `timeline_entry`; timeline styles; zone card text now wraps |
| `tests/unit/test_app_monitoring.py`, `test_dashboard_monitoring.py` (new) | 18 new test cases |
| `README.md`, `CLAUDE.md`, this file, `docs/PROJECT_NOTES.md` | documentation |

No change to reasoning, alert rules, schema, ingestion, perception, LLM code, scenarios, ground truth or dependencies.

### 3. Decisions and assumptions
- Card state reuses `ZoneTimeline.state_at`. One playback rule on top: "empty between samples" depends on a later frame, so it is shown as **unknown**. So a card says "Confirmed empty sample" only when the reference time is exactly that frame's time.
- After the last frame a timeline adds an explicit "unknown since" entry.
- Gaps show once they have started; the end is hidden until the reference time reaches it. Drone-wide gaps are shown on every zone as "zone unknown".
- Events, candidates, findings and alerts are attached to frames only once their evidence is complete by the reference time (an ongoing dwell is therefore not shown yet). Alert references sit on the trigger frame.
- "Observations" counts observation records, including explicit empty ones; "Frames" is shown beside it. "Last detected" is the latest detection, marked "(uncertain)" when low-confidence.
- In scope **All**, a card's state comes from the run with the latest frame, while counts and last detection span all runs; entries name their scenario.

### 4. Tests actually run
- `python -m pytest -q` -> **897 passed, 2 skipped** (opt-in live tests, not run). `python -m ruff check .` and `python -m ruff format .` clean.
- Covered: four zones; A/B/C/All; no future records at any playback time; empty only at an explicit empty sample; a gap is never "empty" (scenario C and synthetic); drone-wide gaps; missing telemetry reasons; uncertain / inconclusive / never observed; confirmed vs candidate; alert reference timing; AppTest rendering, zone switching, early reference time.
- **Browser** (local, existing database, page is read-only): 1440x900 cards and timelines; Warehouse gap entry at the pane's width; 375x812 timeline with no page overflow and nothing outside the viewport. Found and fixed: zone card values and chips overflowed their cards.
- Not browser-checked: uncertain / inconclusive entry styling (inconclusive does not occur in A/B/C), moving the reference slider on this page, tablet width, keyboard navigation.

### 5. Known issues and limitations
- A zone's timeline is not paginated or filtered; fine for these small scenarios, not for long recordings.
- The page reads the database once per zone per run on every rerun.
- Telemetry is the drone's position at the frame, not an object's position.
- Scenario runs are separate recordings; in scope All they are merged by time, without claiming continuity.
- Carried over: fonts from Google Fonts, `data-testid` styling, Dockerfile does not copy `.streamlit/`, README testing paragraph stale, no authentication.

### 6. Next
11E Historical Search, after review.

### 7. Git status
Nothing staged, committed, pushed or branch-switched; `.git/info/exclude` untouched; `.env` not read or modified; no live API calls; branch `main`. Phases 9 to 11D remain uncommitted in the working tree. New in 11D (untracked): `src/aeris/app/{monitoring,zone_state}.py`, `dashboard/screens/monitoring.py`, two test files. `src/aeris/storage/repositories.py` shows as modified. `docs/PROJECT_NOTES.md` stays local-only.

---

## PHASE 11C - Alert management and investigation (reviewed; older sections below unchanged)

### 1. Done
New **Alerts** page: five summary cards, filters, alert list, investigation view, and confirmed Acknowledge / Resolve. Phase 11D not started.

### 2. Files
| File | Change |
| --- | --- |
| `src/aeris/app/alerts.py` (new) | filters, list and detail views, missing-evidence check, `change_alert_status` |
| `dashboard/screens/alerts.py` (new) | the page |
| `dashboard/app.py` | Alerts navigation entry; readable error when a stored record fails validation |
| `dashboard/components.py`, `theme.py` | `facts` block; button styling |
| `dashboard/screens/overview.py` | alert list note now points to the Alerts page |
| `tests/unit/test_app_alerts.py`, `test_dashboard_alerts.py` (new) | 16 new test cases |
| `README.md`, `CLAUDE.md`, this file, `docs/PROJECT_NOTES.md` | documentation |

No change to backend, schema, rules, reasoning, lifecycle, storage, LLM code, scenarios, ground truth or dependencies.

### 3. Decisions and assumptions
- Lifecycle is only `aeris.alerts.lifecycle` + `update_alert`. Stale protection: history length seen at confirmation time, plus the store's append-only check for simultaneous writes.
- Resolve requires a note; acknowledge note is optional (lifecycle default text). Limit 500 characters.
- Cards count the scenario scope up to the reference time and ignore filters. Filters: severity, status, rule, zone, manual review, From/To in property time (To includes that minute).
- The list and detail respect the reference time; an alert's evidence is the full stored record. Status and history are current.
- "Associated with one entity hypothesis" is used rather than "confirmed identity": association is not proof. Ambiguous alerts say "NOT CONFIRMED" and list possible matches.
- Operator actions record no operator name (no authentication exists).

### 4. Tests actually run
- `python -m pytest` -> **879 passed, 2 skipped** (opt-in live tests, not run). `ruff check .` and `ruff format --check .` clean.
- Coverage: counts and filters, run-scoped ids, evidence matches references, missing finding reported, entry / presence / ambiguous labels, acknowledge and resolve, persistence after reopen and re-seed, invalid / illegal / not-found / stale / simultaneous writes, AppTest list-filter-detail-back, confirm and cancel, note required, stale confirmation, escaped note, incomplete-record error.
- **Browser** (local, **temporary database**, deleted afterwards): at 1440x900 list, filters, detail, acknowledge and resolve with typed notes, history; at 375x812 the detail view had no page overflow and nothing outside the viewport (one wide table scrolls inside its box). Found and fixed: success message was off-screen.
- After the last edit (label for empty observations) only tests and Ruff were re-run.
- Not browser-checked: presence-only and ambiguous alerts (scenarios A/B/C contain none; covered with synthetic frames in AppTest), list view on mobile, tablet width, keyboard navigation, stale warning.

### 5. Known issues and limitations
- No authentication: anyone with access can change alert status, and history has no operator identity.
- No "reopen": a mistaken resolve cannot be undone (lifecycle design).
- The data has only two alerts (both scenario B).
- An alert whose evidence rows are all missing cannot be loaded by the store; the app then shows an error and stops the page rather than listing the others.
- Returning from the detail view or switching pages keeps the browser scroll position; filters reset when switching pages.
- Carried over: fonts from Google Fonts, `data-testid` styling, Dockerfile does not copy `.streamlit/`, README testing paragraph stale.

### 6. Next
11D monitoring view, after review.

### 7. Git status
Nothing staged, committed, pushed or branch-switched; `.git/info/exclude` untouched; `.env` not read or modified; branch `main`. Uncommitted work from Phases 9 to 11C is in the working tree. New in 11C (untracked): `src/aeris/app/alerts.py`, `dashboard/screens/alerts.py`, the two new test files. `.claude/launch.json` was changed temporarily for the browser check and restored. `docs/PROJECT_NOTES.md` stays local-only.

---

## PHASE 11B.1 - Visual refinement and future UX preparation (reviewed; older sections below unchanged)

### 1. Done
Typography, background and spacing refined; layout and identity unchanged. The AI Analyst and simulated-live modes were **planned only, not implemented**. No chat button, placeholder answer, replay or streaming was added. Phase 11C not started.

### 2. Changes
| File | Change |
| --- | --- |
| `dashboard/theme.py` | Inter for page headings, zone names, KPI labels, chips, table headers, buttons, brand subtitle; pixel font only for logo, banner title, section labels, large numbers. Smaller, fainter dots (12px grid). Heading shadow removed. Lighter muted text, more spacing, larger small text. No-wrap for short values |
| `dashboard/components.py` | short table cells do not wrap |
| `dashboard/screens/overview.py` | zone row "Last sample" -> "Latest"; gap table now Zone / No data between / Run, with a note explaining drone-wide gaps |
| `dashboard/screens/data_status.py` | "Already stored, left as is" -> "Stored, unchanged" |
| `CLAUDE.md`, this file, `docs/PROJECT_NOTES.md` | documentation |

No change to backend, schema, rules, reasoning, LLM code, scenarios, ground truth, tests or dependencies.

### 3. Tests actually run (after the final edit)
- `python -m pytest` -> **863 passed, 2 skipped** (opt-in live Gemini tests, not run). `ruff check .` passed; `ruff format --check .` all formatted.
- Browser (local): Overview at 1440x900 and 375x812, Data & Scenarios at both.
- **Overflow rechecked after the final changes:** no page overflow at 375 px (Overview and Data) or 1440 px (Overview); on the Overview at 375 and 1440 px no clipped zone rows and no table scrolling inside its box, at 375 px no card outside the viewport. Visual screenshots were taken just before the last edit (table header "SCENARIO" -> "RUN" and cell padding); after it only the measurements were made.
- At 375 px the wide Data & Scenarios table scrolls inside its own box (measured before the last padding edit), by design.
- Not checked: tablet width, keyboard focus, sidebar opened on mobile, other browsers. No live API calls.

### 4. Future design (planned, unverified)
**AI Analyst (11F).** Floating button plus right-hand panel, shared by all pages (rendered from `app.py`); call path: panel -> `aeris.app` analyst module -> existing `Agent` -> read-only tools. Show evidence and limitations from `AgentAnswer`. Open points:
- A fixed side panel is not a built-in Streamlit widget; likely a keyed container positioned with CSS, or `st.dialog`/`st.popover` as simpler fallbacks. Needs a spike.
- The agent answers one question at a time (no chat memory) and searches all stored runs: it does not know the sidebar scope or reference time. "Explain this number" needs the page's scope passed in (agent/tool change) or a tool that returns the overview view model; decide at 11F.
- Mock stays default; Gemini optional; no silent fallback.

**Modes.** Historical Analysis = today's dashboard. Live Simulation = a replayer releasing scenario frames and telemetry in timestamp order into the real pipeline, label "SIMULATED LIVE". Live Monitoring = a real source adapter; "LIVE" only while connected. Constraints to solve before building replay:
- The pipeline is batch. Re-running it on a growing prefix changes the content of a run, so `save_run` raises `RunConflictError`; `replace=True` would delete alert history. Needs a designed incremental write (or a separate disposable replay database) that keeps acknowledgements. **Not to be solved with `replace=True` on stored runs.**
- Record ids and gap detection across prefixes must be checked: a gap is only known when the next frame arrives, and late or duplicate frames may change earlier conclusions.
- A replay must use its own run ids so historical records are untouched.
- `st.fragment(run_every=...)` is a candidate for refresh; unverified.

### 5. Limitations
As in 11B (no alert actions, timelines, search, analyst, authentication; fonts from Google Fonts; `data-testid` styling; Dockerfile does not copy `.streamlit/`; README testing paragraph stale).

### 6. Next
11C alert management, after review.

### 7. Git status
Nothing staged, committed, pushed or branch-switched; `.git/info/exclude` untouched; branch `main`. Uncommitted work from Phases 9 to 11B.1 is in the working tree (modified: `.env.example`, `CLAUDE.md`, `README.md`, `dashboard/app.py`, this file, `pyproject.toml`, `requirements.txt`, the two `__init__.py` under `agent/` and `llm/`; untracked: `.claude/`, `.streamlit/`, `dashboard/` additions, `src/aeris/app/`, agent and llm modules, their tests). `docs/PROJECT_NOTES.md` stays local-only.

---

## PHASE 11B - Dashboard foundation and visual identity (accepted; older sections below unchanged)

### 1. Task completed
`aeris.app` composition layer, dashboard shell with custom visual identity, **Security Overview** page and a small **Data & Scenarios** page. Phase 11C not started. The Phase 11A design was followed; the request to build 11B is taken as approval of it.

### 2. Files
| File | Purpose |
| --- | --- |
| `src/aeris/app/settings.py` | DB/data/config paths (`AERIS_DB_PATH`, `AERIS_DATA_DIR`, `AERIS_CONFIG`); never reads `.env` |
| `src/aeris/app/pipeline.py` | production composition: ingest -> mock perceive -> reason -> alerts |
| `src/aeris/app/scenarios.py`, `seeding.py` | scenarios A/B/C; idempotent seeding, conflicts reported, never replaced |
| `src/aeris/app/session.py` | one database connection per unit of work |
| `src/aeris/app/overview.py` | read-only overview view model and playback times |
| `dashboard/app.py` | entry point: config, seeding, sidebar, navigation, banner, error states |
| `dashboard/theme.py`, `components.py` | stylesheet; escaped HTML components and pixel logo |
| `dashboard/screens/overview.py`, `data_status.py`, `__init__.py` | the two pages |
| `.streamlit/config.toml` | dark theme, minimal toolbar, no usage stats, error type only |
| `.claude/launch.json` | local preview launcher (dev convenience; delete or keep out of commits if unwanted) |
| `tests/unit/test_app_layer.py`, `test_dashboard_app.py` | new tests |
| `pyproject.toml`, `requirements.txt` | Streamlit floor raised to `>=1.68` |
| `README.md`, `CLAUDE.md`, this file, `docs/PROJECT_NOTES.md` | documentation |

No existing source module or test was changed. No telemetry access method was added (the overview does not need one; `db.ingestion.telemetry` already exists).

### 3. Decisions and assumptions
- Streamlit **1.68.0** installed into `.venv` (with pandas, altair, pyarrow). Uses `st.navigation`, `st.logo`, `st.html`, `segmented_control`, `select_slider`. No React, no new framework.
- Run ids = scenario file names. "All" means exactly those three runs.
- Playback: records whose evidence is complete by the reference time T (gaps: started by T). It is a retrospective view of stored analysis, not a pipeline re-run at T. Alert status is the current status.
- "Active" = new + acknowledged. Severity bars are shares of the scoped alerts.
- Zone cards: state at T comes from the stored zone timeline (run holding the latest sample <= T). Past a zone's last sample it is **Unknown**, so at the default "end" time under All, three zones read Unknown while still showing their last sample.
- Seeding runs once per browser session, and again if a scenario run is missing. So a conflict is detected at session start.
- Fonts: Silkscreen (headings, numbers, labels), Inter (text), JetBrains Mono (data), from Google Fonts with local fallbacks. Pixelify Sans was tried and dropped: its "2" read as "8".
- The logo and pixel mark are original; the reference screenshots were used for style only.

### 4. Tests actually run
- `.venv/Scripts/python -m pytest` -> **863 passed, 2 skipped, 0 failed** (842 earlier + 21 new cases; the 2 skips are the opt-in live Gemini tests, not run). Re-run after the last style edit.
- `python -m ruff check .` -> all passed. `python -m ruff format --check .` -> all formatted.
- New coverage: settings, scenario selection, pipeline equals the tested composition, session closing and per-thread sessions, idempotent seeding with acknowledged/resolved history kept, run conflict, unreadable scenario, overview counts and filtering, reference time, no "empty" without evidence, gap state, AppTest (render, selector, slider, conflict message, corrupt DB, key not in output), HTML escaping.
- **Browser check (local, built-in browser):** Security Overview at 1440x900, 1600x900 and 375x812, and Data & Scenarios at 1440x900. Found and fixed: unclear digits, logo mark stripped by `st.html`, misaligned zone rows, logo overlapping the banner on mobile, cramped gap table. No horizontal page overflow at 375 px (measured before the final mobile padding edit). Selector, slider and keyboard focus were NOT clicked through by hand (selector and slider are covered by AppTest).
- No deployment or Docker testing. No live API calls. `.env` not read by me.

### 5. Known issues and limitations
- No alert actions, timelines, search or analyst pages yet. No authentication.
- Styling relies partly on Streamlit `data-testid` attributes, which a Streamlit upgrade could change.
- Streamlit hot-reloads only `app.py`; restart after editing other dashboard modules.
- The Dockerfile does not copy `.streamlit/`, so a container would lose the config theme (the custom CSS still applies). Docker left untouched, as asked.
- Fonts need internet access; offline the fallbacks apply. Loading them sends the viewer's IP to Google.
- AppTest does not exercise the Data & Scenarios page; it was checked in the browser only.
- README testing paragraph still calls storage and agent "unbuilt" (pre-existing, not changed).

### 6. Recommended next phase
11C: alert management (list, evidence, acknowledge/resolve with confirmation and history), after review.

### 7. Git status
Nothing staged, committed, pushed or branch-switched; `.git/info/exclude` untouched; branch `main`. New untracked: `src/aeris/app/`, `dashboard/components.py`, `dashboard/theme.py`, `dashboard/screens/`, `.streamlit/`, `.claude/`, the two new test files. Newly modified: `dashboard/app.py` (plus the already modified docs, `pyproject.toml`, `requirements.txt`). Earlier uncommitted Phase 9/10 work is unchanged. `data/processed/aeris.db` and `docs/PROJECT_NOTES.md` are not tracked.

---

## PHASE 11A - Dashboard architecture (design record, written before 11B; older sections below unchanged)
Status: documentation fix done and dashboard design written for review. **No dashboard code, no dependency installed.** `dashboard/app.py` is still the empty placeholder.

### A. Task completed
1. README.md and CLAUDE.md now state that the two user-run live Gemini tests passed with `gemini-3.5-flash-lite`, and that this is not application verification.
2. Inspected pipeline, storage, HistoryQueries, agent, config, scenario loading; checked key assumptions with a scratch probe; wrote the design below.

### B. What the inspection established (facts the design rests on)
- There is **no pipeline runner in `src/`**; the only composition (load -> ingest -> perceive -> reason -> alerts) lives in the test helper `tests/unit/storage_builders.py`. The dashboard needs a small `src` module for it.
- Probe (temporary file DB, three scenarios): seeding works (A 20 frames/0 alerts, B 23/2, C 12 frames, 9 telemetry, 2 gaps, 0 alerts); re-saving identical output returns `unchanged` and **keeps acknowledged status and history**; a lifecycle write based on a stale record is refused (`IntegrityViolation`); a SQLite connection **cannot be used from another thread** (Streamlit reruns use different threads, so open one per rerun, never cache it).
- `HistoryQueries` covers frames, observations, events, candidates, alerts + evidence, gaps, location status, vehicle history, text search. Telemetry, zone timelines and alert counts are not there: use `db.ingestion.telemetry`, `db.reasoning.timelines`, count in the view model. Frame-to-telemetry links have a reader (`select_telemetry_links`) but no repository method (one small read-only addition).
- Alert lifecycle already exists (`aeris.alerts.lifecycle.acknowledge/resolve` + `AerisDatabase.update_alert`); the dashboard must use exactly that.
- The agent takes an injected clock. The data is from January 2025, so wall-clock "today" would find nothing.

### C. Architecture
```
dashboard/ (Streamlit UI only: widgets, layout; no rules, no SQL)
     |  calls
src/aeris/app/ (NEW, no streamlit import, unit-testable)
     settings   DB path, data/config paths, scenario ids
     seeding    scenario -> existing pipeline -> AerisDatabase.save_run
     session    open DB per rerun (context manager)
     views      read-only view models (overview, zones, alerts, search rows)
     actions    acknowledge / resolve (lifecycle + update_alert)
     analyst    build LLMClient + Agent, return AgentAnswer
     |  uses (unchanged)
HistoryQueries / repositories / AerisDatabase / alerts.lifecycle / Agent / llm.factory
     |
SQLite (data/processed/aeris.db, git-ignored)
```
Rules: dependencies point downward only; `aeris.app` composes and formats, never decides (no thresholds, no alert logic); reasoning/alerts never import it.

### D. Pages and components
`dashboard/app.py` (entry, `st.navigation`), `dashboard/components/` (banner, sidebar, badges, evidence panel, record tables), `dashboard/pages/`:

| Page | Content | Source |
| --- | --- | --- |
| Security Overview | total; new / acknowledged / resolved (Active = new + acknowledged); severity distribution; monitoring gaps; recent alerts and confirmed events; candidates separate and labelled "not confirmed" | `get_alerts`, `get_events`, `get_candidate_events`, `get_monitoring_gaps` |
| Monitoring | four zone cards and a per-zone timeline with distinct states: objects observed, **confirmed empty sample**, uncertain, inconclusive, **monitoring gap**, unknown; drone-wide gaps shown as "zone unknown"; frame text and linked telemetry (or why none) | timelines, `search_frames`, `search_observations`, telemetry |
| Alerts | filters; severity, status, rule, time, zone; identity/manual-review flags; "entry" vs "presence only"; evidence drill-down; history; acknowledge/resolve with note and confirm step | `get_alerts`, `get_alert_evidence`, lifecycle |
| Historical Search | tabs: frames, observations, events, candidates, vehicles; zone/type/time/text filters; property time shown | the matching `HistoryQueries` methods |
| AI Security Analyst | question box; Mock/Gemini selector; answer, evidence, limitations, tool trace, time interpretation | `Agent`, `create_llm_client` |

Sidebar (all pages): scenario (one or all), reference time, timezone. Every page carries a fixed banner: **"Simulated data - historical scenario playback. Not a live drone feed."** No "LIVE" indicator, no auto-refresh.

### E. Data flow
1. **Seed:** on first use `seeding` runs each scenario and calls `save_run(scenario_id, ...)`. Idempotent. On `RunConflictError` (code/config changed since the DB was written) show the error and let the operator pick a new DB file; never `replace=True` automatically, because that deletes alert history.
2. **Read:** page -> open DB -> `views` -> `HistoryQueries`/repositories -> plain view models -> render -> close. Records are always keyed by `(run_id, id)` since ids repeat across runs. No caching of connections; data caching only if measured slow, and cleared after writes.
3. **Write (alerts only):** re-read record -> `acknowledge`/`resolve(record, now, note)` -> `update_alert` -> rerun. A stale or illegal transition shows "already changed, reloaded". Lifecycle time is the real wall clock (an operator action), shown apart from the simulated event time.
4. **Playback:** the reference time filters records to "up to T". Alert status shown is the current one, not the status as of T (labelled so).
5. **Agent:** `analyst` builds `Agent(llm, HistoryQueries(conn), timezone, clock=lambda: reference_time)`; default reference = latest frame time of the selection. The agent stays read-only and single-question (no memory). It searches all stored runs, not just the sidebar one (stated in the UI; scoping would need an agent change, not proposed).

### F. Providers, secrets, safety
- Mock is the default and needs nothing. Gemini is selectable only if `GEMINI_API_KEY` is configured (environment or `.env`); otherwise the option explains how to set it. The key is never read into a widget, shown, logged or stored in session state.
- A Gemini failure shows the safe message (plus error kind and HTTP status) and offers an explicit "Ask the mock instead" button, labelled as such. No silent fallback.
- Frame text and model output are untrusted: render as plain text/dataframes, never `unsafe_allow_html` with data.
- Note in the UI for Gemini: free-tier content may be used by Google to improve products; simulated data only.
- No authentication exists. Locally fine; a public deployment would let anyone change alert status and spend the Gemini quota (decide before deploying: read-only demo mode, mock only, or add access control).

### G. Dependencies and configuration
- Install `streamlit` in 11B via the existing extra, raising the floor to `>=1.36` (for `st.navigation`). Charts use what Streamlit ships. No other new dependency. Gemini stays the optional `gemini` extra.
- New optional settings: `AERIS_DB_PATH` (default `data/processed/aeris.db`), `AERIS_DATA_DIR` (default `data/raw`), `AERIS_CONFIG` (default `config/property.json`), resolved from the working directory (works with the Dockerfile's `/app`). Existing LLM variables unchanged.
- Run command (after 11B): `streamlit run dashboard/app.py`.
- Render: filesystem is ephemeral, so alert status is lost on redeploy and the DB re-seeds. Docker image still never built.

### H. Phased plan and tests (each phase: stop for review)
| Phase | Deliverable | Tests |
| --- | --- | --- |
| 11B Foundation | `aeris.app` settings/seeding/session, app shell, banner, sidebar, Overview | seeding counts per scenario, idempotence keeps alert status, conflict surfaced, overview numbers equal direct queries, app starts headless (`streamlit.testing.v1.AppTest`) |
| 11C Alerts | list, evidence, acknowledge/resolve | legal/illegal/stale transitions, history preserved across reopen and re-seed, entry vs presence and ambiguous-identity labels, AppTest button flow |
| 11D Monitoring | zone cards, timeline, telemetry | gap never shown as empty, confirmed-empty only from explicit evidence, scenario C gaps and missing telemetry, drone-wide gaps |
| 11E Search | five tabs | results equal HistoryQueries, filters, IST day boundaries, hostile text inert, candidates never in events |
| 11F Analyst | provider selector, answer/evidence | mock end to end, no key -> usable and clear message, Gemini via fake SDK, key absent from rendered output, explicit fallback |
| 11G Hardening | polish, README, manual checklist; Docker/Render only if approved | manual walkthrough; full suite |

Existing tests must stay green at every phase. UI tests cannot judge visual quality: that is a manual check in the browser.

### I. Decisions proposed (please confirm or change)
1. New `aeris.app` layer between UI and storage (recommended, keeps logic testable).
2. "Active" = new + acknowledged.
3. Persisted local DB seeded from scenarios (not in-memory), so alert actions survive restarts.
4. Public-deployment policy (section F) can wait until 11G.

### J. Files changed
`README.md` (two Gemini status statements), `CLAUDE.md` (live-status statements, Phase 11A marked proposed), this file, `docs/PROJECT_NOTES.md` (section 33, local only). No source, test, config or dependency change.

### K. Tests run
`python -m pytest` -> **842 passed, 2 skipped, 0 failed** (after the documentation edits). `ruff check .` -> All checks passed. `ruff format --check .` -> 124 files already formatted. The live Gemini tests were not run by me (the 2 skips). The probe was a scratch script outside the repository, using a temporary database.

### L. Limitations / unverified
- Design only. `AppTest` behaviour with `st.navigation` and the chosen Streamlit version will be verified when installed in 11B.
- README's testing paragraph still says storage, agent and dashboard are "unbuilt and untested", which is stale for storage and agent; left alone (outside this request).

### M. Next step
Review this design; then Phase 11B.

### N. Git status
Nothing staged, committed or pushed by me; branch `main` (last commit `69f0474 Phase 4-8 changes`); `.git/info/exclude` untouched; `.env` not read or modified; `docs/PROJECT_NOTES.md` stays local-only. Uncommitted: modified `.env.example`, `CLAUDE.md`, `README.md`, `docs/CLAUDE_HANDOFF.md`, `pyproject.toml`, `requirements.txt`, `src/aeris/agent/__init__.py`, `src/aeris/llm/__init__.py`; untracked: the Phase 9/10 modules in `src/aeris/agent/` and `src/aeris/llm/` and their tests.

---

## PHASE 10A.3 - Live Gemini verification (latest; older sections below are unchanged history and predate it)
Status: **two opt-in live tests PASSED, executed by the user** in their own PowerShell terminal with their own key. I did not run them, see their output, or access the key; this section records the results as reported.

### 1. User-executed live API verification (real requests to Google), model `gemini-3.5-flash-lite`
| Test (`tests/live_gemini_test.py`) | Result | Time |
| --- | --- | --- |
| `test_gemini_answers_a_basic_question` | PASSED | 11.47 s |
| `test_gemini_calls_a_read_only_tool_through_the_agent_and_answers_with_evidence` | PASSED | 12.30 s |

What the assertions establish (from the test code):
- Test 1: the question ended with status `answered` and non-empty text. It does not check that a tool was used or that the text is correct.
- Test 2: status `answered`; at least one tool call succeeded; every requested tool name is in the registry; the AERIS evidence and limitations blocks are non-empty; the grounding check raised no issue (no unretrieved record ids cited).
- Because test 2 finished with a final answer after a successful tool call, the real API accepted the request with AERIS's reduced tool declarations and the follow-up request carrying the model's steps and the `function_result`.

Data: the test loads the three simulated scenarios into a test database with a fixed clock. No real surveillance data.

### 2. Automated tests (separate; no real API, no key)
Last run by me (Phase 10A.2, no code changed since): `python -m pytest` -> 842 passed, 2 skipped (the skipped two are these live tests, skipped by default). The Gemini tests in that run use a fake SDK, or the real SDK against a loopback server with a fake key. Ruff check and format check were clean. Not re-run for this documentation-only change.

### 3. NOT verified
- `gemini-3.8-flash` (the default model): last live result was HTTP 503 (high demand); it has not passed live.
- Any other model, question, tool or multi-round sequence; which tool(s) Gemini chose is not recorded here.
- Factual correctness or completeness of Gemini's prose (the grounding check is id-based only).
- Live behaviour of error handling, retries and timeouts; rate limits; repeatability (one reported pass each).
- The application as a whole, the dashboard (not built), Docker, deployment.
- Which thinking level was in effect (the `.env` was not read; 10A.2 suggested `medium`).

### 4. Outstanding
- The default model is still `gemini-3.8-flash`; changing it is your decision.
- `README.md` and `CLAUDE.md` still say live Gemini is untested; they were outside this request and need a matching one-line update.

### 5. Git status
Documentation-only change (`docs/CLAUDE_HANDOFF.md`, `docs/PROJECT_NOTES.md`). Nothing staged, committed or pushed; branch `main`; `.env` not modified or read.

---

## PHASE 10A.2 - Trying `gemini-3.5-flash-lite` (latest; older sections below unchanged)
Status: documentation-verified and tested offline; **no live request made by me, no key read**. You will run the live tests.

### 1. Live result reported by you
`gemini-3.8-flash` fails with HTTP 503, Google reporting high demand. The diagnostics now surface this. A 503 shows the request reached the service; it does NOT show that our tool schemas, step format or model access are accepted.

### 2. Verification of `gemini-3.5-flash-lite` (Google's docs, read today)
- Model page: stable id `gemini-3.5-flash-lite` (latest update July 2026); function calling, thinking and structured outputs supported; text input/output; listed in the Interactions API supported-models table. Free tier is listed, and the page says free-tier content is used to improve Google's products (AERIS scenarios are simulated; do not send real surveillance data on the free tier).
- Sources: ai.google.dev/gemini-api/docs/models/gemini-3.5-flash-lite, .../whats-new-gemini-3.6 (covers 3.5 Flash-Lite), .../thinking, .../interactions.
- Contract fit: documented changes for this model are (a) `temperature`/`top_p`/`top_k` deprecated - we send none; (b) a request must not end with a model turn - our history validation already requires a user input or function result last; (c) thought signatures must be preserved in stateless use - the adapter echoes the model's steps; (d) thinking level: **default is `minimal`; Google recommends `medium` or `high` for tool-calling/multi-step use to avoid premature tool termination.**

### 3. Code change (small, off by default)
Added optional `AERIS_GEMINI_THINKING_LEVEL` (`minimal|low|medium|high`), sent as `generation_config.thinking_level` only when set (`gemini.py`, `factory.py`, `.env.example`, live test, README, CLAUDE.md). Unset = request identical to before. An unknown value is a configuration error; a level a model does not support is rejected by Google (e.g. `gemini-3.8-flash` lists only low/medium/high, so do not leave `minimal` set when switching back). Default model unchanged (`gemini-3.8-flash`); mock provider, retry limits (max 2 retries, 60 s per request, 120 s total), registry and evidence handling untouched.

### 4. `.env` change to test (edit yourself)
```
AERIS_GEMINI_MODEL=gemini-3.5-flash-lite
AERIS_GEMINI_THINKING_LEVEL=medium
```
The live test reads `.env`, but real environment variables override it (none were set in the shell I used). Run:
```powershell
$env:AERIS_RUN_LIVE_LLM = "1"
.venv\Scripts\python -m pytest tests/live_gemini_test.py -m live_llm -v
```
To revert, empty both values.

### 5. Tests actually run
- Gemini/agent/mock unit files: 230 passed. Full `python -m pytest`: **842 passed, 2 skipped** (live, opt-in). `ruff check .` clean; `ruff format --check .` 124 files formatted.
- 3 new tests: nothing sent when unset; configured model + level reach the request; invalid level rejected; the real SDK (loopback, fake key) puts `model` and `generation_config.thinking_level` on the wire.

### 6. Limitations
Not verified live: availability of this model for your key/quota, that Google accepts our reduced tool schemas and echoed thought steps, answer quality of a Flash-Lite model (it may answer with fewer tool calls; the live test would then fail on "never used a tool"), and whether it is also overloaded. Free-tier limits may apply.

### 7. Git status
Nothing staged, committed or pushed; branch `main`; `.git/info/exclude` untouched; `.env` not read or modified; Phase 9/10A work still uncommitted.

---

## PHASE 10A.1 - Live Gemini failure: diagnosis and fix (latest; older sections below unchanged)
Status: root causes of the generic error and the 425 s runtime identified and fixed and covered by tests; **the real Gemini request has NOT been re-run, so live Gemini is still unverified.** I did not call the API (no approval given to use your key).

### 1. What the live run showed
Both opt-in tests failed after 425.76 s with "The language model service reported an error" (error kind `provider`).

### 2. Root causes (found by reading the code and exercising the REAL installed SDK, google-genai 3.9.0, against a local loopback server with a fake key)
1. **Error mapping bug (why the cause was hidden).** `client.interactions.create()` raises `google.genai._interactions_errors.APIStatusError` subclasses (`AuthenticationError`, `NotFoundError`, `RateLimitError`, `BadRequestError`, `InternalServerError`, plus `APITimeoutError`/`APIConnectionError`). They expose `status_code`, `body`, `message` - not the `code` attribute of `google.genai.errors.APIError` that `_classify` read. So every HTTP error fell through to the default kind `provider`, and the generic sentence hid whether it was a bad key, wrong model, bad schema or quota. My Phase 10A fake errors used `code`, so the unit tests could not catch it.
2. **Stacked retries (why 425 s).** `provider` is retryable, so permanent errors were retried; and the SDK retries by itself (a 500 produced 5 HTTP requests over ~7 s in my loopback test). AERIS's retries multiplied the SDK's, each attempt allowed a 60 s timeout, and there was no overall deadline. I cannot reproduce your exact 425 s (it depends on the real error), but the multiplication (and the `max_retries=1` live fixture: 2 AERIS attempts x up to 5 SDK requests x timeouts, for 2 tests) accounts for minutes.
3. **API version mismatch (probable cause of the real failure, unconfirmed).** Google documents the Interactions endpoint as `/v1beta/interactions`; the installed SDK's default API version is `v1` and sent `POST /v1/interactions` in my loopback capture. Requests now pass `api_version="v1beta"` explicitly (configurable). Whether `/v1` also works is unknown to me; the live result will say.
Request format otherwise matched the docs in the loopback capture (body keys `model, input, store, system_instruction, tools`; `user_input` step with text content; `x-goog-api-key` header). Model id `gemini-3.8-flash` is in Google's Interactions model table; whether your key can use it is unverified. Tool schemas (reduced subset) are accepted by the SDK client side; whether Gemini's server accepts them is unverified (a 400 `INVALID_ARGUMENT` would now show its message).

### 3. Changes
- `src/aeris/llm/gemini.py`: `_classify` reads `status_code` and `code`, understands the Interactions exception family by class name (no SDK import); SDK built with `HttpRetryOptions(attempts=1)` (its internal retries off); one retry policy in `_send`: max 2 retries (only rate_limit/timeout/network/provider), backoff 1/2/4/8 s cap, per-request timeout 60 s, **total deadline 120 s** (each attempt's timeout = min(60 s, time left); no retry that cannot fit); explicit `api_version` (`v1beta`); sanitized diagnostics built from the exception before it is dropped; WARNING log per failed attempt; unusable replies report only their shape (status, step types).
- `src/aeris/llm/errors.py`: `LLMError.diagnostics` (values redacted, capped at 300 chars), `format_diagnostics`.
- `src/aeris/llm/factory.py`: `AERIS_GEMINI_API_VERSION` (optional) in `LLMSettings`.
- `src/aeris/agent/models.py`, `agent.py`: `AgentAnswer.llm_diagnostics` (operator-only; not in `full_text()`; user text unchanged and safe).
- `tests/unit/test_gemini_diagnostics.py` (29 new), `tests/live_gemini_test.py` (failure messages include diagnostics; passes the API version), `.env.example`, `README.md`, `CLAUDE.md`, this file, `docs/PROJECT_NOTES.md` (section 30, local only).
- Diagnostic fields: kind, exception class, http_status, provider_status (e.g. NOT_FOUND), provider_message (whitespace-collapsed, <=300 chars, key-shaped strings redacted), model, api, api_version, attempts, elapsed_s, timeout_s. Never the key, headers, or request contents. The provider message is Google's own text; it could in principle quote a field from our request, so treat diagnostics as operator-only.

### 4. Tests actually run
- `python -m pytest` -> **839 passed, 2 skipped, 0 failed** (810 + 2 skipped before). The 2 skipped are the opt-in live tests. The suite is slower (~9 s) because 7 new tests use the real SDK against a loopback HTTP server on 127.0.0.1 (fake key, no internet).
- `python -m ruff check .` -> All checks passed; `python -m ruff format --check .` -> 124 files already formatted.
- New tests cover: classification of the Interactions error family (13 cases); permanent errors not retried and keeping their category; `v1beta` and configurability; sanitized diagnostics (no key, no prompt text, length cap, safe user message, no chained cause); response-shape diagnostics; redacted logging; `AgentAnswer.llm_diagnostics`; total deadline and bounded worst case; backoff cap; failed request leaves history/cache untouched; the REAL SDK: request path `/v1beta/interactions`, body shape, 401/404/400 = 1 request, 429/500 = 3 requests (AERIS policy only), diagnostics.
- Mutation checks (temporary, reverted): classification reading only `code`, SDK retries re-enabled, per-request timeout ignoring the deadline, API version `v1`: each failed at least one test.

### 5. Runtime
Before: 425.76 s for the 2 live tests (measured by you). After: not re-measured live. Bound by construction: one `complete()` call now takes at most ~120 s plus a few seconds of backoff, permanent errors fail on the first request (seconds), and a question can take at most `max_rounds` calls; a question that fails fails in one call. Verified with a fake clock (worst case <= 125 s) and with the real SDK against loopback (no hidden SDK retries).

### 6. Remaining limitations / pending
- **Live verification pending.** Next step is to run the opt-in test again; a failure now prints the HTTP status and Google's error status/message in the assertion. If `v1beta` is the wrong path or the schemas are rejected, that will show immediately.
- Interactions API is Beta; generateContent is the stable fallback if live results disagree with the docs.
- Provider messages could echo parts of the request; kept operator-only and capped.

### 7. Git status
Nothing staged, committed or pushed by me; branch `main`; `.git/info/exclude` untouched; `docs/PROJECT_NOTES.md` still local-only; `.env` is ignored. Phase 9/10A files remain uncommitted/untracked.

---

## PHASE 10A - Gemini LLM provider (latest task; older sections below are unchanged history)
Date: 2026-12-16. Status: adapter implemented and unit-tested against a FAKE Gemini SDK. **No real Gemini request was made; live behaviour is untested.** Design choices PROPOSED pending review. Phase 10B not started.

### 1. Task completed
`GeminiLLMClient` behind the existing `LLMClient` interface, a provider factory/config layer, error mapping with bounded retries, secret redaction, tests, an opt-in live test, and docs. Mock remains the default and unchanged. No change to reasoning, alerts, storage/schema, tools, or the mock; the agent got one 3-line change (an `llm_error` answer now shows the error's fixed `user_message` when present, else the exception type as before).

### 2. Files
Created: `src/aeris/llm/gemini.py` (adapter), `src/aeris/llm/factory.py` (settings, `.env` reader, `create_llm_client`), `src/aeris/llm/errors.py` (`LLMError`, `LLMConfigurationError`, `LLMProviderError`, `redact`), `tests/unit/gemini_fakes.py` (fake SDK), `tests/unit/test_gemini_client.py` (63), `tests/unit/test_llm_factory.py` (14), `tests/unit/test_gemini_agent.py` (18), `tests/live_gemini_test.py` (2, opt-in, skipped by default).
Modified: `src/aeris/llm/__init__.py` (exports), `src/aeris/agent/agent.py` (error text), `pyproject.toml` (extra `gemini = google-genai>=2.3.0`), `requirements.txt`, `.env.example` (empty placeholders), `README.md`, `CLAUDE.md` (section 18), `docs/PROJECT_NOTES.md` (section 29, local only), this file. Deleted: none. `.gitignore` already ignores `.env`; `.git/info/exclude` untouched.

### 3. Architecture and API decisions (verified against Google's docs this session)
- SDK: `google-genai` (`google.genai`), installed in the venv as 3.9.0; docs require >= 2.3.0 for the Interactions API. The deprecated `google-generativeai` is not used.
- API: **Interactions API, stateless** (`client.interactions.create(model, input=[steps], tools, system_instruction, store=False, timeout)`), the pattern in Google's "Stateless function calling" docs. The docs mark it Beta and say generateContent is the stable choice for production; I chose Interactions because it is the recommended API for new work and its step types (`user_input`, `model_output`, `function_call`, `function_result`) map one-to-one to AERIS messages. If it proves unsuitable, only `gemini.py` changes.
- Translation: system messages -> `system_instruction`; user -> `user_input`; assistant text -> `model_output`; assistant tool requests -> the model's own cached steps (thoughts/signatures echoed verbatim, as the docs require) or, on cache miss/edited history, rebuilt `function_call` steps; tool message -> `function_result` (`call_id` = call id); `ToolDefinition` -> `{"type":"function",name,description,parameters}`; `function_call` step -> `ToolCall` (id preserved; several per response supported); text -> final answer. History is validated before sending (every call answered, ends with user input/result).
- The adapter never executes tools and the SDK is given no callables; the agent + `ToolRegistry` validate and run everything (tested, incl. Gemini asking for `run_shell`/`delete_run` and invalid arguments).
- Default model `gemini-3.8-flash`: listed (non-preview) in Google's Interactions "Supported models" table. Not live-verified for my account/key; configurable via `AERIS_GEMINI_MODEL`.
- Errors -> `LLMProviderError.kind`: authentication (401/403 or "API key not valid"), invalid_model (404), rate_limit (429), timeout (408/504/timeouts), network, provider (5xx/other), invalid_request (other 4xx / bad history), empty_response, malformed_response. Messages are fixed sentences; original exceptions not chained; key redacted. Retries: at most `max_retries`=2 (3 attempts) with 1 s/2 s backoff, only for rate_limit, timeout, network, provider. A failed call stores nothing and mutates no messages or database (tested).
- Explicit provider limits: (1) AERIS `Message` cannot hold thought steps, so the adapter caches raw steps by call ids (64 entries) - a miss rebuilds `function_call` steps without thoughts, which a thinking model might reject (unverified); (2) narration text arriving with tool calls is not forwarded (LLMResponse is text XOR calls) but is kept in the echoed raw steps; (3) JSON-Schema reduced to Gemini's subset (`$ref` inlined; `additionalProperties`, `title`, `default`, min/max, `anyOf[X,null]` simplified) - the registry still enforces the full constraints; (4) multiple system messages are joined.

### 4. Configuration and installation (PowerShell)
```powershell
.venv\Scripts\python -m pip install -e ".[gemini]"
Copy-Item .env.example .env      # edit yourself; .env is git-ignored
```
`AERIS_LLM_PROVIDER=mock|gemini` (default mock), `GEMINI_API_KEY`, `AERIS_GEMINI_MODEL` (optional). `aeris.llm.create_llm_client(settings_from_env(env_file=".env"))`. Real environment variables override `.env`; `.env` is only read when a path is passed.

### 5-6. Tests run and results (actual)
- `python -m pytest` -> **810 passed, 2 skipped, 0 failed** (715 before). The 2 skipped are the live Gemini tests.
- `python -m ruff check .` -> All checks passed. `python -m ruff format --check .` -> 123 files already formatted.
- By kind: mocked-Gemini unit tests = 95 (client 63, factory 14 incl. 1 mock-default regression, agent-with-Gemini 18 incl. 1 using real SDK response types; the 18 + 63 + 14 = 95); existing mock-provider tests and scenario tests = the 715 pre-existing ones, all still passing; live Gemini = 0 run.
- Mutation checks (temporary, reverted, suite green again): unbounded retries, unredacted error detail with provider text, disabled thought-step echo, disabled tool-result id validation: each failed at least one test.

### 7. Was a real Gemini request made?
**No.** No key was supplied or used; nothing was sent to Google. Unverified until you run the opt-in test: that Gemini accepts the reduced tool schemas and echoed steps, the `gemini-3.8-flash` id for your key, retry/timeout behaviour on real errors, and answer quality. Opt-in check (needs your key, sends real requests):
```powershell
$env:AERIS_RUN_LIVE_LLM = "1"
.venv\Scripts\python -m pytest tests/live_gemini_test.py -m live_llm -v
```
It checks a basic question, a real tool request executed by the agent, and that AERIS evidence/limitations are present. It prints no key.

### 8. Limitations and outstanding decisions
- Interactions API is Beta; decide whether to keep it or move to generateContent after the live check.
- Live failures are most likely in schema acceptance or step echoing; both are isolated in `gemini.py`.
- No streaming, no conversation memory, no cost tracking; worst-case latency per question is bounded only by rounds x attempts x timeout (60 s default).
- Anthropic provider still deferred.

### 9. Next recommended step
Run the live test with your own key and send me the (key-free) result so adapter fixes can be made if needed; then Phase 10B/11 (Streamlit dashboard) with a provider selector.

### 10. Git status
Nothing staged, committed or pushed by me; branch `main`; `.git/info/exclude` untouched. Phases 4-8 are committed by you; Phase 9 and Phase 10A files are still uncommitted/untracked (see `git status`: modified `.env.example`, `CLAUDE.md`, `README.md`, `docs/CLAUDE_HANDOFF.md`, `pyproject.toml`, `requirements.txt`, `src/aeris/agent/__init__.py`, `src/aeris/llm/__init__.py`; the new agent/llm modules and tests are untracked).

---

## PHASE 9 - Agent: tool calling and evidence-grounded Q&A (latest task; older sections below are unchanged history)
Date: 2026-12-16. Status: implemented and tested with a deterministic MOCK model only; design choices PROPOSED pending review. Phase 10 not started.

### 1. Architecture implemented
`question -> Agent loop -> LLMClient (mock) -> tool calls -> ToolRegistry (validate, run read-only HistoryQueries method) -> structured result -> model -> ... -> final text -> code adds Evidence + Limitations -> AgentAnswer`.
Responsibilities are separate: provider-independent messages and `LLMClient` interface (`aeris.llm`), the mock (`aeris.llm.mock`), tool definitions/registry/execution (`aeris.agent.tools`), the loop (`aeris.agent.agent`), time interpretation (`aeris.agent.timeparse`), evidence/limitations/grounding check (`aeris.agent.evidence`), request/response models (`aeris.agent.models`). No LangChain/LangGraph, no new dependency, no network, no API key. The pipeline, persistence layer, alert rules and config were not changed.

### 2. Files
Created: `src/aeris/llm/{models,client,mock}.py`; `src/aeris/agent/{models,timeparse,tools,evidence,agent}.py`; tests `tests/unit/{agent_builders,test_agent_time,test_agent_tools,test_agent_loop,test_agent_evidence,test_llm_mock}.py`, `tests/scenarios/test_agent_scenarios.py`.
Modified: `src/aeris/llm/__init__.py`, `src/aeris/agent/__init__.py` (exports; were scaffolds), `CLAUDE.md` (status, section 17), `README.md`, this file, `docs/PROJECT_NOTES.md` (local only, section 28). Deleted: none.

### 3. LLM interface design
`LLMClient.complete(messages, tools) -> LLMResponse`. `Message(role system|user|assistant|tool, content, tool_calls, tool_call_id, name)`, `ToolCall(id, name, arguments)`, `ToolDefinition(name, description, parameters=JSON-Schema)`, `LLMResponse` = final `content` XOR `tool_calls` (validated; both/neither is rejected). A real provider adapter translates these to its wire format and raises on transport failure; the loop never changes. The agent treats every reply defensively: a non-`LLMResponse`, an invalid one, or a raised exception ends the question safely (`malformed_response` / `llm_error`).

### 4. Mock LLM behaviour and limitations
`MockLLMClient` is a stateless, deterministic planner: keyword/regex rules pick tools and arguments (zone, object type, colour, severity/status, alert id, time words, ISO dates/ranges, "at 15:30"), it requests tools through the normal interface (several in one round, or dependent ones: alert list -> evidence per alert, using run id and alert id read from the first result), then renders the returned records as text. It does NOT understand language: unrecognised phrasing falls back to a keyword search, a question it cannot use gets a clarification instead of a guess, and its "reasoning" is a rendering of tool results (so it is accurate by construction, not intelligent). It only requests tools that were offered. It exists to exercise the real loop, tools, validation and grounding deterministically; quality of free-form answers can only be judged with a real model (not tested here).

### 5. Tools (all read-only, JSON-Schema from Pydantic models with extra fields forbidden)
`search_frames`, `search_observations`, `get_events` (confirmed), `get_candidate_events`, `get_vehicle_history`, `get_alerts`, `get_alert_evidence` (needs `run_id`, `alert_id`), `get_monitoring_gaps`, `get_location_status` (`zone` + `at` or `time_of_day`[+single-day `period`]), `search_text`.
Common optional filters: `run_id`, `zone`, `object_type`, `entity_id`, `text`, `limit` (1-200), and time as `period` (today | yesterday | this_morning | last_7_days | last_week | YYYY-MM-DD) OR `start`/`end` ISO (naive = property time; date-only `end` = end of that local day). Alerts also take `status`, `severity`, `rule_id`, `requires_manual_review`; events `event_type`.
Envelope: `{tool, ok, found, count, total, truncated, range, records[], notes?}`; every record has `record_class` and `run_id`, UTC timestamps plus `<key>_local` property-time twins, and explanatory labels (`claim` for alerts: entry established / presence only / loitering; `identity`; `meaning` for events, gaps, observations; candidates carry `status: NOT CONFIRMED`). Errors: `{ok:false, error: unknown_tool|invalid_arguments|tool_error|too_many_calls, message}`; execution errors never expose paths or stack traces. Output is bounded by item count and by characters (`truncated` is reported).
No tool can delete a run, replace data or change alert status; a test calls every tool and verifies row counts and history are unchanged.

### 6. Tool-calling sequence (example, real output from scenario B)
Q: "Show the evidence supporting alert ALR-002" ->
1. model -> `get_alerts {}` (call_1); registry validates and runs `HistoryQueries.get_alerts`; result lists ALR-001 (loitering) and ALR-002 (restricted_zone_entry, entry established).
2. model reads run id and alert id from that result -> `get_alert_evidence {run_id: scenario_b_security, alert_id: ALR-002}` (call_2).
3. model -> final text: alert line, finding ("entry established: True; basis: zone observed empty at B-F009, object present at B-F020"), events, observations, frames.
4. agent appends Evidence (alert, events, observations, frames B-F009/B-F020, entity hypothesis, finding; run ids) and Limitations; `rounds=2`, `tool_calls` = the two executed calls.

### 7. Evidence-grounding approach
- Evidence references are collected by code from successful tool outputs only (every frame/observation/event/alert/candidate/gap/entity/finding id with its run id); entity references are annotated as hypotheses.
- Limitations are computed by code, not by the model: no records / failed tools ("not based on stored evidence"), absence not proof of absence, candidates not confirmed, presence-only (entry not established), identity unconfirmed / manual review, gaps = unknown, location not confirmed empty, sampled not continuous, vehicle tracks are hypotheses, keyword hits are leads, truncation.
- Grounding check: record ids written in the answer (recognised by prefix OBS/EV/ALR/CAND/ENT/GAP/LOI/RZ and scenario-style frame ids) must have been returned by a tool; otherwise the draft is withheld, `grounding_issues` says why, and the retrieved evidence is still listed. This is best-effort (it cannot judge free-form claims without ids); the labelled tool results and system prompt carry the rest, and a real model's wording is untested.
- `AgentAnswer.tool_calls` is built only from registry executions, so a model claiming to have run a tool does not appear in it.
- Distinctions kept in the data the model sees: confirmed vs candidate (separate tools, labels), entry vs presence (rule id + claim text), ambiguous identity (`UNCONFIRMED`, compatible hypotheses unmerged, no entity assigned), empty vs gap (`confirmed_empty` only from explicit evidence).

### 8. Time handling
The agent takes an injected `clock`; `ask` reads it once per question. "Today" is the property-local date (`Asia/Kolkata`), not the UTC date: with reference 2025-01-16 20:00 UTC the property date is 2025-01-17 (tested). Periods convert to inclusive UTC bounds through `local_day_bounds`; naive explicit times are property time, aware times are kept; midnight-crossing ranges work (scenario B straddles local midnight; tested against direct queries). Unreadable or contradictory time (`tomorrow`, period+start, end<start) is rejected with a message, never guessed. `last_week` = previous Monday-Sunday; `last_7_days` includes today (my definitions; documented in the tool description and echoed in each answer as "Time interpreted as ..."). The system prompt states the timezone and today's property date.

### 9. Tests and results (actual)
Commands (project venv): `python -m pytest`, `python -m ruff check .`, `python -m ruff format --check .`.
- `python -m pytest` -> **715 passed, 0 failed** (584 before; +131 collected cases: time 17, tools 38, loop 23, evidence 18, mock 24, scenarios 11).
- Ruff check: All checks passed. Ruff format --check: 115 files already formatted.
- Covered: registration (10 read-only tools, no write names, closed schemas), valid/invalid arguments, unknown tools (incl. `os.system`, `delete_run`), delegation to the exact `HistoryQueries` call with converted times, serialisation, missing alert, contained tool errors, bounds, read-only guarantee; loop: normal, sequential, parallel, final-without-tools, unknown tool, invalid-then-retry, tool error, max rounds, per-round cap, reused call id, six malformed-response shapes, provider failure, injected clock, determinism; evidence: ids match retrieved/stored records, ungrounded draft withheld, candidate/confirmed, entry/presence, ambiguous identity, gaps vs empty, no-match, truncation disclosure; scenarios A/B/C: today/yesterday alerts, alert evidence (two rounds), person in warehouse, warehouse gaps, candidates, blue SUV last seen, location inside a gap, midnight-crossing observations, DB unchanged afterwards.
- Mutation checks (temporary, reverted, suite green again): grounding off, no round limit, candidate caveat removed, presence labelled as entry, UTC date used, gap labelled empty, extra arguments allowed, exception text leaked, naive time read as UTC: each failed at least one test.
- Not tested/claimed: any real LLM, network, Docker, dashboard, deployment, notification delivery.

### 10. Known limitations
- Only the rule-based mock exists: answer quality, paraphrase handling and honesty of a real model's wording are unverified. The mock handles a fixed set of question shapes; ambiguous phrasing may pick a poor tool.
- The grounding check recognises ids, not arbitrary claims; a model could still misstate a time or count without citing a new id.
- Alert ids repeat across runs; the agent must carry `run_id` (tools and answers do). Cross-run questions list every run.
- `get_location_status` without a run returns one row per run (runs with no data in range report unknown).
- Tool output is capped (25 records / 30k chars by default), so large histories are summarised as truncated, not paged.
- No conversation memory across questions (single-turn); no streaming; no authentication; no caching.

### 11. Next recommended phase
Phase 10 options (your call): (a) a real provider adapter behind `LLMClient` (Anthropic, key via environment, prompt/tool-schema checks, a recorded-response test harness, no secrets logged), or (b) the Streamlit dashboard over `HistoryQueries` and the agent. I would do (a) first so the dashboard can show real answers.

### 12. Git status
Nothing staged, committed or pushed; branch `main`; `.git/info/exclude` untouched; `docs/PROJECT_NOTES.md` stays local-only. All Phase 4-9 work is uncommitted.

---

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
