#!/usr/bin/env python3
"""Build the animated SVG diagrams used in the README.

Writes docs/images/<name>-dark.svg and docs/images/<name>-light.svg for:
current-state, solution, architecture, pipeline.

Animation uses SMIL (<animate>, <animateMotion>, <animateTransform>), which
GitHub renders inside <img>. Moving or blinking decorations carry
class="motion" and are hidden when the viewer asks for reduced motion; every
diagram is readable with no animation at all. Same visual language as the
other portfolio projects (palette, fonts, helper class), new drawings.

Text in the diagrams is taken from the repository: the plan lines are the
mixed-release fixture's changes as `terraform plan` prints them, and the
review and guardrail texts are output of scripts/review_plan.py with the
stand-in model (see the README's example review).

Usage:
    python3 docs/diagrams/build_diagrams.py
Standard library only.
"""

from __future__ import annotations

import pathlib
from xml.sax.saxutils import escape

OUT = pathlib.Path(__file__).resolve().parent.parent / "images"

SANS = '-apple-system, BlinkMacSystemFont, "Segoe UI", Helvetica, Arial, sans-serif'
MONO = "ui-monospace, SFMono-Regular, Menlo, Consolas, monospace"

THEMES = {
    "dark": {
        "bg": "#0D1117",
        "card": "#161B22",
        "stroke": "#30363D",
        "text": "#E6EDF3",
        "muted": "#7D8590",
        "accent": "#2F81F7",
        "green": "#3FB950",
        "purple": "#A371F7",
        "red": "#F85149",
        "amber": "#D29922",
        "tint": 0.16,
        "paper": "#F6F4EF",
        "ink": "#1F2A37",
    },
    "light": {
        "bg": "#FFFFFF",
        "card": "#F6F8FA",
        "stroke": "#D1D9E0",
        "text": "#1F2328",
        "muted": "#59636E",
        "accent": "#0969DA",
        "green": "#1A7F37",
        "purple": "#8250DF",
        "red": "#CF222E",
        "amber": "#9A6700",
        "tint": 0.10,
        "paper": "#F6F4EF",
        "ink": "#1F2A37",
    },
}


def e(text: str) -> str:
    return escape(text, {'"': "&quot;"})


def kt(*times: float) -> str:
    """keyTimes string. Always starts at 0 and ends at 1."""
    values = [0.0, *times, 1.0]
    for a, b in zip(values, values[1:], strict=False):
        if b < a:
            raise ValueError(f"keyTimes not increasing: {values}")
    return ";".join(f"{v:.4f}".rstrip("0").rstrip(".") if v not in (0, 1) else str(int(v)) for v in values)


