"""Every small window that says something or asks for something."""

from __future__ import annotations

import re
from collections.abc import Callable
from pathlib import Path

from PySide6.QtCore import QSize, Qt
from PySide6.QtGui import QIcon, QPixmap
from PySide6.QtWidgets import (
    QDialog,
    QGridLayout,
    QLineEdit,
    QListWidget,
    QPlainTextEdit,
    QPushButton,
    QScrollArea,
    QWidget,
)

from .common import button, column, label, row

EMOJI_IN_A_ROW = 6


def _can_wrap(words: str) -> str:
    """Lets a long file path break at its slashes instead of running off the window."""
    return re.sub(r"([\\/])(?=\S)", "\\1\u200b", words)


def small_window(parent, title: str, note: str = "", width: int = 460) -> QDialog:
    window = QDialog(parent if isinstance(parent, QWidget) else None)
    window.setWindowTitle(title)
    window.setFixedWidth(width)
    window.setLayout(column(label(title, "Heading", wrap=True), margins=(28, 24, 28, 24), spacing=16))
    if note:
        window.layout().addWidget(label(_can_wrap(note), wrap=True))
    return window


def _finish(window: QDialog, yes: str, no: str = "Cancel", enter_means_yes: bool = True) -> bool:
    accept = button(yes, "Primary", window.accept)
    buttons = [button(no, "", window.reject), accept] if no else [accept]
    (accept if enter_means_yes else buttons[0]).setDefault(True)
    for choice in buttons:
        choice.setMinimumWidth(104)
    window.layout().addLayout(row(None, *buttons))
    return window.exec() == QDialog.DialogCode.Accepted


def say(parent, title: str, words: str, detail: str = "") -> None:
    window = small_window(parent, title, words)
    if detail:
        window.layout().addWidget(label(_can_wrap(detail), "Soft", wrap=True))
    _finish(window, "OK", no="")


def confirm(parent, title: str, words: str, yes: str = "OK") -> bool:
    # Enter cancels: some of these start long jobs, and Enter is easy to hit by accident.
    return _finish(small_window(parent, title, words), yes, enter_means_yes=False)


def ask_for_line(parent, title: str, words: str) -> str | None:
    """The new words, or None when cancelled."""
    window = small_window(parent, title)
    field = QLineEdit(words)
    field.selectAll()
    window.layout().addWidget(field)
    return field.text() if _finish(window, "Save") else None


def ask_for_text(
    parent, title: str, note: str, words: str = "", yes: str = "Save", height: int = 120
) -> str | None:
    window = small_window(parent, title, note, width=560)
    field = QPlainTextEdit(words)
    field.setFixedHeight(height)
    window.layout().addWidget(field)
    field.setFocus()
    return field.toPlainText() if _finish(window, yes) else None


def pick_from_list(parent, title: str, choices: list[str], chosen: int, yes: str) -> int | None:
    window = small_window(parent, title, width=560)
    names = QListWidget()
    names.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
    names.addItems(choices)
    names.setCurrentRow(chosen)
    names.setFixedHeight(340)
    names.itemDoubleClicked.connect(lambda _item: window.accept())
    window.layout().addWidget(names)
    names.scrollToItem(names.currentItem())
    return names.currentRow() if _finish(window, yes) else None


def pick_emoji(parent, pictures: list[dict], choose: Callable) -> None:
    """Calls choose(window, asset_path=, description=) or choose(window, custom_emoji=)."""
    window = small_window(parent, "Change emoji", width=560)
    grid_page = QWidget()
    grid_page.setObjectName("Page")
    grid = QGridLayout(grid_page)
    grid.setContentsMargins(0, 0, 8, 0)
    grid.setSpacing(6)
    for index, picture in enumerate(pictures):
        path = Path(picture["path"])
        words = picture.get("description", path.stem)
        choice = QPushButton()
        choice.setObjectName("Icon")
        choice.setAutoDefault(False)  # or Enter would pick the first picture
        choice.setToolTip(words)
        choice.setFixedSize(74, 74)
        choice.setIconSize(QSize(64, 64))
        choice.setCursor(Qt.CursorShape.PointingHandCursor)
        shown = QPixmap(str(path))
        if shown.isNull():
            choice.setText(path.stem[:6])
        else:
            choice.setIcon(QIcon(shown))
        choice.clicked.connect(
            lambda _checked=False, path=picture["path"], words=words: choose(
                window, asset_path=path, description=words
            )
        )
        grid.addWidget(choice, index // EMOJI_IN_A_ROW, index % EMOJI_IN_A_ROW)
    scroll = QScrollArea()
    scroll.setWidgetResizable(True)
    scroll.setFixedHeight(400)
    scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
    scroll.setWidget(grid_page)
    scroll.viewport().setAutoFillBackground(False)
    grid_page.setAutoFillBackground(False)
    window.layout().addWidget(scroll)

    typed = QLineEdit()
    typed.setFixedWidth(90)
    use = button("Use it", "Primary", lambda: choose(window, custom_emoji=typed.text()))
    use.setEnabled(False)
    typed.textChanged.connect(lambda words: use.setEnabled(bool(words.strip())))
    typed.returnPressed.connect(use.click)
    window.layout().addLayout(
        row(label("Or type one"), typed, use, None, button("Cancel", "", window.reject))
    )
    window.exec()
