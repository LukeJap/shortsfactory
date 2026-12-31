"""BatchClipsMixin: the "Make Clips" button (round 7, item 5).

One button on the loaded source produces up to 10 finished Shorts into their own
folder. It wraps tools/batch_shorts.py as a QProcess -- it does not reimplement
it -- and streams the runner's output into a progress dialog. See
app/batch_launcher.py for the reasons behind the process hygiene.

The dialog is modal on purpose: pipeline_paths.py pins every intermediate to a
fixed global path, so nothing else may touch the pipeline while a batch runs.
The launchers that start without a click (transcript preload, emoji preview)
also check batch_is_running().
"""

from __future__ import annotations

import sys
import time
from dataclasses import replace
from pathlib import Path

from PySide6.QtCore import QObject, QProcess, QProcessEnvironment, Qt, QTimer, QUrl, Signal
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (
    QApplication,
    QDialog,
    QHBoxLayout,
    QLabel,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

import batch_launcher as launcher

from ..constants import ROOT
from ..helpers import confirm_message, counted, show_message
from ..panels.common import label
from ..panels.waves import WaveProgressBar

# How long to wait, after the runner's process tree is killed, for stragglers
# to exit before restoring the pinned files (a restore that races an in-flight
# render is simply overwritten).
SETTLE_SECONDS = 3.0


class BatchClipsRunner(QObject):
    """One batch run: snapshot -> QProcess -> (cancel: tree-kill) -> settle ->
    restore. Emits output lines, progress, and a final result dict."""

    output = Signal(str)
    progress = Signal(object)
    finished_run = Signal(dict)

    def __init__(
        self,
        parent: QObject,
        environment: QProcessEnvironment | None = None,
        output_dir: Path | None = None,
        command_builder=None,
    ):
        super().__init__(parent)
        # output_dir / command_builder are seams for tests; production uses the
        # real output/ and launcher.build_command().
        self._output_dir_state = output_dir or launcher.OUTPUT_DIR
        self._build_command = command_builder or launcher.build_command
        self.process = QProcess(self)
        self.process.setWorkingDirectory(str(ROOT))
        if environment is not None:
            self.process.setProcessEnvironment(environment)
        self.process.setProcessChannelMode(QProcess.ProcessChannelMode.MergedChannels)
        self.process.readyReadStandardOutput.connect(self._read_output)
        self.process.finished.connect(self._on_finished)
        self.process.errorOccurred.connect(self._on_error)
        self._parser = launcher.ProgressParser()
        self._pending = ""
        self._cancelled = False
        self._snapshot: list[str] = []
        self._ffmpeg_before: set[int] = set()
        self._backup_dir: Path | None = None
        self._out_dir: Path | None = None
        self._finished_emitted = True

    # -- state -------------------------------------------------------
    def is_running(self) -> bool:
        return self.process.state() != QProcess.ProcessState.NotRunning

    # -- lifecycle ---------------------------------------------------
    def start(self, source: Path, transcript: Path, count: int, out_dir: Path) -> bool:
        if self.is_running():
            return False
        self._out_dir = out_dir
        self._backup_dir = out_dir / launcher.RUN_SUBDIR_NAME / "state_backup"
        self._parser = launcher.ProgressParser()
        self._pending = ""
        self._cancelled = False
        self._finished_emitted = False
        self._snapshot = launcher.snapshot_state(self._backup_dir, self._output_dir_state)
        self._ffmpeg_before = launcher.running_pids()
        command = self._build_command(sys.executable, source, transcript, count, out_dir)
        self.process.start(command[0], command[1:])
        return True

    def cancel(self) -> None:
        """Kill the whole tree, not just batch_shorts.py. The finished signal
        that follows performs the settle-and-restore."""
        if not self.is_running():
            return
        self._cancelled = True
        pid = int(self.process.processId())
        if not launcher.kill_process_tree(pid):
            self.process.kill()

    # -- output ------------------------------------------------------
    def _read_output(self) -> None:
        data = bytes(self.process.readAllStandardOutput()).decode("utf-8", errors="replace")
        self._pending += data
        *lines, self._pending = self._pending.split("\n")
        for line in lines:
            self._emit_line(line)

    def _emit_line(self, line: str) -> None:
        line = line.rstrip("\r")
        if not line:
            return
        self.output.emit(line)
        # A copy: the parser mutates one object, and a listener must see the
        # state as of this line, not whatever it has become since.
        self.progress.emit(replace(self._parser.feed(line)))

    def _on_error(self, error) -> None:
        if error == QProcess.ProcessError.FailedToStart:
            self._on_finished(-1, QProcess.ExitStatus.CrashExit)

    def _on_finished(self, exit_code: int, _status) -> None:
        if self._finished_emitted:
            return
        self._finished_emitted = True
        if self._pending:
            self._emit_line(self._pending)
            self._pending = ""

        # Let anything the tree-kill (or a crash) left behind exit before
        # touching the pinned files.
        def left_behind() -> set[int]:
            return launcher.pids_mentioning(
                launcher.new_pids(self._ffmpeg_before, launcher.running_pids()),
                [self._output_dir_state, self._out_dir],
            )

        orphans = left_behind()
        deadline = time.monotonic() + SETTLE_SECONDS
        while orphans and time.monotonic() < deadline:
            time.sleep(0.2)
            orphans = left_behind()
        orphans_killed = 0
        if orphans and (self._cancelled or exit_code != 0):
            orphans_killed = launcher.kill_pids(orphans)
            time.sleep(0.3)

        restored = {"restored": [], "removed": []}
        restore_error = ""
        try:
            if self._backup_dir is not None:
                restored = launcher.restore_state(
                    self._backup_dir, self._snapshot, self._output_dir_state
                )
                launcher.remove_backup(self._backup_dir)
        except OSError as exc:
            restore_error = str(exc)

        progress = self._parser.progress
        if self._cancelled:
            status = "cancelled"
        elif exit_code == 0 and progress.ok:
            status = "completed"
        else:
            status = "failed"
        self.finished_run.emit(
            {
                "status": status,
                "exit_code": exit_code,
                "ok": progress.ok,
                "failed": progress.failed,
                "total": progress.total,
                "out_dir": str(self._out_dir) if self._out_dir else "",
                "orphans_found": len(orphans),
                "orphans_killed": orphans_killed,
                "restored": restored["restored"],
                "removed": restored["removed"],
                "restore_error": restore_error,
            }
        )


class BatchClipsDialog(QDialog):
    """Modal progress panel: stage label, progress bar, streamed log, Cancel."""

    cancel_requested = Signal()
    posts_requested = Signal()

    def __init__(self, parent: QWidget, count: int, out_dir: Path):
        super().__init__(parent)
        self.setWindowTitle(f"Making {counted(count, 'Short')}")
        self.setModal(True)
        self.setMinimumSize(640, 420)
        self._out_dir = out_dir
        self._asked_for = count
        self._running = True

        layout = QVBoxLayout(self)
        layout.setContentsMargins(28, 24, 28, 24)
        layout.setSpacing(14)
        layout.addWidget(label(self.windowTitle(), "Heading"))
        self.status_label = QLabel("Getting ready")
        self.status_label.setWordWrap(True)
        layout.addWidget(self.status_label)

        self.bar = WaveProgressBar()
        self.bar.setRange(0, 0)  # busy until the first scene is checked
        layout.addWidget(self.bar)

        self.log = QPlainTextEdit()
        self.log.setObjectName("Log")
        self.log.setReadOnly(True)
        self.log.setMaximumBlockCount(5000)
        layout.addWidget(self.log, 1)

        buttons = QHBoxLayout()
        buttons.addStretch()
        self.posts_button = QPushButton("Titles and descriptions")
        self.posts_button.setObjectName("Primary")
        self.posts_button.setVisible(False)
        self.posts_button.clicked.connect(self._show_posts)
        self.open_button = QPushButton("Open folder")
        self.open_button.setVisible(False)
        self.open_button.clicked.connect(self._open_folder)
        self.cancel_button = QPushButton("Cancel")
        self.cancel_button.clicked.connect(self._cancel_clicked)
        self.close_button = QPushButton("Close")
        self.close_button.setVisible(False)
        self.close_button.clicked.connect(self.accept)
        buttons.addWidget(self.open_button)
        buttons.addWidget(self.cancel_button)
        buttons.addWidget(self.close_button)
        buttons.addWidget(self.posts_button)
        layout.addLayout(buttons)

    # -- updates -----------------------------------------------------
    def append_line(self, line: str) -> None:
        if not line.startswith("  step "):  # the words above the bar say these
            self.log.appendPlainText(line)

    def set_progress(self, progress) -> None:
        self.status_label.setText(progress.label)
        share = progress.share_done(self._asked_for)
        if share:
            self.bar.setRange(0, 1000)
            self.bar.setValue(round(1000 * share))

    def show_result(self, result: dict) -> None:
        self._running = False
        self.cancel_button.setVisible(False)
        self.close_button.setVisible(True)
        self.posts_button.setVisible(result.get("ok", 0) > 0)
        self.open_button.setVisible(result.get("status") != "cancelled" or result.get("ok", 0) > 0)
        status = result["status"]
        if status == "completed":
            text = f"{counted(result['ok'], 'Short')} finished"
            if result["failed"]:
                text += f", {result['failed']} failed"
            text += "."
            if 0 < result["total"] < self._asked_for:
                text += (
                    f" The AI only found {counted(result['total'], 'good moment')} here "
                    "that don't overlap."
                )
            text += f"\n{result['out_dir']}"
        elif status == "cancelled":
            text = (
                f"Stopped. {counted(result['ok'], 'Short')} finished before that."
            )
        else:
            text = "Something went wrong. The last lines below say what."
        if result.get("restore_error"):
            text += (
                f"\nThe clip you were editing could not be put back: {result['restore_error']}"
            )
        else:
            text += "\nThe clip you were editing is back as you left it."
        self.bar.setRange(0, 1)
        self.bar.setValue(1 if status == "completed" else 0)
        self.status_label.setText(text)

    # -- interaction ---------------------------------------------------
    def _cancel_clicked(self) -> None:
        self.cancel_button.setEnabled(False)
        self.status_label.setText("Stopping and tidying up")
        self.cancel_requested.emit()

    def _show_posts(self) -> None:
        self.accept()
        self.posts_requested.emit()

    def _open_folder(self) -> None:
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(self._out_dir)))

    def reject(self) -> None:  # Esc / window close while running == Cancel
        if self._running:
            self._cancel_clicked()
            return
        super().reject()

    def closeEvent(self, event) -> None:
        if self._running:
            event.ignore()
            self._cancel_clicked()
            return
        super().closeEvent(event)


