"""Every colour and the typeface the window uses, in light and dark.

The stylesheet (style.py) and everything painted by hand (timeline, clip list,
icons) read from here, so a colour is changed in exactly one place. Colours of
things that belong to the *video* (captions, the pretend Shorts buttons) are
not here: those must match the export, not the window.
"""

from __future__ import annotations

import re
from copy import deepcopy
from dataclasses import dataclass, replace

from PySide6.QtGui import QColor, QFont, QFontDatabase

from .constants import ROOT

FONT_FOLDER = ROOT / "assets" / "fonts"
PREFERRED_FONT = "Montserrat"
FALLBACK_FONT = "Segoe UI"


@dataclass(frozen=True)
class Palette:
    """The starting colours of one look. Luke's own changes go on top."""

    bg: str  # the window
    well: str  # fields
    line: str  # hairlines between areas
    ink: str
    soft: str  # secondary words
    main: str  # filled buttons
    on_main: str
    action: str  # the one thing to press next
    on_action: str
    warn: str  # must be readable as small words on bg
    selection: str
    track: str  # the unfilled part of a slider
    link: str  # buttons that are only words or an outline
    slide: str  # sliders and switches
    chosen: str  # the chosen clip in the list
    on_chosen: str
    lane: str  # empty timeline rows
    tab: str  # under the open tab
    handle: str  # the corners that resize words on the preview
    waves: tuple[str, ...]  # one colour, or several taking turns
    # Timeline blocks, the same in both looks so a colour always means one thing.
    knob: str = "#FFFFFF"
    edge: str = "#AECEB3"  # Start here, End here and the clip's two ends
    on_edge: str = "#161616"
    video: str = "#406A69"
    sound: str = "#F48973"
    emoji: str = "#AECEB3"
    visual: str = "#D9C27A"
    narrator: str = "#F0F3E6"
    clip_ink: str = "#161616"
    playhead: str = "#E84C34"
    cut: str = "#E84C34"
    video_waves: bool = False  # the clip on the timeline is painted with waves


PALETTES = {
    "light": Palette(
        bg="#F0F3E6", well="#E3E8D8", line="#CDD4C2", ink="#222222", soft="#5B625A",
        main="#406A69", on_main="#FFFFFF", action="#E84C34", on_action="#FFFFFF",
        warn="#C0341E", selection="#CFE0D0", track="#C3CBB8", link="#406A69",
        slide="#406A69", chosen="#406A69", on_chosen="#FFFFFF", lane="#E3E8D8",
        tab="#E84C34", handle="#E84C34", waves=("#E84C34",),
    ),
    "dark": Palette(
        bg="#000000", well="#191919", line="#333333", ink="#F0F3E6", soft="#A3A89C",
        main="#F0F3E6", on_main="#000000", action="#FF0040", on_action="#FFFFFF",
        warn="#FF5C84", selection="#2B2B2B", track="#454545", link="#F0F3E6",
        slide="#F0F3E6", chosen="#F0F3E6", on_chosen="#000000", lane="#191919",
        tab="#FF0040", handle="#FF0040", waves=("#FF0040",),
        edge="#F0F3E6", on_edge="#000000", video="#000000", playhead="#FFFFFF",
        cut="#FF0040", video_waves=True,
    ),
}
DEFAULT_LOOK = "dark"
MOST_WAVES = 6

_look = DEFAULT_LOOK
_family: str | None = None
_changes: dict[str, dict] = {}  # look -> {colour name: "#RRGGBB", "waves": [...]}
_colors = PALETTES[_look]


def set_look(name: str) -> str:
    global _look
    _look = name if name in PALETTES else DEFAULT_LOOK
    _mix()
    return _look


def look() -> str:
    return _look


def colors() -> Palette:
    return _colors


def _mix() -> None:
    global _colors
    changed = dict(_changes.get(_look, {}))
    if "waves" in changed:
        changed["waves"] = tuple(changed["waves"])
    _colors = replace(PALETTES[_look], **changed)


def changes() -> dict[str, dict]:
    """Every colour that differs from the starting ones, for saving."""
    return deepcopy(_changes)


def set_changes(saved) -> None:
    """Take saved colours, leaving out anything that isn't a real colour."""
    global _changes
    _changes = {}
    for name, picked in saved.items() if isinstance(saved, dict) else ():
        if name in PALETTES and isinstance(picked, dict):
            good = {key: value for key, value in picked.items() if _is_color(key, value)}
            if good:
                _changes[name] = deepcopy(good)
    _mix()


def _is_color(name: str, value) -> bool:
    if name == "waves":
        return (
            isinstance(value, (list, tuple))
            and 1 <= len(value) <= MOST_WAVES
            and all(_is_hex(one) for one in value)
        )
    return isinstance(getattr(PALETTES[DEFAULT_LOOK], name, None), str) and _is_hex(value)


def _is_hex(value) -> bool:
    return isinstance(value, str) and re.fullmatch(r"#[0-9A-Fa-f]{6}", value) is not None


def change(name: str, value) -> None:
    """Change one colour of the look in use; ``None`` puts it back."""
    mine = _changes.setdefault(_look, {})
    mine.pop(name, None)
    if value is not None:
        value = list(value) if name == "waves" else value
        start = getattr(PALETTES[_look], name)
        if value != (list(start) if name == "waves" else start) and _is_color(name, value):
            mine[name] = value
    if not mine:
        del _changes[_look]
    _mix()


def under_mouse(value: str) -> str:
    """A filled button's colour while the mouse is on it."""
    base = QColor(value)
    toward = 0 if base.lightnessF() > 0.6 else 255
    part = 0.16
    return QColor(
        *(round(c * (1 - part) + toward * part) for c in (base.red(), base.green(), base.blue()))
    ).name().upper()


def color(name: str, alpha: int = 255) -> QColor:
    value = QColor(getattr(colors(), name))
    value.setAlpha(alpha)
    return value


def font_family() -> str:
    """Montserrat when its files are in assets/fonts (or installed), else Segoe UI."""
    global _family
    if _family is None:
        if FONT_FOLDER.is_dir():
            for path in sorted(FONT_FOLDER.glob("Montserrat*.ttf")):
                QFontDatabase.addApplicationFont(str(path))
        installed = PREFERRED_FONT in QFontDatabase.families()
        _family = PREFERRED_FONT if installed else FALLBACK_FONT
    return _family


def font(pixels: int, weight: QFont.Weight = QFont.Weight.Medium) -> QFont:
    value = QFont(font_family())
    value.setPixelSize(pixels)
    value.setWeight(weight)
    return value

