"""Draws assets/app_icon.ico: the app's waves in an upright video frame."""

from __future__ import annotations

import math
import os
import struct
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QBuffer, QPointF, QRectF, Qt  # noqa: E402
from PySide6.QtGui import QColor, QGuiApplication, QImage, QPainter, QPainterPath, QPen  # noqa: E402

ICON = Path(__file__).resolve().parent.parent / "assets" / "app_icon.ico"
SIZES = (16, 24, 32, 48, 64, 128, 256)
BLACK, RED, CREAM = "#000000", "#FF0040", "#F2F4E6"


def draw(size: int) -> bytes:
    picture = QImage(size, size, QImage.Format.Format_ARGB32)
    picture.fill(Qt.GlobalColor.transparent)
    painter = QPainter(picture)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    painter.scale(size / 64, size / 64)
    frame = QRectF(14, 2, 36, 60)
    painter.fillRect(frame, QColor(CREAM))
    inside = frame.adjusted(4, 4, -4, -4)
    painter.fillRect(inside, QColor(BLACK))
    painter.setClipRect(inside)
    waves = 2 if size < 32 else 3  # more would blur together when it's tiny
    gap = inside.height() / waves
    for number in range(waves):
        middle = inside.top() + gap * (number + 0.5)
        path = QPainterPath(QPointF(inside.left() - 6, middle))
        for x in range(-5, int(inside.width()) + 7):
            path.lineTo(inside.left() + x, middle - math.sin(x / inside.width() * math.tau) * gap * 0.24)
        painter.setPen(QPen(QColor(RED), gap * 0.42))
        painter.drawPath(path)
    painter.end()
    held = QBuffer()
    held.open(QBuffer.OpenModeFlag.WriteOnly)
    picture.save(held, "PNG")
    return bytes(held.data())


def main() -> None:
    _app = QGuiApplication([])  # noqa: F841 (drawing needs one)
    pictures = [draw(size) for size in SIZES]
    top, at = struct.pack("<HHH", 0, 1, len(SIZES)), 6 + 16 * len(SIZES)
    for size, data in zip(SIZES, pictures):
        side = size % 256  # 0 means 256 in this kind of file
        top += struct.pack("<BBBBHHII", side, side, 0, 0, 1, 32, len(data), at)
        at += len(data)
    ICON.write_bytes(top + b"".join(pictures))


if __name__ == "__main__":
    main()
