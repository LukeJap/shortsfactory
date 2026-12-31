"""UploadingMixin: signing in to YouTube and sending videos there.

Both happen in the background. Nothing here starts by itself: an upload only
begins from the button in the upload window (panels/upload.py).
"""

from __future__ import annotations

import threading
from pathlib import Path

from PySide6.QtCore import QObject, Qt, Signal

import youtube_account
import youtube_upload
from youtube_account import YouTubeProblem

from ..diagnostics import log
from ..panels.upload import UploadWindow

CLOSING_SECONDS = 3


class YouTubeWorker(QObject):
    """One thing at a time, away from the window."""

    progress = Signal(str, float)  # the video, and how much of it is there
    sent = Signal(str, object, str)  # the video, what was written down, or a problem
    finished = Signal(str, object, str)  # what it was, its result, or a problem

    def __init__(self, parent=None):
        super().__init__(parent)
        self.doing = ""
        self.sign_in_ended = False
        self.stop = threading.Event()
        self._thread: threading.Thread | None = None

    def start(self, name: str, work) -> bool:
        if self.doing:
            return False
        self.doing = name
        self.stop = threading.Event()

        def run():
            result, problem = None, ""
            try:
                result = work(self.stop)
            except YouTubeProblem as exc:
                problem = str(exc)
                self.sign_in_ended = self.sign_in_ended or exc.sign_in
            except Exception as exc:
                log.exception("YouTube: %s failed", name)
                problem = f"Something went wrong ({type(exc).__name__})."
            self._tell(self.finished, name, result, problem)

        self._thread = threading.Thread(target=run, daemon=True, name=f"youtube {name}")
        self._thread.start()
        return True

    def _tell(self, signal, *what) -> None:
        try:
            signal.emit(*what)
        except RuntimeError:
            pass  # the app was closed meanwhile

    def send_all(self, account, jobs, records, stop) -> None:
        for job in jobs:
            video = str(job.video)
            saved, problem, give_up = None, "", None
            try:
                saved = youtube_upload.upload(
                    account, job, records, stop=stop,
                    progress=lambda part, video=video: self._tell(self.progress, video, part),
                )
            except YouTubeProblem as exc:
                problem, give_up = str(exc), exc if exc.stop else None
            except OSError as exc:
                log.exception("YouTube: an upload failed")
                problem = f"The video couldn't be read ({type(exc).__name__})."
            self._tell(self.sent, video, saved, problem)
            if give_up is not None:
                raise give_up

    def close(self) -> None:
        """When the app closes. A half-sent video carries on next time."""
        self.stop.set()
        if self._thread is not None:
            self._thread.join(CLOSING_SECONDS)


class UploadingMixin:

    def init_uploading(self):
        self.upload_window = None
        self.youtube = YouTubeWorker(self)
        self.youtube_account = youtube_account.load()
        self.upload_records = youtube_upload.Records()
        queued = Qt.ConnectionType.QueuedConnection
        self.youtube.progress.connect(self._upload_moved, queued)
        self.youtube.sent.connect(self._upload_sent, queued)
        self.youtube.finished.connect(self._youtube_finished, queued)

    def show_upload(self, video: Path):
        if self.upload_window is None:
            self.upload_window = UploadWindow(self)
        self.upload_window.open_for(video)

    def upload_of(self, video: Path) -> dict | None:
        """What is known about this video on the channel that's connected."""
        account = self.youtube_account
        return self.upload_records.of(video, account.channel_id) if account else None

    # ------------------------------------------------- the account

    def connect_youtube(self, client: dict):
        self.youtube.start(
            "sign in", lambda stop: youtube_account.sign_in(client, cancelled=stop)
        )

    def disconnect_youtube(self):
        account = self.youtube_account
        if account is not None and self.youtube.start(
            "sign out", lambda _stop: youtube_account.sign_out(account)
        ):
            self.youtube_account = None

    # ------------------------------------------------- uploading

    def start_uploads(self, jobs) -> bool:
        account, records = self.youtube_account, self.upload_records
        if account is None or not jobs:
            return False
        return self.youtube.start(
            "upload", lambda stop: self.youtube.send_all(account, jobs, records, stop)
        )

    def look_at_uploads(self):
        """Which ones are public now, and did YouTube refuse any."""
        account, records = self.youtube_account, self.upload_records
        if account is not None and records.on_youtube(account.channel_id):
            self.youtube.start("look", lambda _stop: youtube_upload.look_again(account, records))

    def _upload_moved(self, video: str, part: float):
        if self.upload_window is not None:
            self.upload_window.show_progress(Path(video), part)

    def _upload_sent(self, video: str, saved, problem: str):
        if self.upload_window is not None:
            self.upload_window.show_sent(Path(video), saved, problem)
        self._refresh_posts()

    def _youtube_finished(self, name: str, result, problem: str):
        self.youtube.doing = ""
        if name == "sign in" and result is not None:
            try:
                result.save()
                self.youtube_account = result
                self.youtube.sign_in_ended = False
            except OSError as exc:
                problem = f"The sign-in couldn't be saved: {exc}"
        if self.upload_window is not None:
            self.upload_window.finished(name, problem)
        if name != "upload":
            self._refresh_posts()

    def _refresh_posts(self):
        if self.post_window is not None and self.post_window.isVisible():
            self.post_window.show_uploads()
