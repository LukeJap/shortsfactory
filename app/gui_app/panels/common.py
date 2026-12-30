"""The small set of controls every panel is made from."""

from __future__ import annotations

from PySide6.QtCore import QPointF, QRectF, QSize, Qt, Signal
from PySide6.QtGui import QPainter, QPainterPath, QPen
from PySide6.QtWidgets import (
    QCheckBox,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QSlider,
    QStyle,
    QVBoxLayout,
    QWidget,
)

from .. import theme

SIDE_MARGIN = 28


def label(text: str = "", role: str = "", wrap: bool = False) -> QLabel:
    widget = QLabel(text)
    if role:
        widget.setObjectName(role)
    if wrap:
        widget.setWordWrap(True)
        widget.setMinimumWidth(0)
    return widget


def button(text: str, role: str = "", clicked=None, tip: str = "") -> QPushButton:
    widget = QPushButton(text)
    if role:
        widget.setObjectName(role)
    widget.setCursor(Qt.CursorShape.PointingHandCursor)
    if tip:
        widget.setToolTip(tip)
    if clicked is not None:
        widget.clicked.connect(clicked)
    return widget


def set_role(widget: QWidget, role: str) -> None:
    if widget.objectName() != role:
        widget.setObjectName(role)
        repolish(widget)


def repolish(widget: QWidget) -> None:
    widget.style().unpolish(widget)
    widget.style().polish(widget)
    widget.update()


def line(vertical: bool = False) -> QFrame:
    widget = QFrame()
    widget.setObjectName("Line")
    if vertical:
        widget.setFixedWidth(1)
    else:
        widget.setFixedHeight(1)
    return widget


def column(*widgets, margins=(0, 0, 0, 0), spacing: int = 0) -> QVBoxLayout:
    layout = QVBoxLayout()
    layout.setContentsMargins(*margins)
    layout.setSpacing(spacing)
    for widget in widgets:
        _add(layout, widget)
    return layout


def row(*widgets, margins=(0, 0, 0, 0), spacing: int = 12) -> QHBoxLayout:
    """``None`` is the stretchy gap."""
    layout = QHBoxLayout()
    layout.setContentsMargins(*margins)
    layout.setSpacing(spacing)
    for widget in widgets:
        _add(layout, widget)
    return layout


def _add(layout, item) -> None:
    if item is None:
        layout.addStretch(1)
    elif isinstance(item, QWidget):
        layout.addWidget(item)
    else:
        layout.addLayout(item)


def page() -> tuple[QScrollArea, QVBoxLayout]:
    """A tab's contents: scrolls when the window is short."""
    body = QWidget()
    body.setObjectName("Page")
    layout = QVBoxLayout(body)
    layout.setContentsMargins(SIDE_MARGIN, 20, SIDE_MARGIN, 20)
    layout.setSpacing(18)
    scroll = QScrollArea()
    scroll.setWidgetResizable(True)
    scroll.setFrameShape(QFrame.Shape.NoFrame)
    scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
    scroll.setWidget(body)
    scroll.viewport().setAutoFillBackground(False)
    body.setAutoFillBackground(False)
    return scroll, layout


def setting(name: str, note: str, control: QWidget, value: QWidget | None = None) -> QWidget:
    """One line of settings: what it is, the control, and its current value."""
    holder = QWidget()
    grid = QGridLayout(holder)
    grid.setContentsMargins(0, 0, 0, 0)
    grid.setHorizontalSpacing(24)
    grid.setVerticalSpacing(2)
    words = column(label(name, "Value"), spacing=2)
    if note:
        words.addWidget(label(note, "Soft", wrap=True))
    title = QWidget()
    title.setLayout(words)
    title.setObjectName("SettingName")  # layout.fit sets its width
    title.setFixedWidth(230)
    grid.addWidget(title, 0, 0)
    grid.addWidget(control, 0, 1)
    if value is not None:
        value.setObjectName("Value")
        value.setMinimumWidth(70)
        if isinstance(value, QLabel):
            value.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        grid.addWidget(value, 0, 2)
    grid.setColumnStretch(1, 1)
    control.setMinimumWidth(80)
    return holder


class Slider(QSlider):
    """Goes where it is clicked, and never moves because the page was scrolled."""

    HANDLE = 22

    def __init__(self, minimum: int = 0, maximum: int = 100, value: int = 0):
        super().__init__(Qt.Orientation.Horizontal)
        self.setRange(minimum, maximum)
        self.setValue(value)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.setFixedHeight(28)
        self.setCursor(Qt.CursorShape.PointingHandCursor)

    def wheelEvent(self, event):
        event.ignore()

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            span = max(1, self.width() - self.HANDLE)
            handle = QStyle.sliderPositionFromValue(
                self.minimum(), self.maximum(), self.value(), span
            )
            x = event.position().x() - self.HANDLE / 2
            if abs(x - handle) > self.HANDLE / 2:
                self.setValue(
                    QStyle.sliderValueFromPosition(self.minimum(), self.maximum(), round(x), span)
                )
        super().mousePressEvent(event)


