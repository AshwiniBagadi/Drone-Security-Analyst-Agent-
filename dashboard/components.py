"""Reusable HTML components. Pure functions returning strings; no Streamlit calls.

Every piece of data is escaped here: frame text, summaries and messages are untrusted input.
"""

from collections.abc import Sequence
from datetime import datetime
from html import escape

from aeris.timeutil import to_local

# An original 8x8 pixel mark: a drone seen from above.
_PIXELS = ("11000011", "11000011", "00111100", "00122100", "00122100", "00111100", "11000011",
           "11000011")  # fmt: skip
_COLOURS = {"1": "#a78bfa", "2": "#ffd166"}


_GLYPHS = {  # 5x7 pixel letters for the wordmark
    "A": ("01110", "10001", "10001", "11111", "10001", "10001", "10001"),
    "E": ("11111", "10000", "10000", "11110", "10000", "10000", "11111"),
    "R": ("11110", "10001", "10001", "11110", "10100", "10010", "10001"),
    "I": ("11111", "00100", "00100", "00100", "00100", "00100", "11111"),
    "S": ("01111", "10000", "10000", "01110", "00001", "00001", "11110"),
}


def _cells(rows: Sequence[str], left: int, top: int, colours: dict[str, str]) -> str:
    return "".join(
        f'<rect x="{left + x}" y="{top + y}" width="1" height="1" fill="{colours[c]}"/>'
        for y, row in enumerate(rows)
        for x, c in enumerate(row)
        if c in colours
    )


def logo_svg() -> str:
    """Mark plus wordmark, drawn as pixels so it needs no web font (used with ``st.logo``)."""
    body = _cells(_PIXELS, 0, 0, _COLOURS)
    for i, letter in enumerate("AERIS"):
        body += _cells(_GLYPHS[letter], 11 + 6 * i, 1, {"1": "#e9e6f5"})
    return (
        '<svg xmlns="http://www.w3.org/2000/svg" width="160" height="32" viewBox="0 0 40 8" '
        f'shape-rendering="crispEdges">{body}</svg>'
    )


def brand() -> str:
    return (
        '<div class="ae-brand"><span>Drone security monitoring for one property. '
        "AERIS: Autonomous Environmental &amp; Risk Intelligence.</span></div>"
    )


def local_time(moment: datetime, tz: str) -> str:
    return to_local(moment, tz).strftime("%d %b %Y · %H:%M %Z")


def banner(detail: str) -> str:
    return (
        '<div class="ae-banner" role="status">'
        "<strong>SIMULATION MODE — HISTORICAL SCENARIO PLAYBACK</strong>"
        f"<span>{escape(detail)}</span></div>"
    )


def hero(title: str, text: str) -> str:
    return f'<div class="ae-hero"><h1>{escape(title)}</h1><p>{escape(text)}</p></div>'


def section(title: str, note: str = "") -> str:
    extra = f"<small>{escape(note)}</small>" if note else ""
    return f'<div class="ae-section">{escape(title)} {extra}</div>'


def chip(label: str, tone: str = "muted") -> str:
    return f'<span class="ae-chip t-{tone}">{escape(label)}</span>'


def empty(text: str) -> str:
    return f'<div class="ae-empty">{escape(text)}</div>'


def kpi_row(cards: Sequence[tuple[str, int, str, str]]) -> str:
    """``(label, value, tone, hint)`` per card."""
    body = "".join(
        f'<div class="ae-card ae-kpi t-{tone}"><div class="l">{escape(label)}</div>'
        f'<div class="v">{int(value)}</div><div class="h">{escape(hint)}</div></div>'
        for label, value, tone, hint in cards
    )
    return f'<div class="ae-grid">{body}</div>'


def severity_bars(rows: Sequence[tuple[str, int, str]]) -> str:
    """``(label, count, tone)``; bar length is relative to the total."""
    total = sum(n for _, n, _ in rows)
    body = "".join(
        f'<div class="ae-sev">{chip(label, tone)}<div class="ae-track">'
        f'<div class="ae-fill t-{tone}" style="width:{100 * n / total if total else 0:.0f}%">'
        f"</div></div><b>{int(n)}</b></div>"
        for label, n, tone in rows
    )
    return f'<div class="ae-card">{body}</div>'


