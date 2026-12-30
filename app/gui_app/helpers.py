"""
Small utility functions shared across gui_app mixins: time-code formatting
(format_time/format_precise_time family), transcript-text helpers (e.g.
detecting generic AI-editor phrasing via GENERIC_EDITOR_PHRASES), and
show_message, the one Qt-widget helper here -- every mixin's message-box
popups go through it so long text always wraps instead of clipping.
"""

from __future__ import annotations

import queue
import re
import threading

from PySide6.QtCore import QEventLoop, Qt, QTimer
from PySide6.QtWidgets import (
    QDialog,
    QLabel,
    QMessageBox,
    QProgressBar,
    QVBoxLayout,
    QWidget,
)

from .constants import GENERIC_EDITOR_PHRASES


def format_clock(milliseconds: int) -> str:
    """0:42, 12:05 or 1:02:05, as people write it."""
    seconds = max(0, int(milliseconds)) // 1000
    hours, minutes = seconds // 3600, seconds // 60 % 60
    if hours:
        return f"{hours}:{minutes:02d}:{seconds % 60:02d}"
    return f"{minutes}:{seconds % 60:02d}"


def show_message(parent, icon, title, text, *, detail=None):
    box = QMessageBox(parent)
    box.setIcon(icon)
    box.setWindowTitle(title)
    box.setText(text)
    if detail:
        box.setInformativeText(detail)
    label = box.findChild(QLabel, "qt_msgbox_label")
    if label is not None:
        label.setWordWrap(True)
    return box.exec()


def confirm_message(parent, title, text) -> bool:
    """Ok/Cancel question in the same word-wrapped, app-styled box as
    show_message(). True only when the user picks Ok."""
    box = QMessageBox(parent)
    box.setIcon(QMessageBox.Icon.Question)
    box.setWindowTitle(title)
    box.setText(text)
    box.setStandardButtons(
        QMessageBox.StandardButton.Ok | QMessageBox.StandardButton.Cancel
    )
    box.setDefaultButton(QMessageBox.StandardButton.Cancel)
    label = box.findChild(QLabel, "qt_msgbox_label")
    if label is not None:
        label.setWordWrap(True)
    return box.exec() == QMessageBox.StandardButton.Ok


class _WaitBox(QDialog):
    """Cannot be dismissed: the work behind it cannot be stopped halfway."""

    def __init__(self, parent, text: str):
        super().__init__(parent)
        self.setWindowTitle("ShortsFactory")
        self.setWindowFlag(Qt.WindowType.WindowCloseButtonHint, False)
        self.setModal(True)
        self.setMinimumWidth(380)
        label = QLabel(text)
        label.setWordWrap(True)
        bar = QProgressBar()
        bar.setRange(0, 0)
        bar.setTextVisible(False)
        layout = QVBoxLayout(self)
        layout.addWidget(label)
        layout.addWidget(bar)

    def reject(self):
        pass

    def closeEvent(self, event):
        event.ignore()


def run_with_wait_box(parent, text: str, work, on_message=None):
    """Return work(say) without freezing the window, or raise what it raised.

    ``work`` runs in a thread and must not touch any widget; ``say(message)``
    hands text back to ``on_message`` in the window's own thread. The box blocks
    clicks meanwhile, so nothing else can start on the same files.
    """
    show = on_message or (lambda _message: None)
    if not isinstance(parent, QWidget):
        return work(show)

    messages: queue.SimpleQueue = queue.SimpleQueue()
    outcome: dict = {}

    def run():
        try:
            outcome["result"] = work(messages.put)
        except BaseException as exc:  # handed to the caller below
            outcome["error"] = exc

    thread = threading.Thread(target=run, daemon=True)
    box = _WaitBox(parent, text)
    loop = QEventLoop()

    def poll():
        finished = not thread.is_alive()
        while not messages.empty():
            show(messages.get())
        if finished:
            loop.quit()

    timer = QTimer()
    timer.timeout.connect(poll)
    timer.start(30)
    box.show()
    thread.start()
    loop.exec()
    timer.stop()
    box.done(0)
    box.deleteLater()
    if "error" in outcome:
        raise outcome["error"]
    return outcome["result"]


def format_time(milliseconds: int) -> str:
    seconds = max(0, milliseconds // 1000)

    hours = seconds // 3600
    minutes = (seconds % 3600) // 60
    remaining_seconds = seconds % 60

    if hours:
        return f"{hours:02d}:{minutes:02d}:{remaining_seconds:02d}"

    return f"{minutes:02d}:{remaining_seconds:02d}"


def format_precise_time(milliseconds: int) -> str:
    milliseconds = max(
        0,
        int(
            milliseconds
        ),
    )
    total_seconds = milliseconds // 1000
    millis = milliseconds % 1000
    hours = total_seconds // 3600
    minutes = (
        total_seconds
        % 3600
    ) // 60
    seconds = total_seconds % 60

    if hours:
        return f"{hours:02d}:{minutes:02d}:{seconds:02d}.{millis:03d}"

    return f"{minutes:02d}:{seconds:02d}.{millis:03d}"


def format_card_time(milliseconds: int) -> str:
    seconds = max(
        0.0,
        milliseconds / 1000,
    )
    hours = int(
        seconds
        // 3600
    )
    minutes = int(
        (
            seconds
            % 3600
        )
        // 60
    )
    remaining = seconds % 60
    if hours:
        return f"{hours:02d}:{minutes:02d}:{remaining:04.1f}"
    return f"{minutes:02d}:{remaining:04.1f}"


def is_generic_editor_text(text: str) -> bool:
    normalized = " ".join(
        str(
            text
            or ""
        ).lower().split()
    )
    if not normalized:
        return True
    return any(
        phrase in normalized
        for phrase in GENERIC_EDITOR_PHRASES
    )


def transcript_excerpt(
    text: str,
    max_words: int = 12,
) -> str:
    clean = " ".join(
        str(
            text
            or ""
        ).split()
    )
    if not clean:
        return ""
    pieces = re.split(
        r"(?<=[.!?])\s+",
        clean,
    )
    source = pieces[0].strip(
        " \"'"
    )
    words = source.split()
    if len(
        words
    ) > max_words:
        source = " ".join(
            words[:max_words]
        ).rstrip(
            ".,;:"
        )
    return source.strip()


def timestamp_to_seconds(value: str) -> float | None:
    text = str(value or "").strip()

    if not text:
        return None

    try:
        parts = text.replace(",", ".").split(":")

        if len(parts) == 3:
            return (
                int(parts[0]) * 3600
                + int(parts[1]) * 60
                + float(parts[2])
            )

        if len(parts) == 2:
            return (
                int(parts[0]) * 60
                + float(parts[1])
            )

        return float(text)

    except (TypeError, ValueError):
        return None


def counted(number: int, thing: str) -> str:
    """Say "1 clip", "7 clips"."""
    return f"{number} {thing}" + ("" if number == 1 else "s")
