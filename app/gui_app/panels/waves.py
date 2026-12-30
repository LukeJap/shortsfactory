"""The black and red wave pattern: still on the opening screen, moving in the
progress bar while the app works."""

from __future__ import annotations

import math

from PySide6.QtCore import QPointF, QRectF, Qt, QTimer
from PySide6.QtGui import QColor, QPainter, QPixmap, QPolygonF
from PySide6.QtWidgets import QProgressBar, QWidget

from .. import theme

RED = QColor("#FF0040")
BLACK = QColor("#000000")


def _paint_waves(painter: QPainter, width: int, height: int, bands: int = 26) -> None:
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    painter.fillRect(0, 0, width, height, RED)
    painter.setPen(Qt.PenStyle.NoPen)
    painter.setBrush(BLACK)
    step = height / bands
    swing = step * 2.1
    for band in range(-3, bands + 6):
        drift = band / bands
        top, bottom = [], []
        for x in range(0, width + 7, 6):
            along = x / width
            y = (
                band * step
                + swing * math.sin(along * 7.5 + drift * 1.7)
                + swing * 0.75 * math.sin(along * 15 - drift * 2.6) * math.sin(drift * 3 + 0.6)
            )
            thick = step * (0.5 + 0.2 * math.sin(along * 7.5 + drift * 5))
            top.append(QPointF(x, y))
            bottom.append(QPointF(x, y + thick))
        painter.drawPolygon(QPolygonF(top + bottom[::-1]))


class WavePicture(QWidget):
    """Painted once per size and kept."""

    def __init__(self):
        super().__init__()
        self._picture = QPixmap()

    def paintEvent(self, _event):
        size = self.size() * self.devicePixelRatioF()
        if self._picture.size() != size:
            self._picture = QPixmap(size)
            self._picture.setDevicePixelRatio(self.devicePixelRatioF())
            painter = QPainter(self._picture)
            _paint_waves(painter, self.width(), self.height())
            painter.end()
        QPainter(self).drawPixmap(0, 0, self._picture)


class WaveProgressBar(QProgressBar):
    """Range 0..0 means busy with no known end: the whole bar fills and moves."""

    TILE = 36

    def __init__(self):
        super().__init__()
        self.setTextVisible(False)
        self.setObjectName("Waves")
        self._tile = QPixmap()
        self._shift = 0
        self._timer = QTimer(self)
        self._timer.setInterval(50)
        self._timer.timeout.connect(self._advance)

    def showEvent(self, event):
        super().showEvent(event)
        self._timer.start()

    def hideEvent(self, event):
        super().hideEvent(event)
        self._timer.stop()

    def _advance(self):
        self._shift = (self._shift + 1) % self.TILE
        self.update()

    def _make_tile(self, height: int) -> QPixmap:
        tile = QPixmap(self.TILE, height)
        tile.fill(RED)
        painter = QPainter(tile)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(BLACK)
        for start in (-self.TILE, 0, self.TILE):
            left = [
                QPointF(start + 9 + 7 * math.sin(y / height * math.pi * 1.6), y)
                for y in range(height + 1)
            ]
            right = [QPointF(point.x() + 15, point.y()) for point in left]
            painter.drawPolygon(QPolygonF(left + right[::-1]))
        painter.end()
        return tile

    def paintEvent(self, _event):
        painter = QPainter(self)
        painter.fillRect(self.rect(), theme.color("well"))
        if self._tile.height() != self.height():
            self._tile = self._make_tile(self.height())
        busy = self.minimum() == self.maximum()
        share = 1.0 if busy else (self.value() - self.minimum()) / (self.maximum() - self.minimum())
        filled = QRectF(0, 0, round(self.width() * share), self.height())
        painter.drawTiledPixmap(filled, self._tile, QPointF(-self._shift % self.TILE, 0))
