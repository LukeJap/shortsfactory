"""PostingMixin: the title, description and pinned comment of finished videos.

They are written in the background once an export is done, so exporting never
waits for them, and shown in the "Ready to post" window.
"""

from __future__ import annotations

import threading
from pathlib import Path

from PySide6.QtCore import QObject, Qt, Signal

import post_file
import post_words

from ..diagnostics import log
from ..panels.ready_to_post import ReadyToPost
from ..panels.transcript import TranscriptWindow


def seconds_text(milliseconds: int) -> str:
    seconds, rest = divmod(int(milliseconds), 1000)
    return f"{seconds // 3600:02d}:{seconds // 60 % 60:02d}:{seconds % 60:02d}.{rest:03d}"


CLOSING_SECONDS = 3


class PostWriter(QObject):
    """Writes the words for one video at a time, away from the window."""

    written = Signal(str, str)  # the video, and what went wrong if anything did

    def __init__(self, parent=None):
        super().__init__(parent)
        self.busy: set[Path] = set()
        self._turn = threading.Lock()
        self._threads: list[threading.Thread] = []

    def start(self, video: Path, work) -> None:
        self.busy.add(video)

        def run():
            problem = ""
            with self._turn:
                try:
                    work()
                except Exception as exc:  # the video itself is fine either way
                    log.exception("Writing the post words failed")
                    problem = str(exc) or type(exc).__name__
            try:
                self.written.emit(str(video), problem)
            except RuntimeError:
                pass  # the app was closed meanwhile

        thread = threading.Thread(target=run, daemon=True, name="post words")
        self._threads = [old for old in self._threads if old.is_alive()] + [thread]
        thread.start()

    def finish(self) -> None:
        """When the app closes. Each video already has the clip's own words."""
        for thread in self._threads:
            thread.join(CLOSING_SECONDS)


class PostingMixin:

    def init_posting(self):
        post_words.closing.clear()
        self.post_window = None
        self.transcript_window = None
        self.new_posts = 0
        self.clip_being_exported = None
        self.post_writer = PostWriter(self)
        self.post_writer.written.connect(
            self.post_written, Qt.ConnectionType.QueuedConnection
        )

    # ------------------------------------------------- the window

    def show_ready_to_post(self, video: Path | None = None):
        if self.post_window is None:
            self.post_window = ReadyToPost(self)
        self.new_posts = 0
        self.refresh_post_button()
        self.post_window.refresh(video)
        self.post_window.show()
        self.post_window.raise_()
        self.post_window.activateWindow()

    def show_transcript(self, source: str = ""):
        if self.transcript_window is None:
            self.transcript_window = TranscriptWindow(self)
        self.transcript_window.open_for(source)

    def transcript_changed(self):
        if self.post_window is not None and self.post_window.isVisible():
            self.post_window.refresh()

    def refresh_post_button(self):
        extra = f" ({self.new_posts})" if self.new_posts else ""
        self.post_button.setText(f"Ready to post{extra}")

    def note_new_posts(self, count: int):
        """How many finished since the window was last looked at."""
        if self.post_window is not None and self.post_window.isVisible():
            self.post_window.refresh()
            return
        self.new_posts += count
        self.refresh_post_button()

    def request_post_pictures(self, cards):
        for number, (card, video) in enumerate(cards):
            ask = self.thumbnails.add if number else self.thumbnails.request
            ask("posts", video, [(card, 2.0)], self._deliver_post_picture)

    def _deliver_post_picture(self, card, picture):
        card.set_picture(picture)

    # ------------------------------------------------- writing

    def remember_clip_for_post(self):
        """What is said in the clip as it is now, before the export changes anything."""
        inside = [
            segment for segment in self.source_transcript_segments
            if segment["end_ms"] > self.start_ms + 200
            and segment["start_ms"] < self.end_ms - 200
            and (segment["start_ms"], segment["end_ms"]) not in self.manual_cut_segments
        ]
        fixed = self.transcript_corrections
        times = [(segment["start_ms"], segment["end_ms"]) for segment in inside]
        lines = [fixed.get(when, segment["text"]) for when, segment in zip(times, inside)]
        self.clip_being_exported = post_file.Clip(
            self.video_path.name, seconds_text(self.start_ms), seconds_text(self.end_ms), lines,
            heard=" ".join(segment["text"] for segment in self.source_transcript_segments),
            unsure=post_file.unsure_words(
                [segment for when, segment in zip(times, inside) if when not in fixed]
            ),
        )

    def write_post_for_export(self, video: Path):
        clip, self.clip_being_exported = self.clip_being_exported, None
        if clip is not None:
            self._write_post(video, clip)

    def write_post_for_recap(self, context):
        try:
            clip = post_file.recap_clip(context.root)
        except (OSError, ValueError, KeyError, TypeError) as exc:
            self.render_log.append(f"No title and description were written: {exc}")
            return
        self._write_post(context.final_recap_path, clip)

    def _write_post(self, video: Path, clip):
        self.render_log.append("Writing a title and description for it.")
        def work():
            # At once from the clip's own lines, so closing the app early never
            # leaves a video without any. Then better ones from the AI.
            draft = post_file.attach(post_file.make(clip, ai=False), video)
            if not draft.changed_by_hand:
                post_file.attach(post_file.make(clip), video)

        self.post_writer.start(video, work)
        self.note_new_posts(1)

    def post_is_being_written(self, video: Path) -> bool:
        return video in self.post_writer.busy

    def can_write_post(self, video: Path) -> bool:
        post = post_file.load(post_file.beside(video))
        return bool(post.lines) if post else post_file.clip_of(video) is not None

    def write_post_again(self, video: Path, post):
        def work():
            if post is None:
                post_file.attach(post_file.make(post_file.clip_of(video)), video)
                return
            post.words = post_file.write_again(post)
            post.changed_by_hand = False
            post.save()

        self.post_writer.start(video, work)

    def post_written(self, video: str, problem: str):
        self.post_writer.busy.discard(Path(video))
        if problem:
            self.render_log.append(f"The title and description couldn't be written: {problem}")
        if self.post_window is not None and self.post_window.isVisible():
            self.post_window.refresh()