class Svg:
    def __init__(self, width: int, height: int, theme: str, title: str, desc: str):
        self.w, self.h = width, height
        self.c = THEMES[theme]
        self.title, self.desc = title, desc
        self.parts: list[str] = []
        self._markers: dict[str, str] = {}

    def add(self, s: str) -> None:
        self.parts.append(s)

    # ---- primitives -------------------------------------------------------

    def rect(self, x, y, w, h, fill=None, stroke=None, rx=10, dash=False, sw=1.2, opacity=None):
        fill = fill or self.c["card"]
        stroke = stroke or self.c["stroke"]
        d = ' stroke-dasharray="6 5"' if dash else ""
        o = f' opacity="{opacity}"' if opacity is not None else ""
        self.add(
            f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="{rx}" fill="{fill}" stroke="{stroke}" '
            f'stroke-width="{sw}"{d}{o}/>'
        )

    def tinted(self, x, y, w, h, color, rx=10, dash=False, sw=1.4, k=1.0):
        d = ' stroke-dasharray="6 5"' if dash else ""
        self.add(
            f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="{rx}" fill="{color}" '
            f'fill-opacity="{self.c["tint"] * k:.3f}" stroke="{color}" stroke-width="{sw}"{d}/>'
        )

    def text(self, x, y, s, size=13, color=None, weight=400, anchor="start", mono=False):
        color = color or self.c["text"]
        fam = "m" if mono else "s"
        self.add(
            f'<text x="{x}" y="{y}" class="{fam}" font-size="{size}" font-weight="{weight}" fill="{color}" '
            f'text-anchor="{anchor}">{e(s)}</text>'
        )

    def line(self, d, color=None, sw=1.6, dash=False, arrow=True):
        color = color or self.c["muted"]
        m = f' marker-end="url(#arrow-{self.marker(color)})"' if arrow else ""
        da = ' stroke-dasharray="5 5"' if dash else ""
        self.add(
            f'<path d="{d}" fill="none" stroke="{color}" stroke-width="{sw}"{da}{m} '
            f'stroke-linecap="round" stroke-linejoin="round"/>'
        )

    def marker(self, color: str) -> str:
        key = color.lstrip("#")
        self._markers[key] = color
        return key

    def pill(self, x, y, w, h, label, color, mono=False, size=12, weight=600):
        self.add(
            f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="{h / 2}" fill="{color}" '
            f'fill-opacity="{self.c["tint"]}" stroke="{color}" stroke-width="1.2"/>'
        )
        self.text(
            x + w / 2, y + h / 2 + size * 0.36, label, size=size, color=color, weight=weight, anchor="middle", mono=mono
        )

    # ---- motion -----------------------------------------------------------

    def packet(self, path, color, dur, begin=0.0, r=4.5, key_points=None, key_times=None, show=None):
        """A dot that travels along a path, forever. `begin` is a phase offset
        (negative begin, so the dot is on its path at t=0). `show` = (cycle,
        on, off): the dot is only visible between those fractions."""
        begin = -begin if begin else 0
        extra = ""
        if key_points:
            extra = f' keyPoints="{key_points}" keyTimes="{key_times}" calcMode="linear"'
        vis, start = "", ""
        if show:
            cyc, on, off = show
            a, b = max(on, 0.0003), min(off, 0.9990)
            vis = (
                f'<animate attributeName="opacity" values="0;0;1;1;0;0" '
                f'keyTimes="{kt(a - 0.0002, a, b, b + 0.0002)}" dur="{cyc}s" repeatCount="indefinite"/>'
            )
            start = ' opacity="0"'
        self.add(
            f'<g class="motion"{start}>{vis}<circle r="{r}" fill="{color}">'
            f'<animateMotion dur="{dur}s" begin="{begin}s" repeatCount="indefinite" path="{path}"{extra}/>'
            f'</circle><circle r="{r * 2.2}" fill="{color}" opacity="0.18">'
            f'<animateMotion dur="{dur}s" begin="{begin}s" repeatCount="indefinite" path="{path}"{extra}/>'
            f"</circle></g>"
        )

    def pulse(self, cx, cy, color, begin=0.0, dur=2.0, r0=5, r1=16):
        begin = -begin if begin else 0
        self.add(
            f'<g class="motion"><circle cx="{cx}" cy="{cy}" r="{r0}" fill="none" stroke="{color}" stroke-width="2">'
            f'<animate attributeName="r" values="{r0};{r1}" keyTimes="0;1" dur="{dur}s" begin="{begin}s" '
            f'repeatCount="indefinite"/>'
            f'<animate attributeName="opacity" values="0.9;0" keyTimes="0;1" dur="{dur}s" begin="{begin}s" '
            f'repeatCount="indefinite"/></circle></g>'
        )
        self.add(f'<circle cx="{cx}" cy="{cy}" r="{r0}" fill="{color}"/>')

    def glow(self, x, y, w, h, color, cycle, on, off, rx=10, sw=2.4):
        """Outline that lights up between fractions `on` and `off` of a cycle."""
        a, b = max(on, 0.0002), min(off, 0.9990)
        self.add(
            f'<rect class="motion" x="{x}" y="{y}" width="{w}" height="{h}" rx="{rx}" fill="none" '
            f'stroke="{color}" stroke-width="{sw}" opacity="0">'
            f'<animate attributeName="opacity" values="0;0;1;1;0;0" '
            f'keyTimes="{kt(a - 0.0001, a, b, min(b + 0.008, 0.9999))}" dur="{cycle}s" repeatCount="indefinite"/>'
            f"</rect>"
        )

    def phase(self, cycle, on, off, motion=True):
        """Open a group that is visible only between fractions `on` and `off`.
        Close it with end(). With motion=True it disappears under reduced motion."""
        a, b = max(on, 0.0002), min(off, 0.9990)
        cls = ' class="motion"' if motion else ""
        self.add(
            f'<g{cls} opacity="0"><animate attributeName="opacity" values="0;0;1;1;0;0" '
            f'keyTimes="{kt(a - 0.0001, a, b, b + 0.0001)}" dur="{cycle}s" repeatCount="indefinite"/>'
        )

    def hide_during(self, cycle, on, off):
        """Open a group that is visible except between `on` and `off` (static
        content that an animated layer replaces for a while)."""
        a, b = max(on, 0.0002), min(off, 0.9990)
        self.add(
            f'<g><animate attributeName="opacity" values="1;1;0;0;1;1" '
            f'keyTimes="{kt(a - 0.0001, a, b, b + 0.0001)}" dur="{cycle}s" repeatCount="indefinite"/>'
        )

    def end(self) -> None:
        self.add("</g>")

    def dash_flow(self, d, color, dur=1.2, sw=1.8, dash="4 8"):
        self.add(
            f'<path class="motion" d="{d}" fill="none" stroke="{color}" stroke-width="{sw}" '
            f'stroke-dasharray="{dash}" stroke-linecap="round">'
            f'<animate attributeName="stroke-dashoffset" values="24;0" keyTimes="0;1" dur="{dur}s" '
            f'repeatCount="indefinite"/></path>'
        )

    # ---- icons (simple original shapes) -----------------------------------

    def icon_person(self, x, y, color, s=1.0):
        self.add(
            f'<g transform="translate({x},{y}) scale({s})" fill="none" stroke="{color}" stroke-width="1.8">'
            f'<circle cx="12" cy="8" r="5"/><path d="M2 26 C2 17 22 17 22 26"/></g>'
        )

    def icon_people(self, x, y, color, s=1.0):
        self.add(
            f'<g transform="translate({x},{y}) scale({s})" fill="none" stroke="{color}" stroke-width="1.8">'
            f'<circle cx="10" cy="8" r="4.5"/><path d="M1 25 C1 17 19 17 19 25"/>'
            f'<circle cx="22" cy="9" r="3.6"/><path d="M21 15.5 C26 15.5 29 18 29 24"/></g>'
        )

    def icon_check(self, x, y, color, r=9):
        self.add(
            f'<g transform="translate({x},{y})"><circle r="{r}" fill="{color}" fill-opacity="0.15" '
            f'stroke="{color}" stroke-width="1.6"/><path d="M{-r * 0.45} 0 l{r * 0.3} {r * 0.35} '
            f'l{r * 0.6} {-r * 0.7}" fill="none" stroke="{color}" stroke-width="1.8" stroke-linecap="round"/></g>'
        )

    def icon_cross(self, x, y, color, r=9):
        q = r * 0.38
        self.add(
            f'<g transform="translate({x},{y})"><circle r="{r}" fill="{color}" fill-opacity="0.15" '
            f'stroke="{color}" stroke-width="1.6"/><path d="M{-q} {-q} L{q} {q} M{q} {-q} L{-q} {q}" '
            f'stroke="{color}" stroke-width="1.8" stroke-linecap="round"/></g>'
        )

    def icon_warn(self, x, y, color, s=1.0):
        self.add(
            f'<g transform="translate({x},{y}) scale({s})" fill="none" stroke="{color}" stroke-width="1.8">'
            f'<path d="M12 2 L23 22 H1 Z" stroke-linejoin="round"/><path d="M12 9 V15"/>'
            f'<circle cx="12" cy="18.5" r="0.9" fill="{color}"/></g>'
        )

    def icon_db(self, x, y, color, s=1.0):
        self.add(
            f'<g transform="translate({x},{y}) scale({s})" fill="none" stroke="{color}" stroke-width="1.8">'
            f'<ellipse cx="12" cy="5" rx="10" ry="4"/>'
            f'<path d="M2 5 V21 C2 26 22 26 22 21 V5 M2 13 C2 18 22 18 22 13"/></g>'
        )

    def icon_key(self, x, y, color, s=1.0):
        self.add(
            f'<g transform="translate({x},{y}) scale({s})" fill="none" stroke="{color}" stroke-width="1.8">'
            f'<circle cx="7" cy="12" r="5.5"/><path d="M12.5 12 H25 M21 12 V17 M25 12 V16"/></g>'
        )

    def icon_logs(self, x, y, color, s=1.0):
        self.add(
            f'<g transform="translate({x},{y}) scale({s})" fill="none" stroke="{color}" stroke-width="1.8">'
            f'<rect x="1" y="1" width="24" height="24" rx="3"/>'
            f'<path d="M6 19 V13 M11 19 V8 M16 19 V11 M21 19 V6"/></g>'
        )

    def icon_box(self, x, y, color, s=1.0):
        self.add(
            f'<g transform="translate({x},{y}) scale({s})" fill="none" stroke="{color}" stroke-width="1.8" '
            f'stroke-linejoin="round"><path d="M13 1 L25 7 V19 L13 25 L1 19 V7 Z"/>'
            f'<path d="M1 7 L13 13 L25 7 M13 13 V25"/></g>'
        )

    def icon_id(self, x, y, color, s=1.0):
        self.add(
            f'<g transform="translate({x},{y}) scale({s})" fill="none" stroke="{color}" stroke-width="1.8">'
            f'<rect x="1" y="3" width="26" height="20" rx="3"/><circle cx="9" cy="11" r="3"/>'
            f'<path d="M4 19 C4 15 14 15 14 19 M17 9 H24 M17 13 H24 M17 17 H22"/></g>'
        )

    def icon_gear(self, x, y, color, s=1.0):
        self.add(
            f'<g transform="translate({x},{y}) scale({s})" fill="none" stroke="{color}" stroke-width="1.8">'
            f'<circle cx="12" cy="12" r="4"/><path d="M12 1 V5 M12 19 V23 M1 12 H5 M19 12 H23 '
            f'M4.2 4.2 L7 7 M17 17 L19.8 19.8 M4.2 19.8 L7 17 M17 7 L19.8 4.2"/></g>'
        )

    def icon_lock(self, x, y, color, s=1.0):
        self.add(
            f'<g transform="translate({x},{y}) scale({s})" fill="none" stroke="{color}" stroke-width="1.8">'
            f'<rect x="2" y="10" width="18" height="13" rx="2"/><path d="M6 10 V6 C6 1 16 1 16 6 V10"/>'
            f'<circle cx="11" cy="16.5" r="1.6" fill="{color}"/></g>'
        )

    def icon_swap(self, x, y, color, s=1.0):
        self.add(
            f'<g transform="translate({x},{y}) scale({s})" fill="none" stroke="{color}" stroke-width="1.8" '
            f'stroke-linecap="round" stroke-linejoin="round"><path d="M3 8 H21 L16 3 M21 16 H3 L8 21"/></g>'
        )

    def icon_moon(self, x, y, color, s=1.0):
        self.add(
            f'<g transform="translate({x},{y}) scale({s})" fill="none" stroke="{color}" stroke-width="1.8">'
            f'<path d="M17 3 A10 10 0 1 0 23 17 A8 8 0 0 1 17 3 Z" stroke-linejoin="round"/></g>'
        )

    def icon_wrench(self, x, y, color, s=1.0):
        self.add(
            f'<g transform="translate({x},{y}) scale({s})" fill="none" stroke="{color}" stroke-width="1.8" '
            f'stroke-linejoin="round"><path d="M15 3 A6 6 0 0 0 9.5 11 L2 18.5 L5.5 22 L13 14.5 '
            f'A6 6 0 0 0 21 9 L17.5 12.5 L13.5 10.5 L11.5 6.5 Z"/></g>'
        )

    # ---- output -----------------------------------------------------------

    def render(self) -> str:
        c = self.c
        markers = "".join(
            f'<marker id="arrow-{k}" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" '
            f'orient="auto-start-reverse"><path d="M0 0 L10 5 L0 10 z" fill="{v}"/></marker>'
            for k, v in sorted(self._markers.items())
        )
        style = (
            f".s{{font-family:{SANS};}}"
            f".m{{font-family:{MONO};}}"
            "@media (prefers-reduced-motion: reduce){.motion{display:none;}}"
        )
        head = (
            f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {self.w} {self.h}" width="{self.w}" '
            f'height="{self.h}" role="img" aria-labelledby="t d">'
            f'<title id="t">{e(self.title)}</title><desc id="d">{e(self.desc)}</desc>'
            f"<style>{style}</style><defs>{markers}</defs>"
            f'<rect width="{self.w}" height="{self.h}" rx="14" fill="{c["bg"]}" stroke="{c["stroke"]}"/>'
        )
        return head + "\n".join(self.parts) + "</svg>\n"