def feed_item(
    title: str,
    chips: Sequence[tuple[str, str]],
    text: str,
    meta: str,
    tone: str = "muted",
    css: str = "",
) -> str:
    tags = " ".join(chip(label, t) for label, t in chips)
    return (
        f'<div class="ae-card ae-item t-{tone} {css}"><div class="top">'
        f"<strong>{escape(title)}</strong><span>{tags}</span></div>"
        f'<p>{escape(text)}</p><div class="ae-meta">{escape(meta)}</div></div>'
    )


def mark(kind: str, tone: str, label: str = "") -> str:
    """One sample mark of a zone strip. Fill and border differ by kind, not only colour."""
    title = f' title="{escape(label)}"' if label else ""
    return f'<i class="ae-mark k-{escape(kind)} t-{tone}"{title}></i>'


def legend(items: Sequence[tuple[str, str, str]]) -> str:
    """``(kind, tone, label)`` per entry."""
    body = "".join(f"<span>{mark(k, t)}{escape(label)}</span>" for k, t, label in items)
    return f'<div class="ae-legend">{body}</div>'


def zone_card(
    name: str,
    chips: Sequence[tuple[str, str]],
    rows: Sequence[tuple[str, str]],
    tone: str = "muted",
    samples: Sequence[tuple[str, str, str]] = (),
) -> str:
    """``samples``: ``(kind, tone, label)``, oldest first; drawn as a strip."""
    tags = " ".join(chip(label, t) for label, t in chips)
    body = "".join(
        f'<div class="ae-row"><span>{escape(k)}</span><b>{escape(v)}</b></div>' for k, v in rows
    )
    strip = "".join(mark(k, t, label) for k, t, label in samples)
    if strip:
        strip = f'<div class="ae-strip" role="img" aria-label="Samples, oldest first">{strip}</div>'
    return (
        f'<div class="ae-card ae-zone t-{tone}"><h3>{escape(name)}</h3>{tags}'
        f'{strip}<div class="ae-rows">{body}</div></div>'
    )


def callout(title: str, text: str, label: str, tone: str) -> str:
    return (
        f'<div class="ae-card ae-callout t-{tone}">{chip(label, tone)}'
        f"<h3>{escape(title)}</h3><p>{escape(text)}</p></div>"
    )


def bullets(items: Sequence[str]) -> str:
    body = "".join(f"<li>{escape(i)}</li>" for i in items)
    return f'<ul class="ae-list">{body}</ul>'


def subhead(text: str) -> str:
    return f'<div class="ae-subhead">{escape(text)}</div>'


def facts(rows: Sequence[tuple[str, str]], stacked: bool = False) -> str:
    """Label/value pairs. ``stacked`` puts long text under its label."""
    css = "ae-row ae-stack" if stacked else "ae-row ae-fact"
    body = "".join(
        f'<div class="{css}"><span>{escape(k)}</span><b>{escape(v)}</b></div>' for k, v in rows
    )
    return f'<div class="ae-card">{body}</div>'


def timeline_entry(
    kind: str,
    chips: Sequence[tuple[str, str]],
    tone: str,
    when: str,
    text: str,
    rows: Sequence[tuple[str, str]] = (),
) -> str:
    tags = " ".join(chip(label, t) for label, t in chips)
    body = "".join(
        f'<div class="ae-row"><span>{escape(k)}</span><b>{escape(v)}</b></div>' for k, v in rows
    )
    return (
        f'<div class="ae-entry k-{escape(kind)} t-{tone}"><div class="top">{tags}'
        f"<time>{escape(when)}</time></div><p>{escape(text)}</p>"
        + (f'<div class="ae-rows">{body}</div>' if body else "")
        + "</div>"
    )


def _cell(text: str) -> str:
    css = ' class="nw"' if len(text) <= 26 else ""  # short values never break mid-date
    return f"<td{css}>{escape(text)}</td>"


def table(headers: Sequence[str], rows: Sequence[Sequence[str]], wide: bool = False) -> str:
    """``wide``: many columns; long text keeps a readable width and the box scrolls."""
    head = "".join(f"<th>{escape(h)}</th>" for h in headers)
    body = "".join("<tr>" + "".join(_cell(c) for c in r) + "</tr>" for r in rows)
    css = "ae-table ae-wide" if wide else "ae-table"
    return (
        f'<div class="ae-scroll"><table class="{css}"><thead><tr>{head}</tr></thead>'
        f"<tbody>{body}</tbody></table></div>"
    )