class BatchClipsMixin:

    def build_batch_clips_controls(self) -> QWidget:
        """Spinner (1-10, default 10) + button, placed under Find Best Clips."""
        frame = QWidget()
        row = QHBoxLayout(frame)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(8)

        self.batch_clips_spinbox = QSpinBox()
        self.batch_clips_spinbox.setFixedWidth(62)
        self.batch_clips_spinbox.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.batch_clips_spinbox.setRange(launcher.MIN_CLIPS, launcher.MAX_CLIPS)
        self.batch_clips_spinbox.setValue(launcher.MAX_CLIPS)
        self.batch_clips_spinbox.setToolTip("How many Shorts to make, 1 to 10.")
        self.batch_clips_spinbox.valueChanged.connect(self._update_batch_clips_button_text)

        self.batch_clips_button = QPushButton()
        self.batch_clips_button.setToolTip(
            "Finds the best clips and makes a finished Short of each one, "
            "in its own folder inside batches."
        )
        self.batch_clips_button.clicked.connect(self.start_batch_clips)

        row.addWidget(self.batch_clips_spinbox)
        row.addWidget(self.batch_clips_button, 1)
        self._update_batch_clips_button_text()

        self.batch_runner: BatchClipsRunner | None = None
        self.batch_dialog: BatchClipsDialog | None = None
        self.batch_state_timer = QTimer(self)
        self.batch_state_timer.setInterval(1000)
        self.batch_state_timer.timeout.connect(self.refresh_batch_clips_button)
        self.batch_state_timer.start()
        self.refresh_batch_clips_button()
        return frame

    def _update_batch_clips_button_text(self, *_args) -> None:
        count = self.batch_clips_spinbox.value()
        self.batch_clips_button.setText(f"Make {count} finished Short{'s' if count != 1 else ''}")

    # -- busy state --------------------------------------------------
    def batch_is_running(self) -> bool:
        runner = getattr(self, "batch_runner", None)
        return runner is not None and runner.is_running()

    def batch_blockers(self) -> list[str]:
        """Names of every other QProcess-backed action currently running.
        Scans the window's attributes rather than a hand-kept list, so a
        process added later is covered too."""
        runner = getattr(self, "batch_runner", None)
        own = runner.process if runner is not None else None
        names = []
        for name, value in vars(self).items():
            if (
                isinstance(value, QProcess)
                and value is not own
                and value.state() != QProcess.ProcessState.NotRunning
            ):
                names.append(name.replace("_process", "").replace("_", " "))
        return names

    def refresh_batch_clips_button(self) -> None:
        if not hasattr(self, "batch_clips_button"):
            return
        idle = not self.batch_is_running() and not self.batch_blockers()
        self.batch_clips_button.setEnabled(bool(self.video_path) and idle)
        self.batch_clips_spinbox.setEnabled(idle)

    # -- launch ------------------------------------------------------
    def start_batch_clips(self) -> None:
        if self.batch_is_running():
            return
        if not self.video_path:
            return

        blockers = self.batch_blockers()
        if blockers:
            show_message(
                self,
                QMessageBox.Icon.Information,
                "Make Clips",
                "Another action is still running (" + ", ".join(blockers) + ").\n"
                "Wait for it to finish, then try again. Make Clips never queues.",
            )
            return

        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        try:
            transcript = launcher.resolve_transcript_cache(
                self.video_path, self.current_transcription_quality()
            )
        finally:
            QApplication.restoreOverrideCursor()
        if transcript is None:
            show_message(
                self,
                QMessageBox.Icon.Information,
                "Make Clips",
                "Press Find the best clips first. ShortsFactory has to listen to "
                "the episode before it can make Shorts from it.",
            )
            return

        count = launcher.clamp_clip_count(self.batch_clips_spinbox.value())
        out_dir = launcher.new_batch_dir(self.video_path)
        confirmed = confirm_message(
            self,
            f"Make {counted(count, 'finished Short')}?",
            f"It takes about a minute or two for each one, and you can't edit until it's done. "
            f"The clip you're on now is saved and comes back afterwards.\n\n"
            f"They go in {out_dir}",
            yes="Make them",
        )
        if not confirmed:
            return

        if hasattr(self, "player"):
            self.player.pause()

        self.batch_runner = BatchClipsRunner(
            self, getattr(self, "subprocess_env", None)
        )
        self.batch_dialog = BatchClipsDialog(self, count, out_dir)
        self.batch_runner.output.connect(self.batch_dialog.append_line)
        self.batch_runner.progress.connect(self.batch_dialog.set_progress)
        self.batch_runner.finished_run.connect(self._batch_finished)
        self.batch_dialog.cancel_requested.connect(self.batch_runner.cancel)
        self.batch_dialog.posts_requested.connect(self.show_ready_to_post)

        if not self.batch_runner.start(self.video_path, transcript, count, out_dir):
            return
        self.refresh_batch_clips_button()
        self.batch_dialog.open()

    def _batch_finished(self, result: dict) -> None:
        if self.batch_dialog is not None:
            self.batch_dialog.show_result(result)
        if result["ok"]:
            self.note_new_posts(result["ok"])
        if hasattr(self, "render_log"):
            self.render_log.append(
                f"Make Clips {result['status']}: {result['ok']} rendered, "
                f"{result['failed']} failed. {result['out_dir']}"
            )
        self.refresh_batch_clips_button()

    def shutdown_batch_clips(self) -> None:
        """Called when the window closes: never leave a batch running headless."""
        runner = getattr(self, "batch_runner", None)
        if runner is not None and runner.is_running():
            runner.cancel()
            runner.process.waitForFinished(15000)
