"""The strip along the bottom: what the app is doing, or the last thing it said."""

from __future__ import annotations

from PySide6.QtWidgets import QWidget

from .common import ElidedLabel, button, label, row
from .waves import WaveProgressBar


def build(win) -> QWidget:
    win.render_progress_stage_label = label("", "Value")
    win.render_progress_bar = WaveProgressBar()
    win.render_progress_bar.setRange(0, 100)
    win.render_progress_bar.setFixedWidth(260)
    win.render_progress_time_label = label("", "Soft")
    win.progress_group = QWidget()
    win.progress_group.setLayout(
        row(
            win.render_progress_stage_label, win.render_progress_bar,
            win.render_progress_time_label, spacing=16,
        )
    )
    win.progress_group.hide()
    win.suggestions_label = ElidedLabel("", "Soft")
    win.details_button = button("Details", "Link", win.show_details, "Everything the app has done.")

    strip = QWidget()
    strip.setFixedHeight(40)
    strip.setLayout(
        row(win.progress_group, win.suggestions_label, win.details_button,
            margins=(24, 0, 20, 0), spacing=20)
    )
    strip.layout().setStretch(1, 1)
    win.global_progress_frame = strip
    return strip
