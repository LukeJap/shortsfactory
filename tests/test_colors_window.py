"""The Colors window: every colour in it does something, is kept, and can go back."""

from __future__ import annotations

import json

import pytest
from PySide6.QtCore import QPoint, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from gui_app import theme
from gui_app.main_window import ShortsFactoryWindow
from gui_app.panels import colors
from gui_app.panels.clips import ClipCard
from gui_app.settings_keys import COLORS

ODD = "#12AB9E"
NAMES = [name for _title, parts in colors.GROUPS for name, _words in parts]
CLIPS = [
    {"id": kind, "kind": kind, "label": kind, "emoji": "x", "start": start, "end": start + 4,
     "active": True}
    for kind, start in (("SFX", 11), ("EMOJI", 12), ("VOICEOVER", 13), ("GRAPHIC", 24))
]


def _window():
    app = QApplication.instance() or QApplication([])
    window = ShortsFactoryWindow()
    window.save_editor_asset_plan_state = lambda: None
    return app, window


@pytest.fixture(scope="module")
def shared():
    app, window = _window()
    window.resize(1600, 900)
    window.show_editor_screen()
    window.show()
    window.show_color_window()
    app.processEvents()
    yield window
    window.close()
    window.deleteLater()
    app.processEvents()


@pytest.fixture
def window(shared):
    """One window for all of these, with its starting colours each time."""
    yield shared
    theme.set_changes({})
    theme.set_look(theme.DEFAULT_LOOK)
    shared.apply_style()
    shared.settings.remove(COLORS)
    shared.color_window._before = []
    shared.color_window.refresh()
    QApplication.instance().processEvents()


def _picture(widget):
    return widget.grab().toImage()


def test_every_colour_in_the_app_has_a_row():
    own = {name for name, value in vars(theme.PALETTES["dark"]).items() if isinstance(value, str)}
    assert sorted(NAMES) == sorted(own)


def test_each_colour_changes_the_app_but_never_the_colors_window(window):
    app = QApplication.instance()
    timeline = window.timeline
    timeline.setRange(0, 60_000)
    timeline.set_selection_range(10_000, 40_000)
    timeline.set_asset_clips(CLIPS)
    timeline.set_motion_ranges([(26_000, 30_000)])
    timeline.set_manual_cut_ranges([(32_000, 34_000)])
    timeline.setValue(20_000)
    window.generate_button.setEnabled(True)
    card = ClipCard()
    card.setProperty("selected", True)
    card.set_clip("A clip", "0:10 to 0:40", "90")
    card.resize(400, 90)
    # Not on screen in this state: a warning, a chosen line, a caption's corners.
    only_in_the_sheet = {"warn", "selection", "handle"}

    def pictures():
        app.processEvents()
        return [_picture(window.centralWidget()), _picture(card)]

    window.tool_tabs.open("pace")  # sliders and switches
    before, panel, dead = pictures(), window.color_window.styleSheet(), []
    for name in NAMES:
        theme.set_changes({"dark": {name: ODD}})
        window.show_colors(True)
        if name in only_in_the_sheet:
            changed = ODD in window.styleSheet()
        else:
            changed = pictures() != before
        if not changed:
            dead.append(name)
    assert dead == []
    assert window.color_window.styleSheet() == panel
    assert ODD not in panel


def test_dragging_in_the_square_changes_the_colour_and_saves_it(window):
    panel = window.color_window
    panel.choose(("action", 0))
    square = panel.square
    QTest.mousePress(square, Qt.MouseButton.LeftButton, pos=QPoint(square.width() // 2, 30))
    during = theme.colors().action
    assert during != theme.PALETTES["dark"].action
    QTest.mouseMove(square, QPoint(square.width() // 2, 90))
    QTest.mouseRelease(square, Qt.MouseButton.LeftButton, pos=QPoint(square.width() // 2, 90))
    chosen = theme.colors().action
    assert chosen != during
    assert chosen in window.styleSheet()
    assert json.loads(window.settings.value(COLORS)) == {"dark": {"action": chosen}}
    panel.undo()  # one whole drag is one step
    assert theme.colors() == theme.PALETTES["dark"]


@pytest.mark.parametrize("name", ["bg", "ink", "knob", "track"])
def test_the_rainbow_bar_works_on_black_grey_and_white(window, name):
    panel = window.color_window
    panel.choose((name, 0))
    bar, seen = panel.bar, set()
    for share in (0.2, 0.5, 0.8):
        QTest.mouseClick(bar, Qt.MouseButton.LeftButton, pos=QPoint(round(bar.width() * share), 5))
        seen.add(getattr(theme.colors(), name))
    assert len(seen) == 3


def test_a_typed_code_works_and_half_a_code_does_nothing(window):
    panel = window.color_window
    panel.choose(("bg", 0))
    panel.code.clear()
    QTest.keyClicks(panel.code, "#1234")
    assert theme.colors().bg == "#000000"
    QTest.keyClicks(panel.code, "ab")
    assert theme.colors().bg == "#1234AB"


def test_colours_are_there_after_closing_and_belong_to_one_look(window):
    app = QApplication.instance()
    theme.change("bg", "#102030")
    theme.change("waves", ["#112233", "#445566"])
    window.show_colors(True)
    window.change_look("light")
    assert theme.colors() == theme.PALETTES["light"]
    window.change_look("dark")
    theme.set_changes({})
    again = _window()[1]
    try:
        assert theme.colors().bg == "#102030"
        assert theme.colors().waves == ("#112233", "#445566")
        assert "#102030" in again.styleSheet()
    finally:
        again.close()
        again.deleteLater()
        app.processEvents()


@pytest.mark.parametrize("saved", ["", "nonsense", "[1]", '{"dark": 3}', '{"dark": {"bg": "red"}}',
                                   '{"dark": {"nope": "#112233", "waves": []}}', '{"pink": {}}'])
def test_a_damaged_save_never_stops_the_app(window, saved):
    window.load_colors(saved)
    assert theme.colors() == theme.PALETTES["dark"]


def test_waves_take_one_colour_or_several(window):
    app = QApplication.instance()
    panel = window.color_window
    for expected in range(2, theme.MOST_WAVES + 1):
        panel.add_wave()
        app.processEvents()
        assert len(theme.colors().waves) == expected
    assert len(set(theme.colors().waves)) == theme.MOST_WAVES
    assert ("waves", theme.MOST_WAVES - 1) in panel._rows
    panel.put_back(("waves", 1))
    app.processEvents()
    assert len(theme.colors().waves) == theme.MOST_WAVES - 1
    panel.reset()
    app.processEvents()
    assert theme.colors() == theme.PALETTES["dark"]
    panel.undo()
    assert len(theme.colors().waves) == theme.MOST_WAVES - 1


def test_several_wave_colours_are_really_painted():
    from gui_app.panels.waves import wave_tile

    QApplication.instance() or QApplication([])
    theme.change("waves", ["#FF0000", "#00FF00", "#0000FF"])
    try:
        tile = wave_tile(150, 56, 11).toImage()
        seen = {tile.pixelColor(x, y).name() for x in range(0, 150, 2) for y in range(56)}
        assert {"#ff0000", "#00ff00", "#0000ff"} <= seen
    finally:
        theme.set_changes({})


def test_put_back_returns_one_colour_and_leaves_the_rest(window):
    theme.change("bg", "#102030")
    theme.change("ink", "#EEEEEE")
    window.color_window.put_back(("bg", 0))
    assert theme.changes() == {"dark": {"ink": "#EEEEEE"}}
