"""Every colour and the typeface the window uses, in light and dark.

The stylesheet (style.py) and everything painted by hand (timeline, clip list,
icons) read from here, so a colour is changed in exactly one place. Colours of
things that belong to the *video* (captions, the pretend Shorts buttons) are
not here: those must match the export, not the window.
"""

from __future__ import annotations

from dataclasses import dataclass

from PySide6.QtGui import QColor, QFont, QFontDatabase

from .constants import ROOT

FONT_FOLDER = ROOT / "assets" / "fonts"
PREFERRED_FONT = "Montserrat"
FALLBACK_FONT = "Segoe UI"


@dataclass(frozen=True)
class Palette:
    bg: str  # the window
    well: str  # fields and empty timeline rows
    line: str  # hairlines between areas
    ink: str
    soft: str  # secondary words
    main: str  # ordinary buttons, sliders, the chosen clip
    on_main: str
    action: str  # the one thing to press next, the playhead
    on_action: str
    warn: str  # action colour, readable as small words on bg
    selection: str
    track: str  # the unfilled part of a slider
    # Timeline blocks, the same in both looks so a colour always means one thing.
    video: str = "#406A69"
    on_video: str = "#FFFFFF"
    video_edge: str = "#AECEB3"
    sound: str = "#F48973"
    emoji: str = "#AECEB3"
    visual: str = "#D9C27A"
    narrator: str = "#F0F3E6"
    clip_ink: str = "#161616"
    playhead: str = "#E84C34"
    video_waves: bool = False  # the clip on the timeline is painted with waves


PALETTES = {
    "light": Palette(
        bg="#F0F3E6", well="#E3E8D8", line="#CDD4C2", ink="#222222", soft="#5B625A",
        main="#406A69", on_main="#FFFFFF", action="#E84C34", on_action="#FFFFFF",
        warn="#C0341E", selection="#CFE0D0", track="#C3CBB8",
    ),
    "dark": Palette(
        bg="#000000", well="#191919", line="#333333", ink="#F0F3E6", soft="#A3A89C",
        main="#F0F3E6", on_main="#000000", action="#FF0040", on_action="#FFFFFF",
        warn="#FF5C84", selection="#2B2B2B", track="#454545",
        video="#000000", video_edge="#F0F3E6", playhead="#FFFFFF", video_waves=True,
    ),
}
DEFAULT_LOOK = "dark"

_look = DEFAULT_LOOK
_family: str | None = None


def set_look(name: str) -> str:
    global _look
    _look = name if name in PALETTES else DEFAULT_LOOK
    return _look


def look() -> str:
    return _look


def colors() -> Palette:
    return PALETTES[_look]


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