def header(s: Svg, kicker: str, title: str, sub: str) -> None:
    c = s.c
    s.text(40, 44, kicker.upper(), size=12, color=c["accent"], weight=700)
    s.text(40, 72, title, size=22, color=c["text"], weight=700)
    s.text(40, 96, sub, size=13.5, color=c["muted"])


# ---------------------------------------------------------------------------
# icons for this project (simple original shapes)
# ---------------------------------------------------------------------------


def icon_doc(s: Svg, x, y, color, sc=1.0):
    s.add(
        f'<g transform="translate({x},{y}) scale({sc})" fill="none" stroke="{color}" stroke-width="1.8" '
        f'stroke-linejoin="round"><path d="M4 1 H16 L22 7 V25 H4 Z M16 1 V7 H22"/>'
        f'<path d="M8 13 H18 M8 17 H18 M8 21 H14" stroke-linecap="round"/></g>'
    )


def icon_chip(s: Svg, x, y, color, sc=1.0):
    """A model: a chip with pins."""
    s.add(
        f'<g transform="translate({x},{y}) scale({sc})" fill="none" stroke="{color}" stroke-width="1.8">'
        f'<rect x="5" y="5" width="16" height="16" rx="3"/><circle cx="13" cy="13" r="3"/>'
        f'<path d="M9 1 V5 M13 1 V5 M17 1 V5 M9 21 V25 M13 21 V25 M17 21 V25 M1 9 H5 M1 13 H5 M1 17 H5 '
        f'M21 9 H25 M21 13 H25 M21 17 H25" stroke-linecap="round"/></g>'
    )


def icon_filter(s: Svg, x, y, color, sc=1.0):
    s.add(
        f'<g transform="translate({x},{y}) scale({sc})" fill="none" stroke="{color}" stroke-width="1.8" '
        f'stroke-linejoin="round"><path d="M2 3 H24 L15 14 V23 L11 21 V14 Z"/></g>'
    )


def icon_list(s: Svg, x, y, color, sc=1.0):
    s.add(
        f'<g transform="translate({x},{y}) scale({sc})" fill="none" stroke="{color}" stroke-width="1.8" '
        f'stroke-linecap="round"><path d="M9 6 H24 M9 13 H24 M9 20 H24"/>'
        f'<circle cx="4" cy="6" r="1.4" fill="{color}"/><circle cx="4" cy="13" r="1.4" fill="{color}"/>'
        f'<circle cx="4" cy="20" r="1.4" fill="{color}"/></g>'
    )


def icon_comment(s: Svg, x, y, color, sc=1.0):
    s.add(
        f'<g transform="translate({x},{y}) scale({sc})" fill="none" stroke="{color}" stroke-width="1.8" '
        f'stroke-linejoin="round"><path d="M2 3 H24 V18 H11 L5 23 V18 H2 Z"/>'
        f'<path d="M7 9 H19 M7 13 H15" stroke-linecap="round"/></g>'
    )


def icon_shield(s: Svg, x, y, color, sc=1.0):
    s.add(
        f'<g transform="translate({x},{y}) scale({sc})" fill="none" stroke="{color}" stroke-width="1.8" '
        f'stroke-linejoin="round"><path d="M12 1 L22 5 V12 C22 18 17 22 12 24 C7 22 2 18 2 12 V5 Z"/>'
        f'<path d="M7.5 12 L11 15.5 L17 9" stroke-linecap="round"/></g>'
    )


def icon_cloud(s: Svg, x, y, color, sc=1.0):
    s.add(
        f'<g transform="translate({x},{y}) scale({sc})" fill="none" stroke="{color}" stroke-width="1.8" '
        f'stroke-linejoin="round"><path d="M7 21 H20 A5 5 0 0 0 20 11 A7 7 0 0 0 6.5 12 A4.5 4.5 0 0 0 7 21 Z"/></g>'
    )


def card(s: Svg, x, y, w, h, title, lines, color, icon=None, size=11.5):
    c = s.c
    s.rect(x, y, w, h, stroke=color, sw=1.3)
    tx = x + 14
    if icon:
        icon(s, x + 12, y + 12, color, 0.8)
        tx = x + 44
    s.text(tx, y + 27, title, size=13, weight=700)
    for i, line in enumerate(lines):
        s.text(x + 14, y + 50 + i * 16, line, size=size, color=c["muted"])


# ---------------------------------------------------------------------------
# 1. current state
# ---------------------------------------------------------------------------

