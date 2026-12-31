"""The clips found in the episode, best first, and making many at once."""

from __future__ import annotations

from PySide6.QtCore import QRect, QRectF, Qt
from PySide6.QtGui import QFont, QPainter, QPixmap
from PySide6.QtWidgets import QFrame, QPushButton, QScrollArea, QSizePolicy, QVBoxLayout, QWidget

from .. import theme
from ..constants import LONG_SOURCE_CLIP_COUNT
from .common import button, column, label, line, row, set_role
from .waves import WavePicture

THUMBNAIL_WIDTH, THUMBNAIL_HEIGHT = 42, 74


class ClipCard(QPushButton):
    """One suggested clip: picture, title, when it is, and its score."""

    def __init__(self):
        super().__init__()
        self._title = self._times = self._score = ""
        self._picture = QPixmap()
        self.setProperty("selected", False)
        self.setFixedHeight(90)
        self.setMinimumWidth(0)
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
        self.setCursor(Qt.CursorShape.PointingHandCursor)

    def set_clip(self, title: str, times: str, score: str) -> None:
        self._title, self._times, self._score = title, times, score
        self._picture = QPixmap()
        self.setText(f"{title}\n{times}\n{score}")  # for screen readers
        self.update()

    def picture(self) -> QPixmap:
        return self._picture

    def set_picture(self, picture: QPixmap) -> None:
        self._picture = picture
        self.update()

    def paintEvent(self, _event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        chosen = bool(self.property("selected"))
        if chosen:
            painter.fillRect(self.rect(), theme.color("chosen"))
        elif self.underMouse() or self.hasFocus():
            painter.fillRect(self.rect(), theme.color("well"))
        ink = "on_chosen" if chosen else "ink"

        frame = QRect(24, (self.height() - THUMBNAIL_HEIGHT) // 2, THUMBNAIL_WIDTH, THUMBNAIL_HEIGHT)
        if self._picture.isNull():
            painter.fillRect(frame, theme.color("track"))
        else:
            painter.drawPixmap(frame, self._picture)

        left = frame.right() + 15
        score_width = 44
        width = self.width() - left - score_width - 32
        painter.setPen(theme.color(ink))
        painter.setFont(theme.font(16, QFont.Weight.DemiBold))
        lines = self._title_lines(painter.fontMetrics(), width)
        block = len(lines) * 20 + 20
        y = (self.height() - block) / 2
        for text in lines:
            painter.drawText(QRectF(left, y, width, 20), Qt.AlignmentFlag.AlignVCenter, text)
            y += 20
        painter.setFont(theme.font(13))
        painter.setPen(theme.color(ink if chosen else "soft"))
        painter.drawText(QRectF(left, y + 1, width, 20), Qt.AlignmentFlag.AlignVCenter, self._times)
        painter.setPen(theme.color(ink))
        painter.setFont(theme.font(20, QFont.Weight.DemiBold))
        painter.drawText(
            QRectF(self.width() - score_width - 24, 0, score_width, self.height()),
            Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignRight,
            self._score,
        )

    def _title_lines(self, metrics, width: int) -> list[str]:
        """At most two lines, split between words."""
        first = ""
        words = self._title.split()
        while words and metrics.horizontalAdvance(f"{first} {words[0]}".strip()) <= width:
            first = f"{first} {words.pop(0)}".strip()
        if not words:
            return [first]
        rest = metrics.elidedText(" ".join(words), Qt.TextElideMode.ElideRight, width)
        return [first, rest] if first else [rest]


def build(win) -> QWidget:
    win.find_clips_button = button(
        "Find the best clips",
        "Primary",
        win.find_best_clips,
        "Listens to the whole episode, then ranks the moments worth posting.",
    )
    win.find_clips_button.setEnabled(False)

    win.clips_empty = QWidget()
    win.clips_empty_note = label(
        "ShortsFactory listens to the episode and ranks the moments worth posting. "
        "You can also set your own start and end on the timeline.",
        "Soft",
        wrap=True,
    )
    win.clips_empty.setLayout(column(win.clips_empty_note, margins=(24, 4, 24, 14)))
    win.clips_find_row = row(win.find_clips_button, margins=(24, 0, 24, 0))
    win.clips_header = row(label("Best clips", "Heading"), None, margins=(24, 18, 20, 10))

    cards = QWidget()
    cards.setObjectName("Page")
    win.clip_cards_layout = QVBoxLayout(cards)
    win.clip_cards_layout.setContentsMargins(0, 0, 0, 0)
    win.clip_cards_layout.setSpacing(0)
    win.clip_cards = []
    for index in range(LONG_SOURCE_CLIP_COUNT):
        card = ClipCard()
        card.setEnabled(False)
        card.setVisible(False)
        card.clicked.connect(lambda _checked=False, number=index: win.select_ai_card(number))
        win.clip_cards.append(card)
        win.clip_cards_layout.addWidget(card)
    win.clip_cards_layout.addStretch(1)
    win.clips_scroll = QScrollArea()
    win.clips_scroll.setWidgetResizable(True)
    win.clips_scroll.setFrameShape(QFrame.Shape.NoFrame)
    win.clips_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
    win.clips_scroll.setWidget(cards)
    win.clips_scroll.viewport().setAutoFillBackground(False)
    cards.setAutoFillBackground(False)

    panel = QWidget()
    panel.setLayout(
        column(win.clips_header, win.clips_empty, win.clips_find_row, win.clips_scroll, line())
    )
    win.clips_waves = WavePicture(lambda _across, down: down * 1.5 - 0.35)
    panel.layout().insertWidget(4, win.clips_waves, 1)
    foot = column(win.build_batch_clips_controls(), margins=(24, 14, 24, 14))
    panel.layout().addLayout(foot)
    panel.layout().setStretchFactor(win.clips_scroll, 1)
    return panel


def show_find_button(win, has_clips: bool) -> None:
    """The big button until there are clips; afterwards just "Find again"."""
    home = win.clips_header if has_clips else win.clips_find_row
    if home.indexOf(win.find_clips_button) < 0:
        home.addWidget(win.find_clips_button)
    set_role(win.find_clips_button, "Link" if has_clips else "Primary")
    win.clips_empty.setVisible(not has_clips)
    win.clips_waves.setVisible(not has_clips)
    win.clips_scroll.setVisible(has_clips)
