"""AERIS visual identity: one stylesheet, injected once per rerun.

The pixel font (``--f-pixel``) is decorative only: the banner title and large numbers, plus the
logo (drawn as pixels in ``components``). Headings, buttons and text use Inter; tables, technical
values and timestamps use JetBrains Mono. State is never shown by colour alone: every chip and
legend entry has a text label, and sample marks differ in fill and border. Fonts load from Google
Fonts; every family has a local fallback, so the page stays readable offline.
"""

CSS = """
<style>
@import url('https://fonts.googleapis.com/css2?family=Inter:wght@400;500;600;700&family=JetBrains+Mono:wght@400;600&family=Silkscreen:wght@400;700&display=swap');

:root {
  --bg: #0d0c12; --panel: #171324; --panel-2: #1f1930; --line: #3b3159; --shadow: #050409;
  --text: #e9e6f5; --muted: #b4aeca;
  --lavender: #a78bfa; --yellow: #ffd166; --blue: #5ab0ff;
  --green: #7bd88f; --amber: #f5a524; --red: #ff6b6b;
  --f-pixel: 'Silkscreen', 'Consolas', 'Courier New', monospace;
  --f-body: 'Inter', 'Segoe UI', system-ui, sans-serif;
  --f-data: 'JetBrains Mono', 'Cascadia Mono', 'Consolas', monospace;
}

.stApp {
  background-color: var(--bg);
  background-image: radial-gradient(rgba(167,139,250,.08) .7px, transparent .9px);
  background-size: 12px 12px;
}
.stApp, .stApp p, .stApp label { font-family: var(--f-body); line-height: 1.6; }
header[data-testid="stHeader"] { background: transparent; }
img[data-testid="stSidebarLogo"], img[data-testid="stHeaderLogo"] { height: 2.4rem; }
[data-testid="stMainBlockContainer"] { max-width: 1240px; padding-top: 2.2rem; }
section[data-testid="stSidebar"] { background: #120f1c; border-right: 3px solid var(--line); }
section[data-testid="stSidebar"] a[data-testid="stSidebarNavLink"] {
  border: 2px solid transparent; border-radius: 0;
}
section[data-testid="stSidebar"] a[data-testid="stSidebarNavLink"][aria-current="page"] {
  border-color: var(--lavender); background: var(--panel-2); box-shadow: 4px 4px 0 var(--shadow);
}
.stApp a:focus-visible, .stApp button:focus-visible, .stApp [role="slider"]:focus-visible {
  outline: 3px solid var(--yellow); outline-offset: 2px;
}
.stApp [data-testid="stSegmentedControl"] button, .stApp [data-testid="stButtonGroup"] button {
  border-radius: 0; border-width: 2px; font-family: var(--f-body); font-weight: 600;
}

/* brand */
.ae-brand { margin-bottom: .6rem; }
.ae-brand span { display: block; font: 500 .8rem/1.55 var(--f-body); color: var(--muted); }

/* simulation banner */
.ae-banner {
  display: flex; flex-wrap: wrap; gap: .5rem 1.25rem; align-items: center;
  border: 2px solid var(--yellow); background: #221c10; box-shadow: 5px 5px 0 var(--shadow);
  padding: .75rem 1.1rem; margin-bottom: 2rem;
}
.ae-banner strong { font: .76rem var(--f-pixel); color: var(--yellow); letter-spacing: .04em; }
.ae-banner span { font: .8rem var(--f-data); color: var(--muted); }

/* headings */
.ae-hero h1 {
  font: 600 clamp(1.7rem, 3vw, 2.2rem)/1.2 var(--f-body); margin: 0; padding: 0;
  color: var(--text); letter-spacing: -.01em;
}
.ae-hero p { color: var(--muted); margin: .6rem 0 1.75rem; max-width: 66ch; font-size: 1rem; }
.ae-section {
  display: flex; flex-wrap: wrap; align-items: center; gap: .35rem .75rem;
  margin: 2.25rem 0 .9rem; font: 600 1.15rem/1.4 var(--f-body); color: var(--text);
}
.ae-section::before {
  content: ""; width: 8px; height: 8px; background: var(--yellow);
  box-shadow: 8px 8px 0 var(--lavender); margin: -8px 6px 0 0;
}
.ae-section small { font: 400 .84rem var(--f-body); color: var(--muted); }

/* cards */
.ae-grid { display: grid; gap: 1rem; grid-template-columns: repeat(auto-fit, minmax(170px, 1fr)); }
.ae-card {
  background: var(--panel); border: 2px solid var(--line); box-shadow: 5px 5px 0 var(--shadow);
  padding: 1.05rem 1.15rem; transition: transform .12s ease, border-color .12s ease;
}
.ae-card:hover { transform: translate(-1px, -1px); border-color: var(--lavender); }
.ae-kpi { border-top-width: 5px; border-top-color: var(--tone, var(--lavender)); }
.ae-kpi .v { font: 700 2.4rem/1.25 var(--f-pixel); color: var(--tone, var(--text)); }
.ae-kpi .l { font: 600 .74rem var(--f-body); letter-spacing: .07em; color: var(--text); }
.ae-kpi .h { font-size: .84rem; color: var(--muted); }

/* chips and tones */
.ae-chip {
  display: inline-flex; align-items: center; gap: .4rem; border: 2px solid var(--tone, var(--line));
  color: var(--tone, var(--muted)); font: 600 .68rem/1 var(--f-body); padding: .3rem .5rem;
  letter-spacing: .05em; text-transform: uppercase;
}
.ae-chip::before { content: ""; width: 6px; height: 6px; background: currentColor; }
.t-red { --tone: var(--red); } .t-amber { --tone: var(--amber); } .t-blue { --tone: var(--blue); }
.t-green { --tone: var(--green); } .t-yellow { --tone: var(--yellow); }
.t-lavender { --tone: var(--lavender); } .t-muted { --tone: var(--muted); }

/* severity bars */
.ae-sev { display: grid; grid-template-columns: 86px 1fr 34px; gap: .7rem; align-items: center;
  margin: .55rem 0; }
.ae-track { height: 16px; background: var(--bg); border: 2px solid var(--line); }
.ae-fill { height: 100%; background: repeating-linear-gradient(90deg,
  var(--tone) 0 9px, transparent 9px 11px); }
.ae-sev b { font: 700 1.05rem var(--f-pixel); text-align: right; }

/* feeds */
.ae-item { border-left: 5px solid var(--tone, var(--line)); }
.ae-item + .ae-item { margin-top: .9rem; }
.ae-item .top { display: flex; flex-wrap: wrap; gap: .5rem; align-items: center;
  justify-content: space-between; }
.ae-item p { margin: .6rem 0 0; font-size: .93rem; color: var(--text); }
.ae-meta { font: .76rem/1.6 var(--f-data); color: var(--muted); margin-top: .5rem;
  overflow-wrap: anywhere; }
.ae-candidate { border: 2px dashed var(--amber); background: #1c1612; }
.ae-empty { border: 2px dashed var(--line); padding: 1rem; color: var(--muted); font-size: .9rem; }

.ae-callout { border-left: 5px solid var(--tone, var(--lavender)); }
.ae-callout h3 { font: 600 1.08rem var(--f-body); margin: .55rem 0 .2rem; padding: 0;
  color: var(--text); }
.ae-callout p { margin: 0; color: var(--muted); font-size: .9rem; }

/* zone layout: a conceptual 2 x 2 grid, not a map */
.ae-zones { grid-template-columns: repeat(2, minmax(0, 1fr)); }
@media (max-width: 700px) { .ae-zones { grid-template-columns: 1fr; } }
.ae-zone { border-top: 5px solid var(--tone, var(--line)); }
.ae-zone h3 { font: 600 1.1rem var(--f-body); margin: 0 0 .65rem; padding: 0;
  color: var(--text); }
.ae-strip { display: flex; flex-wrap: wrap; gap: 4px; margin-top: .75rem; }
.ae-mark { width: 14px; height: 22px; border: 2px solid var(--tone); background: var(--tone);
  display: inline-block; }
.ae-mark.k-empty { background: transparent; }
.ae-mark.k-uncertain, .ae-mark.k-inconclusive { background: transparent; border-style: dashed; }
.ae-mark.k-gap { background: repeating-linear-gradient(135deg,
  var(--tone) 0 3px, transparent 3px 6px); }
.ae-mark.k-unknown { background: transparent; border-style: dotted; }
.ae-legend { display: flex; flex-wrap: wrap; gap: .4rem 1.1rem; font-size: .82rem;
  color: var(--muted); margin: .2rem 0 .9rem; }
.ae-legend span { display: inline-flex; align-items: center; gap: .4rem; }

/* label / value rows */
.ae-rows { margin-top: .75rem; font-size: .86rem; }
.ae-row { display: flex; flex-wrap: wrap; justify-content: space-between; gap: .1rem .75rem;
  padding: .34rem 0; border-top: 1px solid rgba(59,49,89,.6); }
.ae-row span { color: var(--muted); }
.ae-row b { font: 400 .78rem/1.6 var(--f-data); text-align: right; margin-left: auto;
  overflow-wrap: anywhere; }
.ae-stack { display: block; }
.ae-stack b { display: block; text-align: left; font-family: var(--f-body); font-size: .9rem; }

/* buttons */
.stApp .stButton button { border-radius: 0; border-width: 2px;
  box-shadow: 4px 4px 0 var(--shadow); font-weight: 600; }
.stApp .stButton button:hover { border-color: var(--lavender); transform: translate(-1px, -1px); }

/* timeline */
.ae-timeline { border-left: 3px solid var(--line); padding-left: 1rem; margin-left: .35rem; }
.ae-entry { position: relative; margin-bottom: .9rem; border: 2px solid var(--line);
  border-left: 6px solid var(--tone, var(--line)); background: var(--panel); padding: .8rem 1rem; }
.ae-entry::before { content: ""; position: absolute; left: calc(-1rem - 13px); top: 1.05rem;
  width: 10px; height: 10px; background: var(--tone, var(--line)); }
.ae-entry .top { display: flex; flex-wrap: wrap; gap: .5rem .75rem; align-items: center; }
.ae-entry time { font: .82rem var(--f-data); color: var(--text); order: -1; }
.ae-entry p { margin: .55rem 0 0; font-size: .92rem; }
.ae-entry .ae-row { align-items: baseline; }
.ae-entry .ae-row b { white-space: normal; overflow-wrap: anywhere; }
.ae-entry.k-uncertain, .ae-entry.k-inconclusive { border-style: dashed; }
.ae-entry.k-gap { border-color: var(--red); background:
  repeating-linear-gradient(135deg, rgba(255,107,107,.10) 0 8px, transparent 8px 16px),
  var(--panel); }
.ae-entry.k-unknown { border-style: dotted; background: transparent; }

/* reference-time slider: its end labels wrap in the sidebar and need their own room */
[data-testid="stSidebar"] [data-testid="stSlider"] { margin-bottom: 1.75rem; }

/* analyst */
.ae-msg { border: 2px solid var(--line); border-left: 6px solid var(--tone, var(--line));
  background: var(--panel); padding: .65rem .9rem; margin: .25rem 0; }
.ae-msg span { font: 600 .76rem var(--f-body); color: var(--muted); }
.ae-subhead { font: 600 .95rem var(--f-body); color: var(--text); margin: 1rem 0 .45rem; }
.ae-list { margin: .2rem 0 .5rem; padding-left: 1.15rem; font-size: .9rem; }
.ae-msg p { margin: .3rem 0 0; font-size: .94rem; white-space: pre-wrap; overflow-wrap: anywhere; }

/* tables */
.ae-scroll { overflow-x: auto; background: var(--panel); border: 2px solid var(--line); }
.ae-table { width: 100%; border-collapse: collapse; font-size: .82rem; margin: 0; }
.ae-table th { font: 600 .76rem var(--f-body); letter-spacing: .04em; color: var(--lavender);
  text-align: left; background: var(--panel-2); border-bottom: 2px solid var(--line);
  padding: .6rem .65rem; }
.ae-table td { border-bottom: 1px solid var(--line); padding: .55rem .65rem;
  font-family: var(--f-data); vertical-align: top; }
.ae-table tr:last-child td { border-bottom: 0; }
.ae-table .nw { white-space: nowrap; }
.ae-wide td:not(.nw) { min-width: 17rem; }
.ae-table tr:hover td { background: var(--panel-2); }

@media (prefers-reduced-motion: reduce) { .ae-card { transition: none; } }
@media (max-width: 640px) {
  .ae-kpi .v { font-size: 2rem; }
  [data-testid="stMainBlockContainer"] { padding-top: 4.5rem; }
  img[data-testid="stSidebarLogo"], img[data-testid="stHeaderLogo"] { height: 1.6rem; }
  header[data-testid="stHeader"] { background: var(--bg); }
}
</style>
"""
