"""Round 7, item 5: the Make Clips button and its guards, on the real window
(offscreen). The batch itself is never launched here -- see
test_batch_clips_runner.py for the process behaviour."""
from __future__ import annotations

import os
import sys

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PySide6.QtCore import QObject, Signal
from PySide6.QtWidgets import QApplication

import batch_launcher as launcher
from gui_app.main_window import ShortsFactoryWindow
from gui_app.mixins import batch_clips


@pytest.fixture()
def window():
    app = QApplication.instance() or QApplication([])
    win = ShortsFactoryWindow()
    app.processEvents()
    yield win
    win.batch_state_timer.stop()
    win.close()
    win.deleteLater()
    app.processEvents()


class FakeRunner(QObject):
    output = Signal(str)
    progress = Signal(object)
    finished_run = Signal(dict)
    instances: list = []

    def __init__(self, parent, environment=None, *args, **kwargs):
        super().__init__(parent)
        self.started_with = None
        self.cancelled = False
        self.running = False
        self.process = None
        FakeRunner.instances.append(self)

    def start(self, source, transcript, count, out_dir):
        self.started_with = (source, transcript, count, out_dir)
        self.running = True
        return True

    def is_running(self):
        return self.running

    def cancel(self):
        self.cancelled = True


class StubRunning:
    """Looks like a batch that is mid-run; cancel() ends it (window teardown
    calls shutdown_batch_clips())."""

    running = True

    class process:  # noqa: N801 - stands in for the QProcess attribute
        @staticmethod
        def waitForFinished(_ms):
            return True

    def is_running(self):
        return self.running

    def cancel(self):
        self.running = False


def _video(tmp_path):
    video = tmp_path / "episode.mp4"
    video.write_bytes(b"x")
    return video


def test_controls_default_to_ten_clips_and_track_the_spinner(window):
    assert (window.batch_clips_spinbox.minimum(), window.batch_clips_spinbox.maximum()) == (1, 10)
    assert window.batch_clips_spinbox.value() == 10
    assert window.batch_clips_button.text() == "Make 10 finished Shorts"

    window.batch_clips_spinbox.setValue(3)
    assert window.batch_clips_button.text() == "Make 3 finished Shorts"
    window.batch_clips_spinbox.setValue(1)
    assert window.batch_clips_button.text() == "Make 1 finished Short"


def test_button_is_disabled_without_a_source_and_while_another_action_runs(window, tmp_path):
    window.video_path = None
    window.refresh_batch_clips_button()
    assert not window.batch_clips_button.isEnabled()

    window.video_path = _video(tmp_path)
    window.refresh_batch_clips_button()
    assert window.batch_clips_button.isEnabled()

    window.emoji_preview_process.start(sys.executable, ["-c", "import time; time.sleep(30)"])
    try:
        assert window.emoji_preview_process.waitForStarted(10000)
        assert "emoji preview" in window.batch_blockers()
        window.refresh_batch_clips_button()
        assert not window.batch_clips_button.isEnabled()
        assert not window.batch_clips_spinbox.isEnabled()
    finally:
        window.emoji_preview_process.kill()
        window.emoji_preview_process.waitForFinished(10000)


def test_start_refuses_rather_than_queues_when_something_else_is_running(window, tmp_path, monkeypatch):
    window.video_path = _video(tmp_path)
    monkeypatch.setattr(batch_clips, "BatchClipsRunner", FakeRunner)
    FakeRunner.instances.clear()
    messages = []
    monkeypatch.setattr(batch_clips, "show_message", lambda *a, **k: messages.append(a[3]))
    window.analysis_process.start(sys.executable, ["-c", "import time; time.sleep(30)"])
    try:
        assert window.analysis_process.waitForStarted(10000)
        window.start_batch_clips()
    finally:
        window.analysis_process.kill()
        window.analysis_process.waitForFinished(10000)

    assert FakeRunner.instances == []
    assert messages and "never queues" in messages[0] and "analysis" in messages[0]


def test_no_transcript_explains_and_points_at_find_best_clips(window, tmp_path, monkeypatch):
    window.video_path = _video(tmp_path)
    monkeypatch.setattr(batch_clips, "BatchClipsRunner", FakeRunner)
    FakeRunner.instances.clear()
    monkeypatch.setattr(launcher, "resolve_transcript_cache", lambda *a, **k: None)
    messages = []
    monkeypatch.setattr(batch_clips, "show_message", lambda *a, **k: messages.append(a[3]))

    window.start_batch_clips()

    assert FakeRunner.instances == []
    assert "Find the best clips" in messages[0]


