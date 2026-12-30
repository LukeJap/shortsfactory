"""The Recap's title and its script, part by part."""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QListWidget, QWidget

from .common import SIDE_MARGIN, column, label


def build(win) -> QWidget:
    win.recap_episode_label = label("", "Soft", wrap=True)
    win.recap_script_preview = QListWidget()
    win.recap_script_preview.setWordWrap(True)
    win.recap_script_preview.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
    win.recap_script_preview.setVerticalScrollMode(QListWidget.ScrollMode.ScrollPerPixel)

    win.script_title_slot = column(margins=(SIDE_MARGIN, 20, SIDE_MARGIN, 0))
    panel = QWidget()
    panel.setLayout(
        column(
            win.script_title_slot,
            column(win.recap_episode_label, margins=(SIDE_MARGIN, 18, SIDE_MARGIN, 6)),
            column(win.recap_script_preview, margins=(SIDE_MARGIN - 12, 0, SIDE_MARGIN - 12, 12)),
        )
    )
    panel.layout().setStretch(2, 1)
    return panel
