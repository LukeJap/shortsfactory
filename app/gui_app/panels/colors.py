"""The Colors window: change any colour of the app and watch it change.

It is always drawn in the dark look's starting colours, never in the ones being
edited, so making the app unreadable can't also hide the way back.
"""

from __future__ import annotations

import re

from PySide6.QtCore import QPointF, QRectF, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QLinearGradient, QPainter, QPen
from PySide6.QtWidgets import QButtonGroup, QDialog, QLineEdit, QPushButton, QWidget

from .. import theme
from ..style import stylesheet
from .common import button, column, label, line, page, row

FIXED = theme.PALETTES["dark"]
WIDTH = 420
MARGIN = 22

GROUPS = (
    ("Words", (
        ("ink", "Main words and icons"),
        ("soft", "Quieter words"),
        ("link", "Outlined buttons and word buttons"),
        ("warn", "Warnings and Remove"),
    )),
    ("Backgrounds", (
        ("bg", "The whole window"),
        ("well", "Boxes you type in"),
        ("lane", "Empty timeline rows"),
        ("selection", "Chosen line"),
        ("chosen", "Chosen clip in the list"),
        ("on_chosen", "Words on the chosen clip"),
        ("line", "Lines between areas"),
    )),
    ("Buttons and sliders", (
        ("action", "Export"),
        ("on_action", "Words on Export"),
        ("main", "Play and other solid buttons"),
        ("on_main", "Words on solid buttons"),
        ("edge", "Start here, End here, clip ends"),
        ("on_edge", "Words on Start here, End here"),
        ("slide", "Sliders and switches"),
        ("track", "Sliders and switches, empty part"),
        ("knob", "Slider knob"),
        ("tab", "Line under the open tab"),
        ("handle", "Corners that resize captions"),
    )),
    ("Timeline", (
        ("video", "Clip"),
        ("playhead", "Playing position"),
        ("cut", "Line under cut-out parts"),
        ("sound", "Sounds"),
        ("emoji", "Emoji"),
        ("visual", "Movement"),
        ("narrator", "Narrator"),
        ("clip_ink", "Words on those blocks"),
    )),
)


class ColorSquare(QWidget):
    """Left to right is how strong the colour is, top to bottom how light."""

    moved = Signal(bool)  # True once the mouse is let go

    def __init__(self):
        super().__init__()
        self.hue = self.strength = self.light = 0.0
        self.setFixedHeight(150)
        self.setCursor(Qt.CursorShape.CrossCursor)

    def _follow(self, event, settled: bool) -> None:
        self.strength = min(1.0, max(0.0, event.position().x() / max(1, self.width() - 1)))
        self.light = 1 - min(1.0, max(0.0, event.position().y() / (self.height() - 1)))
        self.update()
        self.moved.emit(settled)

    def mousePressEvent(self, event):
        self._follow(event, False)

    def mouseMoveEvent(self, event):
        self._follow(event, False)

    def mouseReleaseEvent(self, event):
        self._follow(event, True)

    def paintEvent(self, _event):
        painter = QPainter(self)
        across = QLinearGradient(0, 0, self.width(), 0)
        across.setColorAt(0, QColor("#FFFFFF"))
        across.setColorAt(1, QColor.fromHsvF(self.hue, 1, 1))
        painter.fillRect(self.rect(), across)
        down = QLinearGradient(0, 0, 0, self.height())
        down.setColorAt(0, QColor(0, 0, 0, 0))
        down.setColorAt(1, QColor(0, 0, 0))
        painter.fillRect(self.rect(), down)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        spot = QPointF(self.strength * self.width(), (1 - self.light) * self.height())
        painter.setPen(QPen(QColor("#000000"), 4))
        painter.drawEllipse(spot, 8, 8)
        painter.setPen(QPen(QColor("#FFFFFF"), 2))
        painter.drawEllipse(spot, 8, 8)


