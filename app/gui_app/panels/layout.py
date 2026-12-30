"""Puts the panels together.

    top bar
    clips or recap steps | tabs      | preview
    timeline (full width under both) |
    status strip
"""

from __future__ import annotations

from PySide6.QtWidgets import QStackedWidget, QWidget

from . import (
    clips,
    opening,
    preview,
    recap_steps,
    side_windows,
    status_bar,
    timeline_panel,
    top_bar,
)
from .common import column, line, row
from .tool_tabs import ToolTabs

LIST_WIDTH = 420
LIST_WIDTH_SMALL = 340
SMALL_WINDOW = 1500


def build(win) -> QWidget:
    side_windows.build_details(win)
    win.settings_dialog = side_windows.build_settings(win)
    win.preview_column = preview.build(win)
    win.timeline_area = timeline_panel.build(win)
    bar = top_bar.build(win)

    win.standard_short_mode_frame = clips.build(win)
    win.mode_specific_stack = QStackedWidget()
    win.mode_specific_stack.addWidget(win.standard_short_mode_frame)
    win.mode_specific_stack.addWidget(recap_steps.build(win))
    win.tool_tabs = ToolTabs(win)

    upper = row(win.mode_specific_stack, line(vertical=True), win.tool_tabs, spacing=0)
    upper.setStretch(2, 1)
    editor = QWidget()
    editor.setLayout(column(upper, line(), win.timeline_area))
    editor.layout().setStretch(0, 1)

    win.editor_screen = QWidget()
    win.editor_screen.setLayout(row(editor, line(vertical=True), win.preview_column, spacing=0))
    win.editor_screen.layout().setStretch(0, 1)

    win.screens = QStackedWidget()
    win.opening_screen = opening.build(win)
    win.screens.addWidget(win.opening_screen)
    win.screens.addWidget(win.editor_screen)

    root = QWidget()
    root.setObjectName("Root")
    root.setLayout(column(bar, line(), win.screens, line(), status_bar.build(win)))
    root.layout().setStretch(2, 1)
    return root


def fit(win) -> None:
    """Called when the window changes size."""
    root = win.centralWidget()
    if root is None or not hasattr(win, "preview_column"):
        return
    small = root.width() < SMALL_WINDOW
    win.mode_specific_stack.setFixedWidth(LIST_WIDTH_SMALL if small else LIST_WIDTH)
    for name in win.tool_tabs.findChildren(QWidget, "SettingName"):
        name.setFixedWidth(160 if small else 230)
    win.zoom_label.setVisible(not small)
    win.repeat_label.setVisible(not small)
    win.timeline_zoom_slider.setVisible(not small)  # the wheel, Fit clip and Whole video remain
    win.duration_slash.setVisible(not small)
    win.duration_label.setVisible(not small)
    win.preview_column.fit(root.width(), root.height() - 64 - 40 - 2)
