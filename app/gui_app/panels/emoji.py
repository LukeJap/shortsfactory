"""Emoji reactions."""

from __future__ import annotations

from PySide6.QtWidgets import QWidget

from .common import NumberSlider, Switch, button, page, row, setting


def build(win) -> QWidget:
    win.emoji_button = Switch(checked=win.emoji_enabled)
    win.emoji_button.toggled.connect(win.emoji_toggled)
    win.generate_emoji_button = button(
        "Add emoji", "", win.generate_emoji,
        "Picks emoji for this clip and puts them on the timeline, where you can change them.",
    )
    win.generate_emoji_button.setEnabled(False)
    win.min_emoji_events_spinbox = NumberSlider(
        0, 10, win.min_emoji_events, 1, lambda count: str(int(count))
    )
    win.min_emoji_events_spinbox.valueChanged.connect(win.min_emoji_events_changed)

    choices = QWidget()
    choices.setLayout(row(win.emoji_button, None, win.generate_emoji_button))
    scroll, body = page()
    body.addWidget(setting("Emoji", "Used in the finished video", choices))
    body.addWidget(setting("At least", "How many to add", win.min_emoji_events_spinbox))
    body.addStretch(1)
    return scroll