class HueBar(QWidget):
    moved = Signal(bool)

    def __init__(self):
        super().__init__()
        self.hue = 0.0
        self.setFixedHeight(24)
        self.setCursor(Qt.CursorShape.CrossCursor)

    def _follow(self, event, settled: bool) -> None:
        self.hue = min(0.9999, max(0.0, event.position().x() / max(1, self.width() - 1)))
        self.update()
        self.moved.emit(settled)

    def mousePressEvent(self, event):
        self._follow(event, False)

    def mouseMoveEvent(self, event):
        self._follow(event, False)

    def mouseReleaseEvent(self, event):
        self._follow(event, True)

    def paintEvent(self, _event):
        painter = QPainter(self)
        rainbow = QLinearGradient(0, 0, self.width(), 0)
        for step in range(7):
            rainbow.setColorAt(step / 6, QColor.fromHsvF(min(0.9999, step / 6), 1, 1))
        painter.fillRect(self.rect(), rainbow)
        x = self.hue * self.width()
        painter.fillRect(QRectF(x - 4, 0, 8, self.height()), QColor("#000000"))
        painter.fillRect(QRectF(x - 2, 0, 4, self.height()), QColor("#FFFFFF"))


class ColorRow(QPushButton):
    """A part of the app and the colour it has now."""

    def __init__(self, words: str):
        super().__init__(words)
        self.value = "#000000"
        self.setCheckable(True)
        self.setFixedHeight(42)
        self.setCursor(Qt.CursorShape.PointingHandCursor)

    def paintEvent(self, _event):
        painter = QPainter(self)
        if self.isChecked():
            painter.fillRect(self.rect(), QColor(FIXED.selection))
        elif self.underMouse() or self.hasFocus():
            painter.fillRect(self.rect(), QColor(FIXED.well))
        patch = QRectF(MARGIN, 8, 40, 26)
        painter.fillRect(patch, QColor(self.value))
        painter.setPen(QColor(FIXED.ink if self.isChecked() else FIXED.track))
        painter.drawRect(patch)
        painter.setPen(QColor(FIXED.ink))
        painter.setFont(self.font())
        painter.drawText(
            QRectF(MARGIN + 54, 0, self.width() - MARGIN - 60, self.height()),
            Qt.AlignmentFlag.AlignVCenter,
            self.text(),
        )


