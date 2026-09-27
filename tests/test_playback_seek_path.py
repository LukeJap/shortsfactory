from __future__ import annotations

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication, QListWidgetItem

from gui_app.main_window import ShortsFactoryWindow


def _window():
    app = QApplication.instance() or QApplication([])
    window = ShortsFactoryWindow()
    app.processEvents()
    return app, window


def _close(app, window):
    window.close()
    window.deleteLater()
    app.processEvents()


def test_transcript_click_goes_through_the_single_seek_path():
    app, window = _window()
    try:
        seeks = []
        window._apply_player_seek = seeks.append
        item = QListWidgetItem("line")
        item.setData(Qt.ItemDataRole.UserRole, 12_345)

        window.transcript_item_clicked(item)

        assert seeks == [12_345]
    finally:
        _close(app, window)


def test_seek_video_delegates_to_the_shared_transport():
    app, window = _window()
    try:
        seeks = []
        window._apply_player_seek = seeks.append
        window.seek_video(777)
        assert seeks == [777]
    finally:
        _close(app, window)


def test_mode_switch_restarts_the_pitch_preview():
    app, window = _window()
    try:
        calls = []
        window.schedule_standard_pitch_preview_restart = lambda: calls.append("restart")

        window.set_recap_mode("recap")
        window.set_recap_mode("standard")

        assert calls == ["restart", "restart"]
    finally:
        _close(app, window)
