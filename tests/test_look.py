"""The light and dark looks: readable words, no leftover colours, no cut-off text."""

from __future__ import annotations

import os
import re

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PySide6.QtCore import QPoint
from PySide6.QtWidgets import QApplication, QPushButton

from gui_app import theme
from gui_app.main_window import ShortsFactoryWindow
from gui_app.style import stylesheet


@pytest.fixture
def window(monkeypatch):
    app = QApplication.instance() or QApplication([])
    window = ShortsFactoryWindow()
    monkeypatch.setattr(window, "save_editor_asset_plan_state", lambda: None)
    window.show_editor_screen()
    window.show()
    app.processEvents()
    yield window
    window.close()
    window.deleteLater()
    app.processEvents()
    theme.set_look(theme.DEFAULT_LOOK)


def _contrast(first: str, second: str) -> float:
    def light(value: str) -> float:
        parts = [int(value[i : i + 2], 16) / 255 for i in (1, 3, 5)]
        r, g, b = (p / 12.92 if p <= 0.03928 else ((p + 0.055) / 1.055) ** 2.4 for p in parts)
        return 0.2126 * r + 0.7152 * g + 0.0722 * b

    high, low = sorted((light(first), light(second)), reverse=True)
    return (high + 0.05) / (low + 0.05)


@pytest.mark.parametrize("look", theme.PALETTES)
def test_words_are_readable_on_their_background(look):
    colors = theme.PALETTES[look]
    for words, behind in (
        (colors.ink, colors.bg), (colors.ink, colors.well), (colors.ink, colors.selection),
        (colors.soft, colors.bg), (colors.soft, colors.well), (colors.warn, colors.bg),
        (colors.on_main, colors.main), (colors.clip_ink, colors.sound),
        (colors.clip_ink, colors.emoji), (colors.clip_ink, colors.visual),
        (colors.link, colors.bg), (colors.on_edge, colors.edge),
        (colors.on_chosen, colors.chosen), (colors.ink, colors.lane),
    ):
        assert _contrast(words, behind) >= 4.5, (look, words, behind)
    # Large bold words only.
    assert _contrast(colors.on_action, colors.action) >= 3


@pytest.mark.parametrize("look", theme.PALETTES)
def test_the_stylesheet_only_uses_the_look_s_own_colours(look):
    app = QApplication.instance() or QApplication([])  # fonts need one
    assert app
    theme.set_look(look)
    try:
        used = {value.upper() for value in re.findall(r"#[0-9A-Fa-f]{6}\b", stylesheet())}
        assert "$" not in stylesheet()
        # Black shows behind the video itself in either look.
        own = {str(value).upper() for value in vars(theme.PALETTES[look]).values()}
        own |= {theme.under_mouse(value) for value in own if value.startswith("#")}
        assert used <= own | {"#000000"}
    finally:
        theme.set_look(theme.DEFAULT_LOOK)


def test_a_new_install_starts_dark_in_montserrat():
    assert theme.DEFAULT_LOOK == "dark"
    QApplication.instance() or QApplication([])
    assert theme.font_family() == "Montserrat"


def test_the_timeline_waves_repeat_without_a_seam():
    """The right edge of the tile must carry on into its left edge."""
    from gui_app.panels.waves import wave_tile

    QApplication.instance() or QApplication([])
    theme.set_look("dark")
    tile = wave_tile(150, 56, 11).toImage()
    jumps = sum(
        abs(tile.pixelColor(149, y).alpha() - tile.pixelColor(0, y).alpha()) for y in range(56)
    )
    inside = sum(
        abs(tile.pixelColor(75, y).alpha() - tile.pixelColor(76, y).alpha()) for y in range(56)
    )
    assert jumps <= inside * 3 + 600


def test_changing_the_look_changes_the_window_and_is_remembered(window):
    window.change_look("dark")
    assert theme.look() == "dark"
    assert theme.PALETTES["dark"].bg in window.styleSheet() + QApplication.instance().styleSheet()
    window.change_look("light")
    assert theme.look() == "light"


CLIPS = [
    {"id": "sfx", "kind": "SFX", "label": "Whoosh", "asset_filename": "whoosh.wav",
     "start": 3.0, "end": 3.6, "active": True},
    {"id": "emoji", "kind": "EMOJI", "label": "Laugh", "emoji": "laugh",
     "start": 4.0, "end": 5.0, "active": True},
]


def _cut_off_buttons(window) -> list[str]:
    found = []
    for button in window.findChildren(QPushButton):
        if not button.isVisible() or not button.text():
            continue
        corner = button.mapTo(window, QPoint(0, 0))
        words = button.fontMetrics().horizontalAdvance(button.text())
        if button.width() < words or corner.x() < 0 or corner.x() + button.width() > window.width():
            found.append(button.text())
    return found


@pytest.mark.parametrize("size", [(1180, 700), (1366, 728), (1920, 1032)])
def test_no_button_is_cut_off_on_any_screen(window, size):
    app = QApplication.instance()
    window.editor_asset_plan = {"version": 1, "clips": [dict(clip) for clip in CLIPS]}
    window.timeline.set_asset_clips(CLIPS)
    window.resize(*size)
    for mode in ("standard", "recap"):
        window.set_recap_mode(mode)
        for key, tab in window.tool_tabs.buttons.items():
            if tab.isHidden():
                continue
            window.tool_tabs.open(key)
            app.processEvents()
            assert _cut_off_buttons(window) == [], (mode, key)
            page = window.tool_tabs.pages[key]
            bar = getattr(page, "horizontalScrollBar", None)
            assert bar is None or bar().maximum() == 0, (mode, key)
        for kind, clip_id in (("SFX", "sfx"), ("EMOJI", "emoji")):
            window.editor_asset_clip_selected(kind, clip_id)
            app.processEvents()
            assert _cut_off_buttons(window) == [], (mode, kind)
    window.show_opening_screen()
    app.processEvents()
    assert _cut_off_buttons(window) == []
