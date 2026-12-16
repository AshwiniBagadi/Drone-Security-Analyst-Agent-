# Submission checklist

Three public links are to be submitted: the deployed app, the report, and the video. None exists yet.

## Deliverables

| Item | State | Where / what is left |
|---|---|---|
| Feature specification | Ready | README, "Feature specification" |
| Architecture document | Ready | `docs/ARCHITECTURE.md` |
| Working prototype | Ready locally | README, "Run locally" |
| Scenarios and historical frame index | Ready | `data/raw/`, Activity History |
| Test results | Ready | README, "Testing" |
| README | Ready, screenshots missing | Add screenshots |
| Deployed application | **To do** | Link: `__________` (not a GitHub link) |
| Report (PDF or Google Doc, publicly viewable) | **To do** | Link: `__________` |
| Video, 5–8 minutes, own voice | **To do** | Link: `__________` · script in `docs/DEMO_SCRIPT.md` |
| GitHub repository | **To do: commit and push the current work** | |
| AI tool usage and process | **To do in the report** | See below |
| Known limitations | Ready | README, "Limitations" |

## Report outline

The report carries significant weight. Suggested sections:

1. Problem and value to the owner; key requirements
2. Approach, with the architecture diagram
3. Assumptions (simulated text input, one property, rule thresholds)
4. Tool choices and why
5. Testing, including incident and edge-case scenarios
6. Results, with the caveat that they are agreement with self-written scenarios
7. AI tool usage: which tools, for what, how output was checked, what went wrong and was fixed
8. What was done before the first prompt
9. Limitations, next steps, new things learned

## Known gaps against a fuller product

- No one-sentence video summary.
- The analyst does not remember the previous question.
- Perception is rule-based on text; no vision model.

## Before submitting

- [ ] `pytest`, `ruff check`, `ruff format --check` pass on the committed code
- [ ] No key, `.env`, database or private document in the repository
- [ ] `git status` reviewed; `.claude/launch.json` is already tracked, so keep or remove it deliberately
- [x] `docker build` and `docker run` succeed somewhere with Docker (local, 2026-12-16)
- [ ] Deployment opens in a private window, shows "public demo, read-only", offers only Mock, and has no Acknowledge / Resolve buttons
- [ ] All three links open while signed out
- [ ] Video is within 5–8 minutes and audible
- [ ] Demo and report never describe the data as real or live