class NumberSlider(QWidget):
    """A slider for a decimal number, with its value beside it.

    Speaks like a QDoubleSpinBox (value, setValue, valueChanged). While being
    dragged only the number on screen moves; ``valueChanged`` comes on release,
    because these values rebuild or save things.
    """

    valueChanged = Signal(float)

    def __init__(self, minimum: float, maximum: float, value: float, step: float, show):
        super().__init__()
        self._step = step
        self._show = show
        self.slider = Slider(round(minimum / step), round(maximum / step), round(value / step))
        self.number = label(show(value), "Value")
        self.number.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        self.number.setMinimumWidth(70)
        self._sent = self.value()
        self.setLayout(row(self.slider, self.number, spacing=24))
        self.slider.valueChanged.connect(self._moved)
        self.slider.sliderReleased.connect(self._send)
        self.setFocusProxy(self.slider)

    def minimum(self) -> float:
        return round(self.slider.minimum() * self._step, 4)

    def maximum(self) -> float:
        return round(self.slider.maximum() * self._step, 4)

    def value(self) -> float:
        return round(self.slider.value() * self._step, 4)

    def setValue(self, value: float) -> None:
        self.slider.setValue(round(float(value) / self._step))
        self._send()

    def _moved(self, _value: int) -> None:
        self.number.setText(self._show(self.value()))
        if not self.slider.isSliderDown():
            self._send()

    def _send(self) -> None:
        if self.value() != self._sent:
            self._sent = self.value()
            self.valueChanged.emit(self._sent)