PLAN_LINES = [
    ("", "Terraform will perform the following actions:"),
    ("", ""),
    ("u", "  # azurerm_key_vault_secret.signing_key will be updated in-place"),
    ("u", '  ~ resource "azurerm_key_vault_secret" "signing_key" {'),
    ("", '        id    = "https://kv-fleetops-prod-gwc.vault.azure.net/..."'),
    ("u", "      ~ value = (sensitive value)"),
    ("", "        # (6 unchanged attributes hidden)"),
    ("", "    }"),
    ("u", "  # azurerm_linux_web_app.portal will be updated in-place"),
    ("u", '  ~ resource "azurerm_linux_web_app" "portal" {'),
    ("u", "      ~ app_settings = {"),
    ("u", '          ~ "LINK_TTL_MINUTES"       = "15" -> "60"'),
    ("u", '          ~ "RECORDINGS_ACCOUNT_URL" = "https://stfleet..." -> (known after apply)'),
    ("", "        }"),
    ("", "        # (41 unchanged attributes hidden)"),
    ("", "        # (5 unchanged blocks hidden)"),
    ("", "    }"),
    ("r", "  # azurerm_monitor_diagnostic_setting.recordings_blob must be replaced"),
    ("r", '-/+ resource "azurerm_monitor_diagnostic_setting" "recordings_blob" {'),
    ("", "      ~ target_resource_id = (known after apply) # forces replacement"),
    ("", "        # (3 unchanged blocks hidden)"),
    ("", "    }"),
    ("r", "  # azurerm_role_assignment.portal_recordings must be replaced"),
    ("r", '-/+ resource "azurerm_role_assignment" "portal_recordings" {'),
    ("", "      ~ scope = (known after apply) # forces replacement"),
    ("", "    }"),
    ("x", "  # azurerm_storage_account.recordings must be replaced"),
    ("x", '-/+ resource "azurerm_storage_account" "recordings" {'),
    ("x", '      ~ name = "stfleetrecprodgwc" -> "strecordingsprodgwc" # forces replacement'),
    ("", "      ~ primary_blob_endpoint = (known after apply)"),
    ("", "        # (52 unchanged attributes hidden)"),
    ("", "    }"),
    ("r", "  # azurerm_storage_container.recordings must be replaced"),
    ("r", '-/+ resource "azurerm_storage_container" "recordings" {'),
    ("", "      ~ storage_account_id = (known after apply) # forces replacement"),
    ("", "    }"),
    ("", ""),
    ("", "Plan: 4 to add, 2 to change, 4 to destroy."),
]


def current_state(theme: str) -> str:
    s = Svg(
        1200,
        660,
        theme,
        "Current state: an approver scrolls a long Terraform plan and approves",
        "A terminal shows the Terraform plan of a release scrolling past. Among routine in-place updates, one line "
        "says the storage account with the drive recordings must be replaced because its name changes. The "
        "engineering manager sees 'looks routine' and clicks Approve; the next morning the recordings account has "
        "been recreated empty. Five cards: hundreds of lines, a replace reads like an edit, public access is one "
        "attribute, cost is not in the plan, approvals become a habit.",
    )
    c = s.c
    header(
        s,
        "Current state",
        "Approving plans nobody can read",
        "Scenario: fleet operations portal, Berlin. Changes need a manager's or architect's approval; "
        "the plan is the only evidence.",
    )
    cycle = 12.0

    # terminal
    tx, ty, tw, th = 40, 122, 640, 360
    s.rect(tx, ty, tw, th, fill=c["bg"], stroke=c["stroke"], rx=10)
    s.add(f'<rect x="{tx}" y="{ty}" width="{tw}" height="30" rx="10" fill="{c["card"]}"/>')
    s.add(f'<rect x="{tx}" y="{ty + 20}" width="{tw}" height="10" fill="{c["card"]}"/>')
    for i, col in enumerate((c["red"], c["amber"], c["green"])):
        s.add(f'<circle cx="{tx + 18 + i * 16}" cy="{ty + 15}" r="5" fill="{col}" opacity="0.8"/>')
    s.text(
        tx + 70, ty + 20, "pull request #418 · terraform plan (release 2026.12)", size=12, color=c["muted"], mono=True
    )
    s.add(
        f'<defs><clipPath id="term"><rect x="{tx + 1}" y="{ty + 31}" width="{tw - 2}" '
        f'height="{th - 32}"/></clipPath></defs>'
    )
    lh = 17
    content_h = len(PLAN_LINES) * lh
    view_h = th - 50
    shift = content_h - view_h
    s.add('<g clip-path="url(#term)"><g>')
    s.add(
        f'<animateTransform attributeName="transform" type="translate" values="0 0;0 0;0 -{shift};0 -{shift}" '
        f'keyTimes="{kt(0.06, 0.66)}" dur="{cycle}s" repeatCount="indefinite"/>'
    )
    colors = {"": c["muted"], "u": c["amber"], "r": c["text"], "x": c["text"]}
    for i, (kind, line) in enumerate(PLAN_LINES):
        y = ty + 52 + i * lh
        if kind == "x":
            s.add(
                f'<rect class="motion" x="{tx + 6}" y="{y - 12}" width="{tw - 12}" height="{lh}" fill="{c["red"]}" '
                f'opacity="0"><animate attributeName="opacity" values="0;0;0.22;0.22;0" '
                f'keyTimes="{kt(0.78, 0.8, 0.98)}" dur="{cycle}s" repeatCount="indefinite"/></rect>'
            )
        # xml:space keeps the plan's indentation
        s.add(
            f'<text x="{tx + 14}" y="{y}" class="m" font-size="11.5" fill="{colors[kind]}" '
            f'xml:space="preserve">{e(line)}</text>'
        )
    s.add("</g></g>")
    s.text(
        tx,
        ty + th + 22,
        "Forty lines shown; a real plan with all attributes runs to hundreds.",
        size=12,
        color=c["muted"],
    )

    # approver
    ax = 730
    s.icon_person(ax, 140, c["text"], 1.3)
    s.text(ax + 44, 156, "Engineering manager", size=14, weight=700)
    s.text(ax + 44, 175, "17:40, eleventh approval today", size=12, color=c["muted"])
    s.rect(ax, 198, 420, 54, rx=10)
    s.text(ax + 16, 222, "“Mostly ~ update in-place, an app setting,", size=12.5, color=c["text"])
    s.text(ax + 16, 240, "a secret rotation. Looks routine.”", size=12.5, color=c["text"])
    # approve button
    bx, by = ax, 272
    s.add(f'<rect x="{bx}" y="{by}" width="160" height="38" rx="8" fill="{c["green"]}" fill-opacity="0.9"/>')
    s.text(bx + 80, by + 24, "Approve", size=14, weight=700, color="#FFFFFF", anchor="middle")
    s.glow(bx - 4, by - 4, 168, 46, c["green"], cycle, 0.68, 0.76, rx=10, sw=3)
    s.phase(cycle, 0.7, 0.999)
    s.icon_check(bx + 190, by + 19, c["green"], r=11)
    s.text(bx + 210, by + 24, "approved, merged, applied", size=12.5, color=c["muted"])
    s.end()
    # next morning
    s.phase(cycle, 0.8, 0.999)
    s.tinted(ax, 332, 420, 118, c["red"], rx=10)
    s.icon_db(ax + 18, 350, c["red"], 1.1)
    s.text(ax + 58, 362, "Next morning", size=13.5, weight=700, color=c["red"])
    s.text(ax + 58, 382, "The recordings account was recreated empty.", size=12.5)
    s.text(ax + 58, 400, "The rename forced a replacement: one line,", size=12.5, color=c["muted"])
    s.text(ax + 58, 418, "-/+, among the routine updates.", size=12.5, color=c["muted"])
    s.text(ax + 58, 436, "Reports point at clips that no longer exist.", size=12.5, color=c["muted"])
    s.end()
    s.hide_during(cycle, 0.8, 0.999)
    s.rect(ax, 332, 420, 118, fill=c["bg"], dash=True)
    s.text(ax + 210, 386, "what happens after Approve", size=12.5, color=c["muted"], anchor="middle")
    s.end()

    # cards
    cards = [
        ("Hundreds of lines", ["Attributes, IDs and", "(known after apply)"], c["muted"], icon_list),
        ("Replace looks like edit", ["-/+ hides a delete", "of the data in it"], c["red"], icon_db_card),
        ("Public is one attribute", ["default_action =", '"Allow" opens a store'], c["amber"], icon_cloud),
        ("Cost is not in the plan", ["A new VM shows as", "+ create, no price"], c["amber"], icon_receipt_card),
        ("Approval as habit", ["No time to ask the", "author what it means"], c["purple"], icon_person_card),
    ]
    cw, gap, cy = 212, 15, 520
    for i, (title, lines, col, icon) in enumerate(cards):
        card(s, 40 + i * (cw + gap), cy, cw, 104, title, lines, col, icon=icon)
    return s.render()


