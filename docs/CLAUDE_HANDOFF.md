# Claude → ChatGPT Handoff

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
