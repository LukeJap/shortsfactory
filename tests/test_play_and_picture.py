"""Play always starts, sound never runs alone, and nothing covers the preview."""

from __future__ import annotations

from PySide6.QtCore import QCoreApplication, QEvent, QPointF, Qt
from PySide6.QtGui import QMouseEvent
from PySide6.QtMultimedia import QMediaPlayer
from PySide6.QtWidgets import QApplication, QPushButton, QWidget

from gui_app.main_window import ShortsFactoryWindow
from gui_app.mixins.playback import PlaybackMixin

State = QMediaPlayer.PlaybackState


class _Player:
    def __init__(self):
        self.state = State.PausedState
        self.position = 0

    def playbackState(self):
        return self.state

    def setPosition(self, position):
        self.position = position

    def play(self):
        self.state = State.PlayingState

    def pause(self):
        self.state = State.PausedState


class _Window(PlaybackMixin):
    def __init__(self):
        self.player = _Player()
        self.audio_output = type("Output", (), {"setMuted": lambda *_: None})()
        self.paused_seek_refresh_pending = False
        self.streams_stopped = 0

    def update_native_preview_audio_mute(self):
        pass

    def stop_standard_pitch_preview(self):
        self.streams_stopped += 1


def _click_later(button):
    middle = QPointF(button.rect().center())
    left, none = Qt.MouseButton.LeftButton, Qt.MouseButton.NoButton
    for kind, held in ((QEvent.Type.MouseButtonPress, left), (QEvent.Type.MouseButtonRelease, none)):
        QCoreApplication.postEvent(
            button,
            QMouseEvent(
                kind, middle, button.mapToGlobal(middle), left, held,
                Qt.KeyboardModifier.NoModifier,
            ),
        )


def test_a_play_click_during_the_picture_refresh_still_plays():
    app = QApplication.instance() or QApplication([])
    window = _Window()
    button = QPushButton("Play")
    button.show()

    def play():
        window.paused_seek_refresh_pending = False
        window.player.play()

    button.clicked.connect(play)
    _click_later(button)
    window._apply_player_seek(4000)
    app.processEvents()
    assert window.player.state == State.PlayingState


def test_the_sound_stream_stops_whenever_the_picture_does():
    window = _Window()
    window.silence_when_not_playing(State.PlayingState)
    assert window.streams_stopped == 0
    window.silence_when_not_playing(State.PausedState)
    window.silence_when_not_playing(State.StoppedState)
    assert window.streams_stopped == 2


def test_the_window_listens_for_the_picture_stopping(monkeypatch):
    app = QApplication.instance() or QApplication([])
    stopped = []
    monkeypatch.setattr(
        ShortsFactoryWindow, "stop_standard_pitch_preview", lambda self: stopped.append(1)
    )
    window = ShortsFactoryWindow()
    stopped.clear()
    window.player.playbackStateChanged.emit(State.PausedState)
    assert stopped
    window.close()
    app.processEvents()


def test_windows_never_draws_the_raw_video_over_the_preview():
    app = QApplication.instance() or QApplication([])
    window = ShortsFactoryWindow()
    kinds = {type(widget).__name__ for widget in window.findChildren(QWidget)}
    assert "QVideoWidget" not in kinds
    assert window.player.videoSink() is window.video_widget.videoSink()
    window.close()
    app.processEvents()