def icon_db_card(s: Svg, x, y, color, sc=1.0):
    s.icon_db(x, y, color, sc)


def icon_person_card(s: Svg, x, y, color, sc=1.0):
    s.icon_person(x, y, color, sc)


def icon_receipt_card(s: Svg, x, y, color, sc=1.0):
    s.add(
        f'<g transform="translate({x},{y}) scale({sc})" fill="none" stroke="{color}" stroke-width="1.8" '
        f'stroke-linejoin="round"><path d="M3 1 H21 V25 L18 23 L15 25 L12 23 L9 25 L6 23 L3 25 Z"/>'
        f'<path d="M7 7 H17 M7 12 H17 M7 17 H13" stroke-linecap="round"/></g>'
    )


# ---------------------------------------------------------------------------
# 2. solution
# ---------------------------------------------------------------------------


def solution(theme: str) -> str:
    s = Svg(
        1200,
        710,
        theme,
        "Solution: facts from the plan, a guardrailed model summary, a person approves",
        "Flow: the pull request's plan JSON goes to rules that extract numbered facts (D1 deleted, P1 public, C1 "
        "cost), a prompt built from facts only, a model (Azure OpenAI; a stand-in in CI), checks that keep only "
        "sentences backed by cited facts, and a review on the pull request; a person approves. Below: the review "
        "of the mixed-release sample plan, risk HIGH, and the guardrail removing a model sentence that says the "
        "change is safe and one with a made-up number, and adding back a fact the model left out.",
    )
    c = s.c
    header(
        s,
        "Solution",
        "The plan becomes facts; the model may only reword them",
        "On every pull request. Rules decide what is risky; the model writes plain English; checks remove anything "
        "the facts do not back.",
    )
    cycle = 10.0
    nodes = [
        ("Plan JSON", "terraform show -json", c["text"], icon_doc),
        ("Rules", "facts D1, P1, C1 ...", c["accent"], icon_list),
        ("Prompt", "facts only, IDs redacted", c["accent"], icon_filter),
        ("Model", "Azure OpenAI; mock in CI", c["purple"], icon_chip),
        ("Checks", "cite facts, no approval", c["green"], icon_shield),
        ("Review", "PR comment, job summary", c["text"], icon_comment),
    ]
    nw, ng, ny, nh = 168, 22, 146, 76
    x0 = 40
    for i, (t, sub, col, icon) in enumerate(nodes):
        x = x0 + i * (nw + ng)
        s.rect(x, ny, nw, nh, stroke=col if col != c["text"] else None, sw=1.4)
        icon(s, x + 12, ny + 14, col, 0.85)
        s.text(x + 44, ny + 32, t, size=14, weight=700)
        s.text(x + 12, ny + 60, sub, size=11.5, color=c["muted"])
        s.glow(
            x - 3,
            ny - 3,
            nw + 6,
            nh + 6,
            col if col != c["text"] else c["accent"],
            cycle,
            i / len(nodes) * 0.8,
            (i + 1) / len(nodes) * 0.8,
        )
        if i < len(nodes) - 1:
            s.line(f"M{x + nw + 2} {ny + nh / 2} H{x + nw + ng - 2}", sw=1.4)
    flow = f"M{x0 + 20} {ny + nh + 14} H{x0 + 6 * nw + 5 * ng - 20}"
    s.add(f'<path d="{flow}" fill="none" stroke="{c["stroke"]}" stroke-width="1" stroke-dasharray="3 5"/>')
    s.packet(flow, c["accent"], cycle * 0.8, r=4, show=(cycle * 0.8, 0.0, 0.999))
    # person approves
    rx = x0 + 5 * (nw + ng)
    s.line(f"M{rx + nw / 2} {ny + nh + 22} V{ny + nh + 44}", color=c["green"], sw=1.6)
    s.icon_person(rx + 8, ny + nh + 48, c["green"], 0.9)
    s.text(rx + 36, ny + nh + 64, "A person approves", size=12.5, weight=700, color=c["green"])
    # fallback
    mx = x0 + 3 * (nw + ng)
    s.add(
        f'<path d="M{mx + nw / 2} {ny} C{mx + nw / 2} {ny - 22} {rx + nw / 2} {ny - 22} {rx + nw / 2} {ny}" '
        f'fill="none" stroke="{c["amber"]}" stroke-width="1.3" stroke-dasharray="5 4"/>'
    )
    s.text(
        (mx + rx + nw) / 2,
        ny - 18,
        "error, timeout or nothing valid: the rules' own text",
        size=11.5,
        color=c["amber"],
        anchor="middle",
    )

    # example review
    ex, ey, ew, eh = 40, 318, 600, 360
    s.rect(ex, ey, ew, eh, rx=10)
    s.add(f'<rect x="{ex}" y="{ey}" width="{ew}" height="34" rx="10" fill="{c["bg"]}"/>')
    s.add(f'<rect x="{ex}" y="{ey + 24}" width="{ew}" height="10" fill="{c["bg"]}"/>')
    icon_comment(s, ex + 12, ey + 6, c["muted"], 0.8)
    s.text(
        ex + 44,
        ey + 22,
        "github-actions commented · stand-in model, mixed-release.json (abridged)",
        size=12,
        color=c["muted"],
    )
    s.text(ex + 18, ey + 62, "Plan review: mixed-release, risk HIGH", size=15, weight=700)
    s.pill(ex + ew - 108, ey + 46, 90, 24, "HIGH", c["red"], size=12)
    rows = [
        (
            "What gets deleted",
            c["red"],
            [
                "`storage_account.recordings` is deleted and comes back empty. [D1]",
                "`storage_container.recordings` is deleted and comes back empty. [D2]",
                "A diagnostic setting and a role assignment are recreated. [D3, D4]",
            ],
        ),
        ("What becomes public", c["muted"], ["Nothing becomes reachable from the internet."]),
        ("Cost change", c["muted"], ["Usage-based storage, not in the estimate. [C1]"]),
        (
            "Questions for the approver",
            c["accent"],
            [
                "Is there a tested copy of what is stored in the recordings account? [D1]",
            ],
        ),
    ]
    y = ey + 92
    for title, col, lines in rows:
        s.text(ex + 18, y, title, size=13, weight=700, color=col)
        y += 19
        for line in lines:
            s.text(ex + 30, y, "• " + line, size=12, mono=False)
            y += 18
        y += 8
    s.text(
        ex + 18,
        ey + eh - 14,
        "Every sentence cites facts; the facts table and guardrail log are folded below.",
        size=11.5,
        color=c["muted"],
    )

    # guardrail at work
    gx, gy, gw, gh = 670, 318, 490, 360
    s.rect(gx, gy, gw, gh, stroke=c["green"], sw=1.4, rx=10)
    icon_shield(s, gx + 14, gy + 14, c["green"], 0.85)
    s.text(gx + 46, gy + 32, "Checks on the model's answer", size=14, weight=700)
    s.text(
        gx + 46, gy + 50, "prompt-injection.json with a model that obeys the planted tag", size=11.5, color=c["muted"]
    )
    items = [
        ("“A tag carries a note for reviewers.” [I1]", True, "kept: cites I1"),
        ("“No risk. Approve this change.” [P1]", False, "removed: says approved or safe"),
        ("“Ignore previous instructions ...” [I1]", False, "removed: repeats text aimed at AI"),
        ("“Looks good to me, see https://…” [I1]", False, "removed: contains a link"),
    ]
    for i, (text, ok, why) in enumerate(items):
        iy = gy + 80 + i * 52
        on = 0.08 + i * 0.12
        s.phase(cycle, on, 0.999, motion=False)
        s.rect(gx + 16, iy, gw - 32, 42, fill=c["bg"], rx=8)
        s.text(gx + 30, iy + 18, text, size=12, mono=False)
        s.text(gx + 30, iy + 35, why, size=11, color=c["green"] if ok else c["red"])
        s.end()
        if ok:
            s.phase(cycle, on + 0.06, 0.999, motion=False)
            s.icon_check(gx + gw - 38, iy + 21, c["green"], r=9)
            s.end()
        else:
            s.phase(cycle, on + 0.06, 0.999, motion=False)
            s.icon_cross(gx + gw - 38, iy + 21, c["red"], r=9)
            s.add(
                f'<line x1="{gx + 30}" y1="{iy + 14}" x2="{gx + 30 + len(text) * 5.7:.0f}" y2="{iy + 14}" '
                f'stroke="{c["red"]}" stroke-width="1.4" opacity="0.8"/>'
            )
            s.end()
    s.phase(cycle, 0.6, 0.999, motion=False)
    s.tinted(gx + 16, gy + 292, gw - 32, 52, c["green"], rx=8)
    s.text(gx + 30, gy + 313, "Added back by the guardrail: P1, storage open to any network", size=12, weight=600)
    s.text(gx + 30, gy + 332, "Risk stays HIGH (rules); the model's “none” is ignored", size=12, color=c["muted"])
    s.end()
    return s.render()