class Switch(QCheckBox):
    """On/off, drawn as a switch."""

    def __init__(self, text: str = "", checked: bool = False):
        super().__init__(text)
        self.setChecked(checked)
        self.setCursor(Qt.CursorShape.PointingHandCursor)

    def sizeHint(self) -> QSize:
        words = self.fontMetrics().horizontalAdvance(self.text())
        return QSize(52 + (12 + words if self.text() else 0), 30)

    minimumSizeHint = sizeHint

    def hitButton(self, _position) -> bool:
        return True

    def paintEvent(self, _event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        track = QRectF(1, (self.height() - 28) / 2, 48, 28)
        shade = "slide" if self.isChecked() else "track"
        painter.setPen(QPen(theme.color("ink"), 2) if self.hasFocus() else Qt.PenStyle.NoPen)
        painter.setBrush(theme.color(shade, 255 if self.isEnabled() else 110))
        painter.drawRoundedRect(track, 14, 14)
        knob = track.right() - 14 if self.isChecked() else track.left() + 14
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(theme.color("bg"))
        painter.drawEllipse(QPointF(knob, track.center().y()), 11, 11)
        if self.text():
            painter.setPen(theme.color("ink" if self.isEnabled() else "soft"))
            painter.setFont(self.font())
            painter.drawText(
                QRectF(track.right() + 12, 0, self.width(), self.height()),
                Qt.AlignmentFlag.AlignVCenter,
                self.text(),
            )


def _icon_path(name: str) -> QPainterPath:
    """Icons are drawn on a 24 by 24 grid."""
    path = QPainterPath()
    if name in {"undo", "redo"}:
        path.moveTo(8, 4)
        path.lineTo(3.5, 8.5)
        path.lineTo(8, 13)
        path.moveTo(3.5, 8.5)
        path.lineTo(14, 8.5)
        path.arcTo(QRectF(8.5, 8.5, 11, 11), 90, -180)
        path.lineTo(10, 19.5)
        if name == "redo":
            from PySide6.QtGui import QTransform

            path = QTransform(-1, 0, 0, 1, 24, 0).map(path)
    elif name == "settings":
        for y, x in ((7, 15), (17, 8)):
            path.moveTo(2, y)
            path.lineTo(x - 3, y)
            path.moveTo(x + 3, y)
            path.lineTo(22, y)
            path.addEllipse(QPointF(x, y), 3, 3)
    elif name == "colors":  # a drop of paint
        path.moveTo(12, 2.5)
        path.cubicTo(12, 2.5, 5, 10.5, 5, 15)
        path.arcTo(QRectF(5, 8, 14, 14), 180, 180)
        path.cubicTo(19, 10.5, 12, 2.5, 12, 2.5)
        path.closeSubpath()
        path.moveTo(8.5, 15)
        path.arcTo(QRectF(8.5, 11.5, 7, 7), 180, 90)
    elif name == "phone":
        path.addRoundedRect(QRectF(6, 2, 12, 20), 2, 2)
        path.moveTo(10.5, 18.5)
        path.lineTo(13.5, 18.5)
    elif name == "volume":
        path.moveTo(3, 9)
        path.lineTo(3, 15)
        path.lineTo(7, 15)
        path.lineTo(12.5, 19.5)
        path.lineTo(12.5, 4.5)
        path.lineTo(7, 9)
        path.closeSubpath()
        path.arcMoveTo(QRectF(11, 6.5, 9, 11), 55)
        path.arcTo(QRectF(11, 6.5, 9, 11), 55, -110)
    return path


class IconButton(QPushButton):
    def __init__(self, name: str, tip: str, clicked=None):
        super().__init__()
        self._name = name
        self.setObjectName("Icon")
        self.setFixedSize(44, 44)
        self.setToolTip(tip)
        self.setAccessibleName(tip)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        if clicked is not None:
            self.clicked.connect(clicked)

    def paintEvent(self, event):
        super().paintEvent(event)
        painter = QPainter(self)
        paint_icon(painter, self._name, 9, 9, 26, "ink" if self.isEnabled() else "track")


def paint_icon(painter: QPainter, name: str, x: float, y: float, size: float, shade: str) -> None:
    painter.save()
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    painter.translate(x, y)
    painter.scale(size / 24, size / 24)
    pen = QPen(theme.color(shade), 2)
    pen.setJoinStyle(Qt.PenJoinStyle.MiterJoin)
    painter.setPen(pen)
    painter.setBrush(Qt.BrushStyle.NoBrush)
    painter.drawPath(_icon_path(name))
    painter.restore()


class EdgeButton(QPushButton):
    """Start here / End here: the same colour as the clip's ends, with a bracket
    on the side of the clip it moves."""

    def __init__(self, text: str, start: bool, clicked, tip: str):
        super().__init__(text)
        self._start = start
        self.setObjectName("Edge")
        self.setProperty("side", "start" if start else "end")
        self.setToolTip(tip)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.clicked.connect(clicked)

    def paintEvent(self, event):
        super().paintEvent(event)
        painter = QPainter(self)
        pen = QPen(theme.color("on_edge"), 3)
        pen.setJoinStyle(Qt.PenJoinStyle.MiterJoin)
        pen.setCapStyle(Qt.PenCapStyle.FlatCap)
        painter.setPen(pen)
        middle = self.height() / 2
        x, inward = (14, 6) if self._start else (self.width() - 14, -6)
        painter.drawPolyline(
            [QPointF(x + inward, middle - 8), QPointF(x, middle - 8),
             QPointF(x, middle + 8), QPointF(x + inward, middle + 8)]
        )


class PlayButton(QPushButton):
    """A round play/pause button. The playback code only sets its words."""

    def __init__(self):
        super().__init__("Play")
        self.setFixedSize(56, 56)
        self.setObjectName("Icon")
        self.setCursor(Qt.CursorShape.PointingHandCursor)

    def paintEvent(self, _event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(QPen(theme.color("ink"), 2) if self.hasFocus() else Qt.PenStyle.NoPen)
        shade = "main" if self.isEnabled() else "track"
        painter.setBrush(theme.color(shade, 215 if self.underMouse() else 255))
        painter.drawEllipse(QRectF(1, 1, 54, 54))
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(theme.color("on_main" if self.isEnabled() else "bg"))
        if self.text() == "Pause":
            painter.drawRect(QRectF(19, 17, 6, 22))
            painter.drawRect(QRectF(31, 17, 6, 22))
        else:
            triangle = QPainterPath(QPointF(21, 16))
            triangle.lineTo(41, 28)
            triangle.lineTo(21, 40)
            triangle.closeSubpath()
            painter.drawPath(triangle)


class ElidedLabel(QLabel):
    """One line that ends in … instead of pushing the layout wider."""

    def __init__(self, text: str = "", role: str = ""):
        super().__init__(text)
        if role:
            self.setObjectName(role)
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.setMinimumWidth(40)

    def paintEvent(self, _event):
        painter = QPainter(self)
        painter.setFont(self.font())
        painter.setPen(self.palette().color(self.foregroundRole()))
        words = " ".join(self.text().split())
        shown = self.fontMetrics().elidedText(words, Qt.TextElideMode.ElideRight, self.width())
        painter.drawText(self.rect(), Qt.AlignmentFlag.AlignVCenter, shown)
