"""Crash and warning log (output/logs/app.log), so a failure leaves a trace.

Before this, an error inside a button handler printed to a console nobody was
looking at and the click simply did nothing.
"""

from __future__ import annotations

import faulthandler
import logging
import sys
import threading
import traceback
from logging.handlers import RotatingFileHandler

from PySide6.QtCore import QObject, QtMsgType, Signal, qInstallMessageHandler

from pipeline_paths import WORK_DIR

LOG_DIR = WORK_DIR / "logs"
LOG_PATH = LOG_DIR / "app.log"
AUDIO_DEVICE_LOST = "AUDCLNT_E_DEVICE_INVALIDATED"

log = logging.getLogger("shortsfactory")


class Diagnostics(QObject):
    """Signals, because Qt reports audio problems from its own threads."""

    error_reported = Signal(str)
    audio_device_lost = Signal()


diagnostics = Diagnostics()
_repeats: dict[str, int] = {}
_fault_file = None


def _on_exception(kind, value, trace):
    if issubclass(kind, KeyboardInterrupt):
        sys.__excepthook__(kind, value, trace)
        return
    text = "".join(traceback.format_exception(kind, value, trace))
    log.error("Unhandled error\n%s", text)
    if sys.stderr is not None:
        sys.stderr.write(text)
    diagnostics.error_reported.emit(f"{kind.__name__}: {value}")


def _on_qt_message(level, _context, message):
    if AUDIO_DEVICE_LOST in message:
        diagnostics.audio_device_lost.emit()
    # The same warning can arrive thousands of times a minute.
    count = _repeats[message] = _repeats.get(message, 0) + 1
    if count > 3 and count % 1000:
        return
    severe = level in (QtMsgType.QtCriticalMsg, QtMsgType.QtFatalMsg)
    log.log(logging.ERROR if severe else logging.INFO, "Qt: %s (seen %d)", message, count)


def install() -> None:
    global _fault_file
    LOG_DIR.mkdir(parents=True, exist_ok=True)
    handler = RotatingFileHandler(LOG_PATH, maxBytes=1_000_000, backupCount=3, encoding="utf-8")
    handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(message)s"))
    log.addHandler(handler)
    log.setLevel(logging.INFO)
    # Hard crashes (inside Qt or a codec) never reach Python's hook.
    _fault_file = (LOG_DIR / "hard_crash.log").open("a", encoding="utf-8")
    faulthandler.enable(_fault_file)
    sys.excepthook = _on_exception
    threading.excepthook = lambda args: _on_exception(
        args.exc_type, args.exc_value, args.exc_traceback
    )
    qInstallMessageHandler(_on_qt_message)
    log.info("ShortsFactory started")
