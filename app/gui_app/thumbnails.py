"""Small upright pictures of moments in a video, made in the background.

One FFmpeg at a time, and each picture is kept on disk, so a list only waits
for its pictures once.
"""

from __future__ import annotations

import hashlib
from collections import deque
from pathlib import Path

from PySide6.QtCore import QObject, QProcess
from PySide6.QtGui import QPixmap

from pipeline_paths import WORK_DIR

FOLDER = WORK_DIR / "thumbnails"
HEIGHT = 222  # three times its size in the list, for sharp screens
WIDTH = 126


class Thumbnails(QObject):
    def __init__(self, parent=None):
        super().__init__(parent)
        self._waiting: deque = deque()
        self._job = None
        self._process = QProcess(self)
        self._process.finished.connect(self._finished)
        self._process.errorOccurred.connect(self._failed)

    def request(self, group: str, video: Path, moments, deliver) -> None:
        """Replace this group's requests. ``moments`` is [(key, seconds)];
        ``deliver(key, picture)`` is called as each one is ready."""
        self._waiting = deque(job for job in self._waiting if job[0] != group)
        self.add(group, video, moments, deliver)

    def add(self, group: str, video: Path, moments, deliver) -> None:
        for key, seconds in moments:
            self._waiting.append((group, Path(video), key, max(0.0, float(seconds)), deliver))
        self._next()

    def stop(self) -> None:
        self._waiting.clear()
        self._job = None
        if self._process.state() != QProcess.ProcessState.NotRunning:
            self._process.kill()
            self._process.waitForFinished(1000)

    def _next(self) -> None:
        while self._waiting and self._job is None:
            job = self._waiting.popleft()
            _group, video, key, seconds, deliver = job
            try:
                made = video.stat().st_mtime_ns
            except OSError:
                continue
            name = hashlib.sha1(f"{video}|{made}|{seconds:.2f}".encode()).hexdigest()[:20]
            target = FOLDER / f"{name}.jpg"
            picture = QPixmap(str(target)) if target.is_file() else QPixmap()
            if not picture.isNull():
                deliver(key, picture)
                continue
            FOLDER.mkdir(parents=True, exist_ok=True)
            self._job = (job, target)
            self._process.start(
                "ffmpeg",
                [
                    "-v", "error", "-y", "-ss", f"{seconds:.2f}", "-i", str(video),
                    "-frames:v", "1", "-an",
                    "-vf", f"scale={WIDTH}:{HEIGHT}:force_original_aspect_ratio=increase,"
                    f"crop={WIDTH}:{HEIGHT}", str(target),
                ],
            )

    def _finished(self, *_args) -> None:
        if self._job is None:
            return
        (_group, _video, key, _seconds, deliver), target = self._job
        self._job = None
        picture = QPixmap(str(target)) if target.is_file() else QPixmap()
        if not picture.isNull():
            deliver(key, picture)
        self._next()

    def _failed(self, error) -> None:
        # Without FFmpeg the lists keep their plain squares.
        if error == QProcess.ProcessError.FailedToStart:
            self._job = None
            self._waiting.clear()