class ColorWindow(QDialog):
    def __init__(self, win):
        # No parent: a child would be restyled along with the app on every change.
        super().__init__(None, Qt.WindowType.Tool)
        self.setAttribute(Qt.WidgetAttribute.WA_QuitOnClose, False)
        self._win = win
        self._before: list[dict] = []  # for Undo
        self._chosen: tuple = ("ink", 0)
        self._rows: dict[tuple, tuple[ColorRow, QPushButton]] = {}
        self.setWindowTitle("Colors")
        self.setStyleSheet(stylesheet(FIXED))
        self.setFixedWidth(WIDTH)

        self._note = label("", "Soft", wrap=True)
        self.square, self.bar = ColorSquare(), HueBar()
        self.square.moved.connect(self._picked)
        self.bar.moved.connect(self._hue_picked)
        self.code = QLineEdit()
        self.code.setMaxLength(7)
        self.code.setFixedWidth(120)
        self.code.setToolTip("The color's code. Paste one here to use it.")
        self.code.textEdited.connect(self._typed)
        self._name = label("", "Strong")
        top = column(
            self._note, self.square, self.bar, row(self._name, None, self.code),
            margins=(MARGIN, 16, MARGIN, 14), spacing=12,
        )

        self._scroll, self._list = page()
        self._list.setContentsMargins(0, 6, 0, 14)
        self._list.setSpacing(0)
        self.undo_button = button("Undo", "Quiet", self.undo)
        self.reset_button = button("Put everything back", "Quiet", self.reset)
        foot = row(
            self.undo_button, self.reset_button, None, button("Done", "Primary", self.close),
            margins=(MARGIN, 12, MARGIN, 12), spacing=8,
        )
        self.setLayout(column(top, line(), self._scroll, line(), foot))
        self.layout().setStretch(2, 1)
        for choice in self.findChildren(QPushButton):
            choice.setAutoDefault(False)  # Enter in the code box is not "Undo"
        self.refresh()

    # ------------------------------------------------- the list

    def refresh(self) -> None:
        """Rebuild for the look in use."""
        where = self._scroll.verticalScrollBar().value()
        body = QWidget()
        body.setObjectName("Page")
        self._list = column(margins=(0, 6, 0, 14))
        body.setLayout(self._list)
        self._rows = {}
        self._group = QButtonGroup(body)
        for title, parts in GROUPS:
            self._heading(title)
            for name, words in parts:
                self._add_row((name, 0), words)
        self._heading("Waves")
        waves = theme.colors().waves
        for index in range(len(waves)):
            words = "Wave color" if len(waves) == 1 else f"Wave color {index + 1}"
            self._add_row(("waves", index), words)
        if len(waves) < theme.MOST_WAVES:
            self.add_wave_button = button("Add another wave color", "", self.add_wave)
            self.add_wave_button.setAutoDefault(False)
            self._list.addLayout(row(self.add_wave_button, None, margins=(MARGIN, 8, MARGIN, 4)))
        self._list.addStretch(1)
        self._scroll.setWidget(body)
        body.setAutoFillBackground(False)
        QTimer.singleShot(0, lambda: self._scroll.verticalScrollBar().setValue(where))
        look = "Dark" if theme.look() == "dark" else "Light"
        self._note.setText(
            f"Pick a part below, then its color. These belong to the {look} look and are "
            "saved as you go."
        )
        if self._chosen not in self._rows:
            self._chosen = ("waves", 0)
        self.choose(self._chosen)

    def _heading(self, words: str) -> None:
        self._list.addLayout(row(label(words, "Strong"), None, margins=(MARGIN, 16, MARGIN, 6)))

    def _add_row(self, part: tuple, words: str) -> None:
        entry = ColorRow(words)
        entry.setAutoDefault(False)
        entry.clicked.connect(lambda _checked=False: self.choose(part))
        self._group.addButton(entry)
        extra = part[0] == "waves" and part[1] > 0
        back = button("Remove" if extra else "Put back", "Link", lambda: self.put_back(part))
        back.setAutoDefault(False)
        self._rows[part] = (entry, back)
        self._list.addLayout(row(entry, back, margins=(0, 0, MARGIN, 0), spacing=6))
        self._list.itemAt(self._list.count() - 1).layout().setStretch(0, 1)

    def value(self, part: tuple) -> str:
        now = getattr(theme.colors(), part[0])
        return now[part[1]] if part[0] == "waves" else now

    def choose(self, part: tuple) -> None:
        self._chosen = part
        self._rows[part][0].setChecked(True)
        self._name.setText(self._rows[part][0].text())
        self._name.setMaximumWidth(WIDTH - 2 * MARGIN - 130)
        self._show_values()
        self._aim(self.value(part))
        QTimer.singleShot(0, lambda: self._bring_into_view(part))

    def _bring_into_view(self, part: tuple) -> None:
        if part in self._rows:  # the list may have been rebuilt since
            self._scroll.ensureWidgetVisible(self._rows[part][0], 0, 10)

    def _show_values(self) -> None:
        start = theme.PALETTES[theme.look()]
        for part, (entry, back) in self._rows.items():
            entry.value = self.value(part)
            entry.update()
            if part[0] != "waves":
                back.setVisible(entry.value != getattr(start, part[0]))
            elif part[1] == 0:
                back.setVisible(entry.value != start.waves[0])
        self.undo_button.setEnabled(bool(self._before))
        self.reset_button.setEnabled(theme.look() in theme.changes())

    def _aim(self, value: str) -> None:
        """Put the picker on a colour. Greys keep the hue that was there."""
        color = QColor(value)
        if color.hsvHueF() >= 0 and color.hsvSaturationF() > 0:
            self.bar.hue = self.square.hue = min(0.9999, color.hsvHueF())
        if color.valueF() > 0:
            self.square.strength = color.hsvSaturationF()
        self.square.light = color.valueF()
        if self.code.text().upper() != value.upper():
            self.code.setText(value)
        self.square.update()
        self.bar.update()

    # ------------------------------------------------- changing colours

    def _remember(self) -> None:
        now = theme.changes()
        if not self._before or self._before[-1] != now:
            self._before = [*self._before[-49:], now]

    def _use(self, value: str, settled: bool) -> None:
        name, index = self._chosen
        if name == "waves":
            waves = list(theme.colors().waves)
            waves[index] = value
            theme.change("waves", waves)
        else:
            theme.change(name, value)
        self._show_values()
        self._win.show_colors(settled)

    def _hue_picked(self, settled: bool) -> None:
        """Black, grey and white have no hue to change, so give them some colour first."""
        self.square.strength = max(self.square.strength, 0.35)
        self.square.light = max(self.square.light, 0.35)
        self._picked(settled)

    def _picked(self, settled: bool) -> None:
        if not getattr(self, "_dragging", False):
            self._remember()
        self._dragging = not settled
        self.square.hue = self.bar.hue
        self.square.update()
        value = QColor.fromHsvF(self.bar.hue, self.square.strength, self.square.light).name().upper()
        self.code.setText(value)
        self._use(value, settled)

    def _typed(self, words: str) -> None:
        code = "#" + words.strip().lstrip("#").upper()
        if re.fullmatch(r"#[0-9A-F]{6}", code) and code != self.value(self._chosen):
            self._remember()
            self._use(code, True)
            self._aim(code)

    def put_back(self, part: tuple) -> None:
        """One colour as it started, or one extra wave colour gone."""
        self._remember()
        name, index = part
        if name != "waves":
            theme.change(name, None)
        else:
            waves = list(theme.colors().waves)
            if index:
                del waves[index]
            else:
                waves[0] = theme.PALETTES[theme.look()].waves[0]
            theme.change("waves", waves)
        self._chosen = part
        self._changed()

    def add_wave(self) -> None:
        self._remember()
        waves = list(theme.colors().waves)
        last = QColor(waves[-1])
        hue = (max(0.0, last.hsvHueF()) + 0.09) % 1  # a neighbour on the rainbow bar
        fresh = QColor.fromHsvF(hue, max(0.6, last.hsvSaturationF()), max(0.7, last.valueF()))
        theme.change("waves", [*waves, fresh.name().upper()])
        self._chosen = ("waves", len(waves))
        self._changed()

    def reset(self) -> None:
        self._remember()
        rest = theme.changes()
        rest.pop(theme.look(), None)
        theme.set_changes(rest)
        self._changed()

    def undo(self) -> None:
        if self._before:
            theme.set_changes(self._before.pop())
            self._changed()

    def _changed(self) -> None:
        self._win.show_colors(True)
        QTimer.singleShot(0, self.refresh)  # not while one of its buttons is being clicked


def show(win) -> None:
    """Open it over the video, which has none of these colours in it."""
    window = win.color_window
    if window is None:
        window = win.color_window = ColorWindow(win)
    window.refresh()
    if not window.isVisible():
        frame = win.frameGeometry()
        tall = min(860, frame.height() - 120)
        window.resize(WIDTH, tall)
        window.move(frame.right() - WIDTH - 20, frame.top() + 100)
    window.winId()  # so there is a window to attach
    window.windowHandle().setTransientParent(win.windowHandle())  # stays above the app
    window.show()
    window.raise_()
