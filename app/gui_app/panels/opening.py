"""The first screen: open an episode, or carry on with one, in front of the waves."""

from __future__ import annotations

import time
from pathlib import Path

from PySide6.QtCore import QRect, QRectF, Qt
from PySide6.QtGui import QFont, QPainter, QPixmap
from PySide6.QtWidgets import QPushButton, QScrollArea, QFrame, QSizePolicy, QWidget

from .. import theme
from ..widgets import DropZone
from .common import column, label
from .waves import WavePicture

ROWS = 5
WORDS_WIDTH = 620
MARGIN = 110


class OpeningScreen(QWidget):
    """The words on the left, waves over the whole rest of the window."""

    def __init__(self, words: QWidget):
        super().__init__()
        self.waves = WavePicture(self._strength)
        self.waves.setParent(self)
        self.words = words
        words.setParent(self)

    def _strength(self, across: float, _down: float) -> float:
        words_end = MARGIN + WORDS_WIDTH
        return (across * self.width() - words_end) / max(1, (self.width() - words_end) * 0.6)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.waves.setGeometry(self.rect())
        self.words.setGeometry(0, 0, min(self.width(), MARGIN + WORDS_WIDTH + 20), self.height())


def _when(moment: float) -> str:
    days = (time.time() - moment) / 86_400
    today = time.localtime()
    that_day = time.localtime(moment)
    if days < 1 and today.tm_yday == that_day.tm_yday:
        return "today"
    if days < 2 and time.localtime(time.time() - 86_400).tm_yday == that_day.tm_yday:
        return "yesterday"
    return f"{time.strftime('%B', that_day)} {that_day.tm_mday}"


def _summary(entry: dict) -> str:
    edited, found = entry["edited"], entry["found"]
    if edited:
        words = f"{edited} clip{'s' if edited != 1 else ''} edited"
    elif found:
        words = f"{found} clips found"
    else:
        words = "No clips yet"
    return f"{words}, {_when(entry['modified'])}"


class RecentVideo(QPushButton):
    def __init__(self, entry: dict):
        super().__init__()
        self.path: Path = entry["path"]
        self._name, self._note = self.path.stem, _summary(entry)
        self._picture = QPixmap()
        self.setText(f"{self._name}\n{self._note}")
        self.setToolTip(str(self.path))
        self.setFixedHeight(98)
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
        self.setCursor(Qt.CursorShape.PointingHandCursor)

    def set_picture(self, picture: QPixmap) -> None:
        self._picture = picture
        self.update()

    def paintEvent(self, _event):
        painter = QPainter(self)
        if self.underMouse() or self.hasFocus():
            painter.fillRect(self.rect(), theme.color("well"))
        frame = QRect(0, 12, 42, 74)
        if self._picture.isNull():
            painter.fillRect(frame, theme.color("track"))
        else:
            painter.drawPixmap(frame, self._picture)
        width = self.width() - 72
        painter.setPen(theme.color("ink"))
        painter.setFont(theme.font(18, QFont.Weight.DemiBold))
        name = painter.fontMetrics().elidedText(self._name, Qt.TextElideMode.ElideRight, width)
        painter.drawText(QRectF(58, 25, width, 24), Qt.AlignmentFlag.AlignVCenter, name)
        painter.setPen(theme.color("soft"))
        painter.setFont(theme.font(15))
        painter.drawText(QRectF(58, 50, width, 22), Qt.AlignmentFlag.AlignVCenter, self._note)
        painter.fillRect(0, self.height() - 1, self.width(), 1, theme.color("line"))


def build(win) -> QWidget:
    win.drop_zone = DropZone(win.load_video)
    win.recent_heading = label("Keep working on", "Heading")
    win.recent_list = column()
    win.recent_buttons = []
    inside = QWidget()
    inside.setMaximumWidth(WORDS_WIDTH)
    inside.setLayout(
        column(win.drop_zone, win.recent_heading, win.recent_list, margins=(0, 0, 0, 24))
    )
    inside.layout().insertSpacing(1, 60)
    inside.layout().insertSpacing(3, 6)
    outer = QWidget()
    outer.setLayout(column(None, inside, None, margins=(MARGIN, 24, 20, 24)))
    scroll = QScrollArea()
    scroll.setWidgetResizable(True)
    scroll.setFrameShape(QFrame.Shape.NoFrame)
    outer.setObjectName("Page")
    scroll.setWidget(outer)
    scroll.viewport().setAutoFillBackground(False)
    outer.setAutoFillBackground(False)
    return OpeningScreen(scroll)


def refresh(win, entries: list[dict]) -> None:
    while win.recent_list.count():
        win.recent_list.takeAt(0).widget().deleteLater()
    win.recent_buttons = []
    for entry in entries:
        choice = RecentVideo(entry)
        choice.clicked.connect(lambda _checked=False, path=entry["path"]: win.load_video(path))
        win.recent_list.addWidget(choice)
        win.recent_buttons.append(choice)
    win.recent_heading.setVisible(bool(entries))
