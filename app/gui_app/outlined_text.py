"""Text in the program monitor, drawn the way the final video draws it.

The final video's titles and captions are drawn by libass, which measures a
font by its full line height, balances wrapped lines, and adds an outline and
shadow. A plain QLabel does none of that, so its text was the wrong size and
broke lines in other places than the finished Short.
"""

from __future__ import annotations

from functools import lru_cache
from typing import NamedTuple

from PySide6.QtCore import QPointF, Qt
from PySide6.QtGui import QColor, QFont, QFontMetricsF, QPainter, QPainterPath, QPen, QPixmap
from PySide6.QtWidgets import QLabel, QStyle, QStyleOption


class Run(NamedTuple):
    """One word: ``size`` and ``outline`` are in final-video pixels."""

    text: str
    size: float
    color: str = "#FFFFFF"
    outline: float = 8
    shadow: float = 4


@lru_cache(maxsize=1)
def _metrics_at_1000() -> tuple[float, float]:
    metrics = QFontMetricsF(caption_font(1000))
    return metrics.ascent(), metrics.descent()


def caption_font(pixel_size: float) -> QFont:
    font = QFont("Arial")
    font.setPixelSize(max(1, round(pixel_size)))
    font.setWeight(QFont.Weight.Bold)
    font.setHintingPreference(QFont.HintingPreference.PreferNoHinting)
    return font


def font_pixel_size(ass_size: float) -> float:
    """libass sizes a font by line height; Qt sizes it by its em square."""
    ascent, descent = _metrics_at_1000()
    return ass_size * 1000 / (ascent + descent)


def wrap_balanced(widths: list[float], space: float, limit: float) -> list[list[int]]:
    """Word indexes per line, broken where libass's default wrapping breaks."""

    def width(line: list[int]) -> float:
        return sum(widths[i] for i in line) + space * max(0, len(line) - 1)

    lines: list[list[int]] = []
    for index in range(len(widths)):
        if lines and width(lines[-1] + [index]) <= limit:
            lines[-1].append(index)
        else:
            lines.append([index])
    moved = True
    while moved:
        moved = False
        for upper, lower in zip(lines, lines[1:]):
            if len(upper) < 2:
                continue
            before = abs(width(upper) - width(lower))
            after = abs(width(upper[:-1]) - width([upper[-1]] + lower))
            if after < before:
                lower.insert(0, upper.pop())
                moved = True
    return lines


class OutlinedTextLabel(QLabel):
    """A QLabel whose text is painted from runs; its border still styles normally."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self._key: tuple | None = None
        self._picture = QPixmap()
        # Room under the text for its outline and shadow.
        self.bottom_padding = 0

    def set_runs(self, runs: list[Run], *, scale: float, wrap_width: float, snug: bool) -> None:
        """``scale`` is monitor pixels per final-video pixel. ``snug`` shrinks
        the label to its text; otherwise it stays as wide as the wrap width."""
        key = (tuple(runs), round(scale, 5), round(wrap_width, 2), snug, self.devicePixelRatioF())
        if key == self._key:
            return
        self._key = key
        super().setText(" ".join(run.text for run in runs))
        self._draw(runs, scale, wrap_width, snug)
        self.update()

    def _draw(self, runs, scale, wrap_width, snug):
        # Laid out at final-video size, then scaled, so the monitor's size
        # cannot change where a line breaks.
        ascent, descent = _metrics_at_1000()
        fonts = [caption_font(1000) for _ in runs]
        ems = [font_pixel_size(run.size) / 1000 for run in runs]
        measure = QFontMetricsF(caption_font(1000))
        widths = [measure.horizontalAdvance(run.text) * em for run, em in zip(runs, ems)]
        space = measure.horizontalAdvance(" ") * (min(ems) if ems else 0)
        lines = wrap_balanced(widths, space, wrap_width)
        edge = max((run.outline + run.shadow for run in runs), default=0)
        text_width = max(
            (sum(widths[i] for i in line) + space * (len(line) - 1) for line in lines), default=0
        )
        box_width = text_width + 2 * edge if snug else wrap_width
        height = sum(max(runs[i].size for i in line) for line in lines)
        self.bottom_padding = round(edge * scale)
        self.setFixedSize(
            max(1, round(box_width * scale)), max(1, round(height * scale) + self.bottom_padding)
        )

        ratio = self.devicePixelRatioF()
        self._picture = QPixmap(round(self.width() * ratio), round(self.height() * ratio))
        self._picture.setDevicePixelRatio(ratio)
        self._picture.fill(Qt.GlobalColor.transparent)
        painter = QPainter(self._picture)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.scale(scale, scale)
        placed = []
        top = 0.0
        for line in lines:
            line_height = max(runs[i].size for i in line)
            baseline = top + line_height * ascent / (ascent + descent)
            x = (box_width - sum(widths[i] for i in line) - space * (len(line) - 1)) / 2
            for i in line:
                path = QPainterPath()
                path.addText(QPointF(0, 0), fonts[i], runs[i].text)
                placed.append((runs[i], ems[i], x, baseline, path))
                x += widths[i] + space
            top += line_height

        def each(offset, draw):
            for run, em, x, y, path in placed:
                painter.save()
                painter.translate(x + run.shadow * offset, y + run.shadow * offset)
                painter.scale(em, em)
                draw(run, em, path)
                painter.restore()

        def outline(color):
            def draw(run, em, path):
                pen = QPen(color, run.outline * 2 / em)
                pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
                painter.strokePath(path, pen)
                painter.fillPath(path, color)
            return draw

        each(1, outline(QColor(0, 0, 0)))
        each(0, outline(QColor(0, 0, 0)))
        each(0, lambda run, _em, path: painter.fillPath(path, QColor(run.color)))
        painter.end()

    def paintEvent(self, _event):
        painter = QPainter(self)
        option = QStyleOption()
        option.initFrom(self)
        self.style().drawPrimitive(QStyle.PrimitiveElement.PE_Widget, option, painter, self)
        painter.drawPixmap(0, 0, self._picture)