def test_declining_the_confirmation_launches_nothing(window, tmp_path, monkeypatch):
    window.video_path = _video(tmp_path)
    monkeypatch.setattr(batch_clips, "BatchClipsRunner", FakeRunner)
    FakeRunner.instances.clear()
    monkeypatch.setattr(launcher, "resolve_transcript_cache", lambda *a, **k: tmp_path / "t.json")
    monkeypatch.setattr(batch_clips, "confirm_message", lambda *a, **k: False)

    window.start_batch_clips()

    assert FakeRunner.instances == []
    assert window.batch_dialog is None


def test_confirmed_start_wraps_the_runner_with_the_spinner_count(window, tmp_path, monkeypatch):
    window.video_path = _video(tmp_path)
    window.batch_clips_spinbox.setValue(4)
    monkeypatch.setattr(batch_clips, "BatchClipsRunner", FakeRunner)
    FakeRunner.instances.clear()
    transcript = tmp_path / "cache.json"
    monkeypatch.setattr(launcher, "resolve_transcript_cache", lambda *a, **k: transcript)
    monkeypatch.setattr(launcher, "new_batch_dir", lambda source: tmp_path / "batches" / "run")
    monkeypatch.setattr(batch_clips, "confirm_message", lambda *a, **k: True)

    window.start_batch_clips()

    runner = FakeRunner.instances[0]
    assert runner.started_with == (window.video_path, transcript, 4, tmp_path / "batches" / "run")
    assert window.batch_dialog is not None and window.batch_dialog.isModal()
    assert window.batch_is_running()

    window.batch_dialog.cancel_button.click()
    assert runner.cancelled  # the dialog's Cancel reaches the runner

    result = {"status": "cancelled", "ok": 2, "failed": 0, "total": 4, "exit_code": 1,
              "out_dir": str(tmp_path), "orphans_found": 0, "orphans_killed": 0,
              "restored": [], "removed": [], "restore_error": ""}
    runner.running = False
    runner.finished_run.emit(result)
    assert "is back as you left it" in window.batch_dialog.status_label.text()
    assert window.batch_dialog.close_button.isVisibleTo(window.batch_dialog)
    window.batch_dialog.accept()


def test_everything_else_refuses_to_start_while_a_batch_runs(window, tmp_path, monkeypatch):
    window.video_path = _video(tmp_path)
    window.batch_runner = StubRunning()
    writes = []
    monkeypatch.setattr("gui_app.mixins.settings.write_render_settings", lambda payload: writes.append(payload))
    started = []
    for name in ("analysis_process", "sfx_process", "emoji_generate_process", "emoji_preview_process",
                 "render_process", "transcript_preload_process"):
        monkeypatch.setattr(getattr(window, name), "start", lambda *a, _n=name, **k: started.append(_n))
    window.find_best_clips()
    window.start_transcript_preload()
    window.generate_short()
    window.generate_sfx()
    window.generate_emoji()
    window.plan_emoji_preview()
    window.save_render_settings()
    window.load_video(tmp_path / "episode.mp4")

    assert started == []
    assert writes == []
    assert window.video_path == tmp_path / "episode.mp4"  # source was not swapped mid-batch
    # No launcher got as far as logging its own start line (find_best_clips
    # writes "Finding strong Short candidates..." before anything else).
    assert "Finding strong Short candidates" not in window.render_log.toPlainText()


def test_fewer_shorts_than_asked_for_is_explained(window, tmp_path):
    dialog = batch_clips.BatchClipsDialog(window, 10, tmp_path)
    result = {"status": "completed", "ok": 8, "failed": 0, "total": 8, "out_dir": str(tmp_path)}
    dialog.show_result(result)
    assert "only found 8 good moments" in dialog.status_label.text()
    dialog.show_result({**result, "ok": 10, "total": 10})
    assert "only found" not in dialog.status_label.text()


def test_the_window_shows_the_step_and_keeps_moving_within_a_short(window, tmp_path):
    dialog = batch_clips.BatchClipsDialog(window, 3, tmp_path)
    parser = launcher.ProgressParser()

    for line in ('[1/3] rendering 00:00:01.000 -> 00:00:40.000 "Big Lie"',
                 "  step 68%: adding captions and emojis"):
        dialog.append_line(line)
        dialog.set_progress(parser.feed(line))

    assert dialog.status_label.text().endswith("Adding captions and emojis...")
    assert 0 < dialog.bar.value() < dialog.bar.maximum()
    assert "step 68%" not in dialog.log.toPlainText()
