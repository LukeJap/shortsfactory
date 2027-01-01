"""Settings, and the details (log) window."""

from __future__ import annotations

from PySide6.QtWidgets import (
    QButtonGroup,
    QComboBox,
    QDialog,
    QFrame,
    QStackedWidget,
    QTextEdit,
)

from .. import theme
from .common import button, column, label, row, setting


def build_settings(win) -> QDialog:
    win.transcription_quality_combo = QComboBox()
    win.transcription_quality_combo.addItems(["Auto", "Fast", "Accurate"])
    win.transcription_quality_combo.setCurrentText(win.transcription_quality.capitalize())
    win.transcription_quality_combo.currentTextChanged.connect(win.transcription_quality_changed)

    win.look_buttons = QButtonGroup(win)
    looks = QFrame()
    looks.setObjectName("Segments")
    choices = []
    for key, name in (("light", "Light"), ("dark", "Dark")):
        choice = button(name, "Segment", lambda _checked=False, chosen=key: win.change_look(chosen))
        choice.setCheckable(True)
        choice.setChecked(theme.look() == key)
        win.look_buttons.addButton(choice)
        choices.append(choice)
    looks.setLayout(row(*choices, margins=(3, 3, 3, 3), spacing=0))
    holder = QFrame()
    holder.setLayout(row(looks, None, button("Change colors", "", win.show_color_window)))

    dialog = QDialog(win)
    dialog.setWindowTitle("Settings")
    dialog.setMinimumWidth(600)
    dialog.setLayout(
        column(
            label("Settings", "Heading"),
            setting("Look", "", holder),
            setting(
                "Listening", "How carefully it writes down what is said. "
                "With an NVIDIA graphics card it is always careful and quick.",
                win.transcription_quality_combo,
            ),
            row(None, button("Done", "Primary", dialog.accept)),
            margins=(28, 24, 28, 24), spacing=24,
        )
    )
    return dialog


def build_details(win) -> QDialog:
    win.render_log = QTextEdit()
    win.recap_log = QTextEdit()
    for log, words in (
        (win.render_log, "Nothing has happened yet."),
        (win.recap_log, "No recap has been worked on yet."),
    ):
        log.setObjectName("Log")
        log.setReadOnly(True)
        log.setPlaceholderText(words)
    win.log_pages = QStackedWidget()
    win.log_pages.addWidget(win.render_log)
    win.log_pages.addWidget(win.recap_log)

    dialog = QDialog(win)
    dialog.setWindowTitle("Details")
    dialog.resize(860, 560)
    which = button("", "Link", lambda: win.show_other_log())
    win.other_log_button = which
    dialog.setLayout(
        column(
            row(label("Details", "Heading"), None, which),
            win.log_pages,
            row(None, button("Close", "", dialog.close)),
            margins=(28, 22, 28, 22), spacing=14,
        )
    )
    dialog.layout().setStretch(1, 1)
    win.render_log_frame = dialog
    return dialog
