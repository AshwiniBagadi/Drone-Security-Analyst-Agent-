# AERIS demo script (target 7:30; allowed 5–8 minutes)

About 80% product demonstration, 20% process. Record your own voice. All data shown is simulated; say so, and do not describe it as footage or a live feed.

## Before recording

1. Start the app in demo mode, so nothing can change and only Mock is offered:

   ```powershell
   $env:AERIS_DEMO_MODE = "true"
   ```

   ```powershell
   .venv\Scripts\python -m streamlit run dashboard/app.py
   ```

2. Browser at 1440×900 or full screen, zoom 100%, notifications off, no `.env` or key on screen.
3. Select scenario **B**, playback time at the far right (17 Jan 2025 · 00:20 IST).
4. Open in the editor, for the process part: your first prompt, one phase brief, the test run in a terminal. Check each for keys and private details first.

To show Acknowledge / Resolve instead, record that part in local mode on a throwaway database (set `AERIS_DB_PATH` to a new file).

## Script

| Time | Do | Say (adapt to your own words) | You should see |
|---|---|---|---|
| 0:00–0:40 | Overview | "AERIS is a drone security analyst. A docked drone watches four zones. Everything here is simulated: frames are written descriptions, not video, and nothing is live." | Simulation banner, "public demo, read-only" |
| 0:40–1:30 | Click **A**, then **B**. Drag the playback time left, then back right | "I can replay a scenario. Moving the playback time shows only what was known by then." | Counts change; alerts disappear when you go back, return when you go forward |
| 1:30–2:30 | **Zone Monitoring**, scenario **C**. Show the zone layout, then scroll the Parking Lot history | "Three different things: an object was seen, a frame says the area is empty, or we received nothing. A gap is unknown, never empty." | Zone layout (not a map); confirmed empty sample, object observed, drone-wide gap: zone unknown |
| 2:30–3:45 | **Security Alerts**, scenario **B**. **View details** on "stayed too long at the Main Gate", scroll to the evidence. Back, open "entered the restricted Warehouse" | "Two alerts from rules, not from a model. Loitering: 360 seconds at the main gate against a 300 second limit, medium. Warehouse entry: the zone was empty, then a person came in, high. Each shows a recommended action and the exact frames." | Medium alert with frames B-F013 to B-F016; high alert; a note that alerts cannot be acknowledged or resolved |
| 3:45–4:40 | **Activity History**, scenario **C**, **Vehicles**. Then **Video samples**, keywords `Ford` | "Every frame is indexed and searchable by time, zone and object. A grouping is a likely match, not proof it is the same vehicle." | Blue Ford F150, garage, 18 Jan 09:01 IST, frame C-F004 |
| 4:40–6:10 | **AI Security Analyst**, scenario **B**. Click `What alerts were raised?`, open **Supporting evidence** and **How AERIS investigated**. Then type `Show the evidence for ALR-002` | "The analyst calls read-only tools and answers from the results. The evidence and limitations are built by code. Python rules decide what an alert is; a language model can only choose tools and word the answer. This demo uses the offline Mock, a fixed planner and not a language model. It only sees this scenario, up to this time." | Short answer, alert table, evidence table, recommended review, limitations, steps taken |
| 6:10–7:00 | Diagram in `docs/ARCHITECTURE.md`; then terminal and one prompt | "Seven stages, deterministic in the middle, SQLite as the record. I built it in reviewed phases with an AI coding assistant; I wrote briefs, checked results and ran tests." Then describe what you did before the first prompt. | Diagram, test result line |
| 7:00–7:30 | Back to Overview | "Limits: simulated text input, a rule-based extractor, three small scenarios, no authentication, not tested at scale. Next: real video with a vision model, live ingestion, follow-up memory, notifications." | Overview |

If you are over 8 minutes, shorten 0:40–1:30 and 3:45–4:40. If under 5, add **Unconfirmed activity** on scenario C.

## Backup plan

- **Network fails or Gemini is unavailable:** nothing changes. The script uses Mock and runs offline (fonts may fall back).
- **Showing Gemini anyway:** local mode, your own key, as a short extra. Rehearse it, and be ready to say "the service failed; here is the same question on Mock". The app does not switch by itself.
- **A page looks wrong:** reload the browser. If needed, restart Streamlit.
- **Question not understood by Mock:** use the exact wording above.
- Keep a rehearsal recording as a spare.

## Screenshot checklist

- [ ] Overview, scenario B, with the simulation banner
- [ ] Zone Monitoring history, scenario C, showing empty sample, detection and gap
- [ ] ALR-001 with recommended action and frames
- [ ] ALR-002
- [ ] Activity History: the Ford F150 result
- [ ] AI Security Analyst answer with evidence table and limitations
- [ ] Unconfirmed activity, scenario C
- [ ] Test run output