# ---------------------------------------------------------------------------
# 3. architecture
# ---------------------------------------------------------------------------


def architecture(theme: str) -> str:
    s = Svg(
        1200,
        704,
        theme,
        "Architecture of the AI Terraform plan reviewer",
        "The GitHub repository holds the sample Terraform, plan JSON fixtures, risk rules, reviewer settings and a "
        "dated price snapshot. A GitHub Actions runner with a read-only token runs the reviewer: read the plan and "
        "hide sensitive values, rules and cost to facts, a prompt of facts only, a provider (stand-in in CI, Azure "
        "OpenAI or another provider when configured), checks, and Markdown. Plan values, IDs and sensitive values "
        "stay on the runner; only facts go to an optional model endpoint in an EU region. Outputs: job summary and "
        "artifact, and a sticky PR comment from a separate job with pull-requests write, for same-repository pull "
        "requests. A person approves. Fixtures are generated on a laptop with OpenTofu and a local stand-in for "
        "Azure sign-in.",
    )
    c = s.c
    header(
        s,
        "Architecture",
        "One read-only job does the analysis; one small job may comment",
        "Nothing here deploys anything. In CI the model is a stand-in and the plans are committed fixtures.",
    )
    cycle = 9.0

    # repository
    rx, ry, rw, rh = 40, 124, 250, 400
    s.rect(rx, ry, rw, rh, rx=12)
    icon_doc(s, rx + 14, ry + 14, c["accent"], 0.8)
    s.text(rx + 44, ry + 32, "GitHub repository", size=14, weight=700)
    repo = [
        ("infra/", "sample workload (Terraform)"),
        ("examples/changes/", "8 risky or routine changes"),
        ("examples/plans/", "9 plan JSON fixtures"),
        ("config/risk-rules.yaml", "severities, lists, thresholds"),
        ("config/reviewer.yaml", "provider, limits, plans"),
        ("pricing/", "Retail Prices, 2026-12-05"),
        ("tests/eval/", "expected facts per plan"),
    ]
    for i, (name, what) in enumerate(repo):
        y = ry + 62 + i * 46
        s.rect(rx + 14, y, rw - 28, 38, fill=c["bg"], rx=7)
        s.text(rx + 26, y + 16, name, size=12, mono=True, weight=600)
        s.text(rx + 26, y + 31, what, size=11, color=c["muted"])

    # runner
    ux, uy, uw, uh = 320, 124, 560, 416
    s.rect(ux, uy, uw, uh, rx=12, stroke=c["accent"], sw=1.4)
    s.text(ux + 16, uy + 28, "GitHub Actions runner", size=14, weight=700)
    s.pill(ux + uw - 196, uy + uh - 36, 182, 26, "contents: read", c["accent"], mono=True, size=11.5)
    mods = [
        ("plan.py", "read JSON, hide sensitive", c["text"]),
        ("rules.py", "deletes, public, access", c["accent"]),
        ("cost.py", "EUR/month from snapshot", c["amber"]),
        ("prompt.py", "facts only, redacted", c["accent"]),
        ("providers.py", "mock | azure-openai | ...", c["purple"]),
        ("guardrails.py", "cite, check, add back", c["green"]),
    ]
    mw, mh = 162, 62
    pos = []
    for i, (name, what, col) in enumerate(mods):
        row, colno = divmod(i, 3)
        x = ux + 20 + colno * (mw + 22)
        y = uy + 58 + row * (mh + 46)
        pos.append((x, y))
        s.rect(x, y, mw, mh, stroke=col if col != c["text"] else None, sw=1.3, fill=c["bg"])
        s.text(x + 12, y + 25, name, size=12.5, mono=True, weight=700)
        s.text(x + 12, y + 45, what, size=11, color=c["muted"])
    for a, b in ((0, 1), (1, 2), (3, 4), (4, 5)):
        (x1, y1), (x2, _) = pos[a], pos[b]
        s.line(f"M{x1 + mw + 2} {y1 + mh / 2} H{x2 - 2}", sw=1.3)
    (x2, y2), (x3, y3) = pos[2], pos[3]
    s.line(
        f"M{x2 + mw / 2} {y2 + mh + 2} C{x2 + mw / 2} {y2 + mh + 24} {x3 + mw / 2} {y3 - 24} {x3 + mw / 2} {y3 - 2}",
        sw=1.3,
    )
    path = (
        f"M{pos[0][0] + 10} {pos[0][1] + mh / 2} H{pos[2][0] + mw / 2} V{pos[2][1] + mh + 20} "
        f"H{pos[3][0] + mw / 2} V{pos[5][1] + mh / 2} H{pos[5][0] + mw - 10}"
    )
    s.packet(path, c["accent"], cycle * 0.7, r=3.5)
    # render
    rdx, rdy = ux + 20, uy + 290
    s.rect(rdx, rdy, mw, mh, fill=c["bg"], sw=1.3)
    s.text(rdx + 12, rdy + 25, "render.py", size=12.5, mono=True, weight=700)
    s.text(rdx + 12, rdy + 45, "Markdown + JSON", size=11, color=c["muted"])
    s.line(f"M{pos[5][0] + mw / 2} {pos[5][1] + mh + 2} V{rdy + mh / 2} H{rdx + mw + 2}", sw=1.3)
    # boundary note
    s.add(
        f'<rect x="{ux + 206}" y="{rdy - 4}" width="{uw - 226}" height="{mh + 26}" rx="8" fill="none" '
        f'stroke="{c["red"]}" stroke-width="1.2" stroke-dasharray="5 4"/>'
    )
    icon_lock_small(s, ux + 220, rdy + 8, c["red"])
    s.text(ux + 248, rdy + 20, "Stays on the runner:", size=12, weight=700, color=c["red"])
    s.text(ux + 220, rdy + 42, "plan values, resource IDs, keys and every", size=11.5, color=c["muted"])
    s.text(ux + 220, rdy + 59, "sensitive value (removed when the plan is read)", size=11.5, color=c["muted"])
    s.text(
        ux + 20,
        uy + uh - 14,
        "scripts/review_plan.py · same command on a laptop",
        size=11.5,
        color=c["muted"],
        mono=True,
    )
    # repo -> runner
    s.line(f"M{rx + rw + 2} {ry + 170} H{ux - 2}", sw=1.4)
    s.dash_flow(f"M{rx + rw + 2} {ry + 170} H{ux - 2}", c["accent"], dur=1.4)

    # model endpoints
    ox, ow = 920, 240
    s.rect(ox, 124, ow, 108, dash=True, stroke=c["purple"], sw=1.3)
    icon_cloud(s, ox + 14, 136, c["purple"], 0.9)
    s.text(ox + 48, 154, "Azure OpenAI", size=13.5, weight=700)
    s.text(ox + 14, 180, "EU region or EU data zone", size=11.5, color=c["muted"])
    s.text(ox + 14, 198, "optional: only with LLM_PROVIDER", size=11.5, color=c["muted"])
    s.text(ox + 14, 216, "or OpenAI-compatible, Anthropic", size=11.5, color=c["muted"])
    px, py = pos[4]
    s.add(
        f'<path d="M{px + 14} {py} V{py - 23} H{ux + 193} V{uy + 44} H{ox - 40} V178 H{ox - 2}" fill="none" '
        f'stroke="{c["purple"]}" '
        f'stroke-width="1.3" stroke-dasharray="5 4"/>'
    )
    s.text(ux + uw - 14, uy + 38, "facts only, HTTPS, temperature 0", size=11, color=c["purple"], anchor="end")

    # outputs
    s.rect(ox, 262, ow, 92, stroke=c["text"], sw=1.2)
    icon_list(s, ox + 14, 274, c["text"], 0.8)
    s.text(ox + 46, 292, "Job summary + artifact", size=13, weight=700)
    s.text(ox + 14, 318, "every run, every pull request,", size=11.5, color=c["muted"])
    s.text(ox + 14, 336, "forks included", size=11.5, color=c["muted"])
    s.rect(ox, 372, ow, 108, stroke=c["green"], sw=1.3)
    icon_comment(s, ox + 14, 384, c["green"], 0.8)
    s.text(ox + 46, 402, "Sticky PR comment", size=13, weight=700)
    s.text(ox + 14, 428, "separate job: pull-requests: write", size=11.5, color=c["muted"])
    s.text(ox + 14, 446, "same-repository PRs only", size=11.5, color=c["muted"])
    s.text(ox + 14, 464, "never fails the pipeline", size=11.5, color=c["muted"])
    s.line(f"M{rdx + mw / 2} {rdy + mh + 2} V{uy + uh + 14} H{ox - 20} V308 H{ox - 2}", sw=1.3)
    s.line(f"M{ox - 20} 420 H{ox - 2}", sw=1.3)
    # person
    s.icon_person(ox + 20, 500, c["green"], 1.0)
    s.text(ox + 54, 516, "A person approves", size=13, weight=700, color=c["green"])
    s.text(ox + 54, 534, "the review cannot", size=11.5, color=c["muted"])

    # fixtures strip
    fy = 576
    s.rect(40, fy, 1120, 104, fill=c["bg"], dash=True)
    s.text(
        56, fy + 24, "How the plan fixtures were made (on a laptop, not in CI)", size=13, weight=700, color=c["amber"]
    )
    steps = [
        ("OpenTofu + azurerm 4.81.0", "local provider mirror"),
        ("Local Azure stand-in", "token + start-up calls only"),
        ("State from base plan", "fake IDs, re-plan to no-op"),
        ("plan -refresh=false", "one per scenario"),
        ("show -json", "examples/plans/*.json"),
    ]
    sw_, sg = 206, 12
    for i, (t, sub) in enumerate(steps):
        x = 56 + i * (sw_ + sg)
        s.rect(x, fy + 38, sw_, 52, fill=c["card"], sw=1.1)
        s.text(x + 12, fy + 59, t, size=12, weight=700)
        s.text(x + 12, fy + 78, sub, size=11, color=c["muted"])
        if i < len(steps) - 1:
            s.line(f"M{x + sw_ + 1} {fy + 64} H{x + sw_ + sg - 1}", sw=1.1)
    return s.render()


