"""Luke's black and red waves, all drawn here: big on the opening screen and
the empty clip list, small on the timeline clip and the progress bar."""

from __future__ import annotations

import math
from collections.abc import Callable

from PySide6.QtCore import QPointF, QRectF, Qt, QTimer
from PySide6.QtGui import QColor, QPainter, QPixmap, QPolygonF
from PySide6.QtWidgets import QProgressBar, QSizePolicy, QWidget

from .. import theme


def _ease(value: float) -> float:
    value = min(1.0, max(0.0, value))
    return value * value * (3 - 2 * value)


def _stripe(painter, xs, middle: Callable, thick: Callable) -> None:
    """One wave: a line down its middle and how thick it is along the way."""
    top, bottom = [], []
    for x in xs:
        y, half = middle(x), thick(x) / 2
        top.append(QPointF(x, y - half))
        bottom.append(QPointF(x, y + half))
    painter.drawPolygon(QPolygonF(top + bottom[::-1]))


def _use(painter: QPainter, wave: int) -> None:
    """The colour of one wave: they take turns when there are several."""
    choices = theme.colors().waves
    painter.setBrush(QColor(choices[wave % len(choices)]))


def _ready(picture: QPixmap, ratio: float) -> QPainter:
    picture.setDevicePixelRatio(ratio)
    picture.fill(Qt.GlobalColor.transparent)
    painter = QPainter(picture)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    painter.setPen(Qt.PenStyle.NoPen)
    return painter


class WavePicture(QWidget):
    """Waves that thin out to nothing towards the words.

    `strength(across, down)` says how thick they are at a spot, from 0 to 1.
    Painted once per size and kept.
    """

    STEP = 34  # from one wave to the next

    def __init__(self, strength: Callable[[float, float], float]):
        super().__init__()
        self.strength = strength
        self._picture = QPixmap()
        self._painted_for = None
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Ignored)

    def _paint_waves(self) -> None:
        width, height, step = self.width(), self.height(), self.STEP
        ratio = self.devicePixelRatioF()
        self._picture = QPixmap(self.size() * ratio)
        painter = _ready(self._picture, ratio)
        xs = range(-8, width + 17, 8)

        def full(x):
            return _ease(self.strength(x / width, 0.0))

        # Solid colour above the first wave, black hills under the last one.
        last = round(height / step) - 2
        for band in range(2, last + 1):
            drift = band * 0.16

            def middle(x, base=band * step, drift=drift):
                along = x / 78
                lean = along - drift * 0.3
                return (
                    base
                    + step * 2.1 * math.sin(lean + 0.6 * math.sin(lean))
                    + step * 0.8 * math.sin(along * 0.47 + drift * 0.9)
                )

            def thick(x, base=band * step, drift=drift):
                pulse = 0.5 + 0.16 * math.sin(x / 78 + drift * 2.2)
                return step * pulse * _ease(self.strength(x / width, base / height))

            _use(painter, band - 2)
            if band == 2:  # it slides up out of sight towards the words
                edge = [QPointF(x, middle(x) - (1 - full(x)) * step * 12) for x in xs]
                painter.drawPolygon(
                    QPolygonF([QPointF(xs[0], -height), *edge, QPointF(xs[-1], -height)])
                )
            _stripe(painter, xs, middle, thick)
        painter.end()

    def paintEvent(self, _event):
        wanted = (self.size(), self.devicePixelRatioF(), theme.colors().waves)
        if self._painted_for != wanted and not self.size().isEmpty():
            self._paint_waves()
            self._painted_for = wanted
        QPainter(self).drawPixmap(0, 0, self._picture)


_tiles: dict[tuple, QPixmap] = {}


def wave_tile(length: int, height: int, step: float, ratio: float = 1.0) -> QPixmap:
    """A strip of waves whose right end meets its left end, so it can repeat."""
    key = (length, height, step, ratio, theme.colors().waves)
    if key not in _tiles:
        if len(_tiles) > 12:  # dragging through colours would fill the memory
            _tiles.clear()
        tile = QPixmap(round(length * ratio), round(height * ratio))
        painter = _ready(tile, ratio)
        turn = 2 * math.pi / length
        for band in range(-3, math.ceil(height / step) + 4):
            _use(painter, band)
            _stripe(
                painter,
                range(-4, length + 5, 2),
                lambda x, b=band: b * step
                + step * 1.5 * math.sin(x * turn + b * 0.16 + 0.6 * math.sin(x * turn))
                + step * 0.3 * math.sin(2 * x * turn - b * 0.5),
                lambda x, b=band: step * (0.5 + 0.13 * math.sin(x * turn + b)),
            )
        painter.end()
        _tiles[key] = tile
    return _tiles[key]


class WaveProgressBar(QProgressBar):
    """Range 0..0 means busy with no known end: the whole bar fills and moves."""

    LENGTH = 96

    def __init__(self):
        super().__init__()
        self.setTextVisible(False)
        self.setObjectName("Waves")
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
        self._shift = (self._shift + 1) % self.LENGTH
        self.update()

    def paintEvent(self, _event):
        painter = QPainter(self)
        painter.fillRect(self.rect(), theme.color("well"))
        busy = self.minimum() == self.maximum()
        share = 1.0 if busy else (self.value() - self.minimum()) / (self.maximum() - self.minimum())
        filled = QRectF(0, 0, round(self.width() * share), self.height())
        painter.fillRect(filled, theme.color("bg"))
        tile = wave_tile(self.LENGTH, self.height(), 8, self.devicePixelRatioF())
        painter.drawTiledPixmap(filled, tile, QPointF(-self._shift % self.LENGTH, 0))
