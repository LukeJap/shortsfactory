"""The "Episode transcript" window: paste who says what in an episode, once.

Titles for every clip of that episode then know who did what
(episode_transcript.py finds each clip's place in it).
"""

from __future__ import annotations

from collections import Counter

from PySide6.QtWidgets import QComboBox, QDialog, QPlainTextEdit

import episode_transcript
import post_file

from .common import button, column, label, line, row

HOW = (
    "On the show's Fandom wiki, open the episode's transcript page. Press Ctrl+A, then "
    "Ctrl+C, and paste it here. The page's menus and ads are left out by themselves."
)


class _Episode(QComboBox):
    def wheelEvent(self, event):  # never changes because of a scroll
        event.ignore()


class TranscriptWindow(QDialog):
    def __init__(self, win):
        super().__init__(win)
        self._win = win
        self.setWindowTitle("Episode transcript")
        self.resize(720, 680)
        self.setMinimumSize(560, 460)

        self.episode = _Episode()
        self.episode.setAccessibleName("Episode")
        self.episode.activated.connect(lambda _index: self._show_saved())
        self.text = QPlainTextEdit()
        self.text.setTabChangesFocus(True)
        self.text.setPlaceholderText("Patrick: Oh, wait, I can't count that high.")
        self.text.setAccessibleName("Transcript")
        self.text.textChanged.connect(self._look)
        self.note = label("", "Soft", wrap=True)
        self.remove_button = button("Remove it", "Link", self._remove)
        self.save_button = button("Save", "Primary", self._save)
        for each in (self.remove_button, self.save_button):
            each.setAutoDefault(False)

        self.setLayout(
            column(
                column(
                    label("Episode transcript", "Heading"),
                    label("With this, the AI knows who says and does what, so titles are "
                          "right more often.", wrap=True),
                    self.episode, label(HOW, "Soft", wrap=True), self.text, self.note,
                    margins=(28, 22, 28, 18), spacing=14,
                ),
                line(),
                row(self.remove_button, None, self.save_button, margins=(28, 14, 28, 14)),
            )
        )
        self.layout().setStretch(0, 1)
        self.layout().itemAt(0).layout().setStretch(4, 1)

    def open_for(self, source: str = "") -> None:
        """Every episode with a finished video, and the one that is open."""
        self._read_posts()
        is_open = self._win.video_path.name if self._win.video_path else ""
        names = {name.lower(): name for name in (source, is_open, *(p.source for p in self._posts)) if name}
        self.episode.clear()
        for name in names.values():
            self.episode.addItem(post_file.episode_name(name) or name, name)
        self.episode.setEnabled(bool(names))
        self._show_saved()
        self.show()
        self.raise_()
        self.activateWindow()
        self.text.setFocus()

    def _read_posts(self) -> None:
        self._posts = [
            post for video in post_file.finished_videos()
            if (post := post_file.load(post_file.beside(video))) and post.source
            and post.kind != post_file.RECAP
        ]

    # ------------------------------------------------- what is in the box

    def _source(self) -> str:
        return self.episode.currentData() or ""

    def _show_saved(self) -> None:
        self.text.setPlainText(episode_transcript.load(self._source()))
        self.remove_button.setVisible(bool(self.text.toPlainText()))
        self._look()

    def _waiting(self) -> list[post_file.PostFile]:
        """Finished videos that get new words. Never ones changed by hand or sent."""
        return [
            post for post in self._posts
            if post.source.lower() == self._source().lower() and post.lines
            and not post.changed_by_hand and not self._win.upload_of(video_of(post))
        ]

    def _look(self) -> None:
        """Says whether what is in the box will help, before it is saved."""
        text = self.text.toPlainText()
        self.save_button.setEnabled(False)
        if not self._source():
            self.note.setText("Open an episode first.")
            return
        if not text.strip():
            self.note.setText("")
            return
        if problem := episode_transcript.problem_with(text):
            self.note.setText(problem)
            return
        self.save_button.setEnabled(text.strip() != episode_transcript.load(self._source()).strip())
        said = Counter(who for who, _ in episode_transcript.lines_of(text) if who)
        most = ", ".join(who for who, _ in said.most_common(4))
        words = f"Found {sum(said.values())} lines. Most are by: {most}."
        mine = [post for post in self._posts if post.source.lower() == self._source().lower()]
        if mine and not any(episode_transcript.scene(text, post.lines) for post in mine[:3]):
            words = "This doesn't match what is said in your videos. Is it the right episode?"
        elif count := len(self._waiting()) if self.save_button.isEnabled() else 0:
            words += (
                f" Saving writes new titles for {count} finished video{'s' * (count > 1)}. "
                "Ones you changed or uploaded stay as they are."
            )
        self.note.setText(words)

    def _save(self) -> None:
        # Something may have been typed in "Ready to post" while this was open.
        if self._win.post_window is not None:
            self._win.post_window.save_now()
        self._read_posts()
        waiting = self._waiting()
        try:
            episode_transcript.save(self._source(), self.text.toPlainText())
        except OSError as exc:
            self.note.setText(f"This couldn't be saved: {exc}")
            return
        for post in waiting:
            self._win.write_post_again(video_of(post), post)
        self._win.transcript_changed()
        self.accept()

    def _remove(self) -> None:
        episode_transcript.save(self._source(), "")
        self._win.transcript_changed()
        self._show_saved()


def video_of(post: post_file.PostFile):
    return post.path.with_suffix(".mp4")