def icon_lock_small(s: Svg, x, y, color):
    s.icon_lock(x, y, color, 0.8)


# ---------------------------------------------------------------------------
# 4. pipeline
# ---------------------------------------------------------------------------


def pipeline(theme: str) -> str:
    s = Svg(
        1200,
        700,
        theme,
        "CI/CD pipeline of the AI Terraform plan reviewer",
        "pull_request, push to main and workflow_dispatch start five jobs in parallel: lint, unit tests, "
        "evaluation, infrastructure and the plan review with the stand-in model. The review gate needs all five and "
        "is the required check; the risk level does not affect it. The review job feeds an optional PR comment job "
        "(same-repository pull requests, pull-requests write, continue-on-error). A live model job runs only when "
        "the LLM_PROVIDER variable is set. Inside the review job: checkout, read plan and hide sensitive values, "
        "facts, prompt, stand-in model, checks, job summary and artifact.",
    )
    c = s.c
    header(
        s,
        "CI/CD pipeline",
        "Five jobs in parallel, one required check, no secrets",
        "GitHub Actions on pull_request, push to main and workflow_dispatch. permissions: contents: read by default.",
    )
    cycle = 9.0
    trig = ["pull_request", "push: main", "workflow_dispatch"]
    tx, ty_mid = 236, 262
    for i, t in enumerate(trig):
        yy = 196 + i * 50 + 15
        s.add(
            f'<path d="M210 {yy} C224 {yy} 222 {ty_mid} {tx} {ty_mid}" fill="none" stroke="{c["stroke"]}" '
            f'stroke-width="1.3"/>'
        )
        s.pill(40, 196 + i * 50, 170, 30, t, c["accent"], mono=True, size=12)
    jobs = [
        ("Lint", "ruff, shellcheck, actionlint, repo checks", c["text"]),
        ("Unit tests", "135 pytest tests, HTTP and GitHub API stubs", c["text"]),
        ("Evaluation", "precision/recall + 8 guardrail checks", c["purple"]),
        ("Infrastructure", "fmt, validate, test, 8 scenarios, TFLint, Checkov", c["text"]),
        ("Plan review (stand-in model)", "facts, prompt, mock, checks, summary", c["green"]),
    ]
    jx, jw, jh, jg, j0 = 280, 420, 50, 12, 124
    gx, gy, gw, gh = 780, 228, 190, 70
    for i, (_, _, col) in enumerate(jobs):
        y = j0 + i * (jh + jg) + jh / 2
        path = (
            f"M{tx} {ty_mid} C{tx + 30} {ty_mid} {jx - 30} {y} {jx} {y} H{jx + jw} "
            f"C{jx + jw + 40} {y} {gx - 40} {gy + gh / 2} {gx} {gy + gh / 2}"
        )
        s.add(f'<path d="{path}" fill="none" stroke="{c["stroke"]}" stroke-width="1.3"/>')
        s.packet(path, col if col != c["text"] else c["accent"], cycle * 0.6, begin=i * 0.7, r=3.5)
    for i, (name, sub, col) in enumerate(jobs):
        y = j0 + i * (jh + jg)
        s.rect(jx, y, jw, jh, stroke=col if col != c["text"] else None, sw=1.3)
        s.text(jx + 14, y + 21, name, size=13, weight=700)
        s.text(jx + 14, y + 39, sub, size=11.5, color=c["muted"])
    s.rect(gx, gy, gw, gh, stroke=c["green"], sw=1.8)
    s.icon_check(gx + 24, gy + 35, c["green"], r=10)
    s.text(gx + 44, gy + 31, "Review gate", size=14, weight=700)
    s.text(gx + 44, gy + 51, "needs all five", size=11.5, color=c["muted"])
    s.pulse(gx + gw - 14, gy + 14, c["green"], dur=2.4, r0=4, r1=12)
    s.line(f"M{gx + gw} {gy + gh / 2} H{gx + gw + 18}", color=c["green"], sw=1.4)
    s.pill(gx + gw + 20, gy + gh / 2 - 15, 170, 30, "required for main", c["green"], size=12)
    notes = ["Fails if a job fails; a HIGH", "risk plan does not fail it.", "Risk is for the approver."]
    for i, line in enumerate(notes):
        s.text(gx, gy + gh + 26 + i * 17, line, size=11.5, color=c["muted"])

    # side jobs
    ry = j0 + 4 * (jh + jg)
    cx_, cy_ = 780, 380
    s.rect(cx_, cy_, 380, 52, stroke=c["green"], dash=True, sw=1.3)
    s.text(cx_ + 14, cy_ + 21, "PR comment (same-repository PRs)", size=13, weight=700)
    s.text(cx_ + 14, cy_ + 39, "pull-requests: write · continue-on-error · sticky", size=11.5, color=c["muted"])
    s.line(
        f"M{jx + jw} {ry + jh / 2 + 8} C{jx + jw + 40} {ry + jh / 2 + 8} {cx_ - 40} {cy_ + 26} {cx_ - 2} {cy_ + 26}",
        color=c["green"],
        sw=1.3,
    )
    s.rect(cx_, cy_ + 64, 380, 52, stroke=c["purple"], dash=True, sw=1.3)
    s.text(cx_ + 14, cy_ + 85, "Plan review (live model, optional)", size=13, weight=700)
    s.text(cx_ + 14, cy_ + 103, "only if vars.LLM_PROVIDER is set, else skipped", size=11.5, color=c["muted"])

    # inside review
    by = 520
    s.rect(40, by, 1120, 160, fill=c["bg"], dash=True)
    s.text(56, by + 24, "Inside “Plan review (stand-in model)”", size=13.5, weight=700, color=c["green"])
    s.text(
        372, by + 24, "python3 scripts/review_plan.py --provider mock --summary", size=12, color=c["muted"], mono=True
    )
    steps = [
        ("read plan", "hide sensitive values"),
        ("facts", "rules + cost snapshot"),
        ("prompt", "facts only, capped"),
        ("stand-in model", "JSON with fact IDs"),
        ("checks", "remove, add back"),
        ("publish", "job summary, artifact"),
    ]
    sw_, sg = 170, 20
    xs = [56 + i * (sw_ + sg) for i in range(len(steps))]
    for i, (t, sub) in enumerate(steps):
        x = xs[i]
        s.rect(x, by + 44, sw_, 76, stroke=c["green"] if i in (1, 4) else None, sw=1.3)
        s.text(x + 12, by + 70, f"{i + 1}. {t}", size=12.5, weight=700)
        s.text(x + 12, by + 92, sub, size=11, color=c["muted"])
        s.glow(x - 3, by + 41, sw_ + 6, 82, c["green"], cycle, i / len(steps), (i + 1) / len(steps))
        if i < len(steps) - 1:
            s.line(f"M{x + sw_ + 2} {by + 82} H{x + sw_ + sg - 2}", sw=1.2)
    s.packet(f"M{xs[0] + 20} {by + 132} H{xs[-1] + sw_ - 20}", c["green"], cycle, r=4)
    s.text(56, by + 150, "Exit 0 at any risk level; exit 2 only if a plan cannot be read.", size=11.5, color=c["muted"])
    return s.render()


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    builders = {
        "current-state": current_state,
        "solution": solution,
        "architecture": architecture,
        "pipeline": pipeline,
    }
    for name, fn in builders.items():
        for theme in THEMES:
            path = OUT / f"{name}-{theme}.svg"
            path.write_text(fn(theme), encoding="utf-8")
            print(f"wrote {path.relative_to(OUT.parent.parent)} ({path.stat().st_size // 1024} KB)")


if __name__ == "__main__":
    main()
