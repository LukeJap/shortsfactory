"""File name, Short or Recap, undo, redo, settings, and Export."""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QButtonGroup, QFrame, QGridLayout, QSizePolicy, QWidget

from .common import ElidedLabel, IconButton, button, row


def build(win) -> QWidget:
    win.open_button = button(
        "Open", "Link", win.toggle_opening_screen, "Open another video, or go back to one."
    )
    win.file_label = ElidedLabel("", "Strong")

    win.standard_short_button = button(
        "Short", "Segment", win.set_standard_short_mode, "Cut one clip out of an episode."
    )
    win.recap_button = button(
        "Recap", "Segment", win.toggle_recap_panel, "Tell a whole episode with a narrator."
    )
    win.recap_mode_buttons = QButtonGroup(win)
    win.recap_mode_buttons.setExclusive(True)
    for choice in (win.standard_short_button, win.recap_button):
        choice.setCheckable(True)
        win.recap_mode_buttons.addButton(choice)
    win.standard_short_button.setChecked(True)
    modes = QFrame()
    modes.setObjectName("Segments")
    modes.setLayout(
        row(win.standard_short_button, win.recap_button, margins=(3, 3, 3, 3), spacing=0)
    )

    win.undo_button = IconButton("undo", "Undo (Ctrl+Z)", win.undo_edit)
    win.redo_button = IconButton("redo", "Redo (Ctrl+Y)", win.redo_edit)
    win.post_button = button(
        "Ready to post", "Link", lambda: win.show_ready_to_post(),
        "Your finished videos, with a title and description for each.",
    )
    win.colors_button = IconButton("colors", "Change the colors", win.show_color_window)
    win.settings_button = IconButton("settings", "Settings", win.show_settings)
    win.generate_button = button("Export", "Action", win.generate_short, "Make the finished video.")
    win.generate_button.setEnabled(False)

    left, right = QWidget(), QWidget()
    left.setLayout(row(win.open_button, win.file_label, spacing=14))
    left.layout().setStretch(1, 1)
    right.setLayout(
        row(
            None, win.post_button, win.undo_button, win.redo_button, win.colors_button, win.settings_button,
            win.generate_button,
            spacing=6,
        )
    )
    right.layout().insertSpacing(6, 14)
    right.layout().insertSpacing(2, 10)
    for side in (left, right):
        side.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        side.setMinimumWidth(330)

    bar = QWidget()
    bar.setFixedHeight(64)
    grid = QGridLayout(bar)
    grid.setContentsMargins(24, 0, 24, 0)
    grid.addWidget(left, 0, 0)
    grid.addWidget(modes, 0, 1, Qt.AlignmentFlag.AlignCenter)
    grid.addWidget(right, 0, 2)
    grid.setColumnStretch(0, 1)
    grid.setColumnStretch(2, 1)
    return bar
