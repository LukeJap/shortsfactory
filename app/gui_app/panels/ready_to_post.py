"""The "Ready to post" window: every finished video with its title, description
and the comment to pin. Change them, copy them, or have new ones written.

What is typed goes straight into the text file beside the video (post_file.py).
"""

from __future__ import annotations

import os
import subprocess
import sys
from datetime import datetime, timedelta
from pathlib import Path

from PySide6.QtCore import Qt, QTimer, QUrl
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (
    QApplication,
    QDialog,
    QFrame,
    QLineEdit,
    QPlainTextEdit,
    QScrollArea,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

import episode_transcript
import post_file
import youtube_upload
from post_words import TITLE_MAX_CHARS

from .clips import ClipCard
from .common import button, column, label, line, page, row, set_role
from .upload import upload_words

LIST_WIDTH = 380
MOST_SHOWN = 60
SAVE_AFTER_MS = 500
COPIED_MS = 1400
LATER = "Changes made here now don't reach YouTube. Once it's public, copy the comment and pin it there."


def when(moment: datetime, now: datetime | None = None) -> str:
    today = (now or datetime.now()).date()
    clock = moment.strftime("%I:%M %p").lstrip("0")
    if moment.date() == today:
        return f"Today, {clock}"
    if moment.date() == today - timedelta(days=1):
        return f"Yesterday, {clock}"
    return f"{moment:%b} {moment.day}, {clock}"


class _Paragraph(QPlainTextEdit):
    """A box for more than one line. Tab moves on, as in the other boxes."""

    def __init__(self, lines: int):
        super().__init__()
        self.setTabChangesFocus(True)
        self.setFixedHeight(lines * 24 + 26)

    def text(self) -> str:
        return self.toPlainText()

    def setText(self, text: str) -> None:
        self.setPlainText(text)


class ReadyToPost(QDialog):
    def __init__(self, win):
        super().__init__(win)
        self._win = win
        self._videos: list[Path] = []
        self._post: post_file.PostFile | None = None
        self._video: Path | None = None
        self._showing = False
        self.setWindowTitle("Ready to post")
        self.resize(1120, 780)
        self.setMinimumSize(1080, 560)

        self._save_timer = QTimer(self)
        self._save_timer.setSingleShot(True)
        self._save_timer.setInterval(SAVE_AFTER_MS)
        self._save_timer.timeout.connect(self.save_now)

        self.cards: list[ClipCard] = []
        holder = QWidget()
        holder.setObjectName("Page")
        self._list = QVBoxLayout(holder)
        self._list.setContentsMargins(0, 0, 0, 0)
        self._list.setSpacing(0)
        self._list.addStretch(1)
        self._scroll = QScrollArea()
        self._scroll.setWidgetResizable(True)
        self._scroll.setFrameShape(QFrame.Shape.NoFrame)
        self._scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self._scroll.setWidget(holder)
        self._scroll.viewport().setAutoFillBackground(False)
        holder.setAutoFillBackground(False)
        left = QWidget()
        left.setFixedWidth(LIST_WIDTH)
        left.setLayout(
            column(
                row(
                    label("Ready to post", "Heading"), None,
                    button("Transcripts", "Link", lambda: self._win.show_transcript(),
                           "Paste an episode's transcript, so titles know who did what."),
                    margins=(24, 20, 20, 12),
                ),
                self._scroll,
            )
        )
        left.layout().setStretch(1, 1)

        self._pages = QStackedWidget()
        self._pages.addWidget(self._build_empty())
        self._pages.addWidget(self._build_words())
        self.setLayout(row(left, line(vertical=True), self._pages, spacing=0))
        self.layout().setStretch(2, 1)

    # ------------------------------------------------- building it

    def _build_empty(self) -> QWidget:
        empty = QWidget()
        empty.setLayout(
            column(
                label(
                    "Finished videos show up here, each with a title, a description "
                    "and a comment to pin.",
                    "Soft", wrap=True,
                ),
                None, margins=(28, 26, 28, 24),
            )
        )
        return empty

    def _build_words(self) -> QWidget:
        self.title = QLineEdit()
        self.title.setObjectName("TitleField")
        self.title.setMaxLength(TITLE_MAX_CHARS)
        self.title_count = label("", "Soft")
        self.description = _Paragraph(5)
        self.comment = _Paragraph(2)
        self.show_name = QLineEdit()
        self.show_name.setPlaceholderText("Which show, film or podcast is this from?")
        self.ideas = QWidget()
        self.ideas.setLayout(column(spacing=2))
        self.ideas_label = label("Other titles", "Soft")
        self.note = label("", "Soft", wrap=True)

        self.title.textEdited.connect(self._typed)
        self.title.textChanged.connect(self._count_title)
        self.description.textChanged.connect(self._typed)
        self.comment.textChanged.connect(self._typed)
        self.transcript_words = label("", "Soft", wrap=True)
        self.transcript_button = button(
            "", "Link", lambda: self._win.show_transcript(self._post.source if self._post else "")
        )
        self.transcript = QWidget()
        self.transcript.setLayout(
            column(
                row(label("Episode transcript", "Soft"), None, self.transcript_button),
                self.transcript_words, spacing=7,
            )
        )
        self.show_name.editingFinished.connect(self._show_changed)

        self.again_button = button(
            "Write new ones", "", self._write_again,
            "Has the AI write another title, description and comment.",
        )
        self.folder_button = button("Open folder", "Link", self._open_folder)
        self.play_button = button("Play the video", "", self._play)
        self.upload_button = button("Upload to YouTube", "Primary", self._upload)

        body, layout = page()
        layout.setSpacing(22)
        layout.addWidget(self.note)
        layout.addLayout(
            column(
                self._heading("Title", self.title, self.title_count), self.title,
                spacing=7,
            )
        )
        layout.addLayout(column(self.ideas_label, self.ideas, spacing=4))
        layout.addLayout(
            column(self._heading("Description", self.description), self.description, spacing=7)
        )
        layout.addLayout(
            column(self._heading("Comment to pin", self.comment), self.comment, spacing=7)
        )
        layout.addLayout(
            column(
                label("Show", "Soft"), self.show_name,
                label("Changes it in every video from this episode.", "Soft"),
                spacing=7,
            )
        )
        layout.addWidget(self.transcript)
        layout.addStretch(1)
        words = QWidget()
        words.setLayout(
            column(
                body, line(),
                row(
                    self.again_button, None, self.folder_button, self.play_button, self.upload_button,
                    margins=(28, 14, 28, 14),
                ),
            )
        )
        words.layout().setStretch(0, 1)
        return words

    def _heading(self, name: str, box, extra: QWidget | None = None) -> QWidget:
        copy = button("Copy", "Link")
        copy.setAutoDefault(False)
        copy.setAccessibleName(f"Copy the {name.lower()}")
        copy.clicked.connect(lambda: self._copy(copy, box.text()))
        holder = QWidget()
        parts = [label(name, "Value"), None]
        if extra is not None:
            parts.append(extra)
        holder.setLayout(row(*parts, copy, spacing=16))
        return holder

    def _copy(self, copy, text: str) -> None:
        QApplication.clipboard().setText(text)
        copy.setText("Copied")
        QTimer.singleShot(COPIED_MS, copy, lambda: copy.setText("Copy"))

    # ------------------------------------------------- the list

    def refresh(self, choose: Path | None = None) -> None:
        """Looks at the folders again. Keeps the chosen video when it's still there."""
        self.save_now()
        wanted = choose or self._video
        self._videos = post_file.finished_videos()[:MOST_SHOWN]
        while len(self.cards) < len(self._videos):
            card = ClipCard()
            card.setAutoDefault(False)
            number = len(self.cards)
            card.clicked.connect(lambda _checked=False, chosen=number: self.choose(chosen))
            self.cards.append(card)
            self._list.insertWidget(number, card)
        for number, card in enumerate(self.cards):
            card.setVisible(number < len(self._videos))
        for card, video in zip(self.cards, self._videos):
            self._name_card(card, video)
        self._win.request_post_pictures(list(zip(self.cards, self._videos)))
        if not self._videos:
            self._post = self._video = None
            self._pages.setCurrentIndex(0)
            return
        self.choose(self._videos.index(wanted) if wanted in self._videos else 0)

    def _name_card(self, card: ClipCard, video: Path) -> None:
        post = post_file.load(post_file.beside(video))
        title = post.words.title if post else ""
        if title.endswith(ending := f" | {post.show}" if post else ""):
            title = title[: len(title) - len(ending)]
        title = title or video.stem.replace("_", " ")
        made = when(datetime.fromtimestamp(video.stat().st_mtime))
        recap = "Recap, " if video.name == "final_recap.mp4" else ""
        made = recap + (made[0].lower() + made[1:] if recap else made)
        card.set_clip(title, upload_words(self._win.upload_of(video)) or made, "")

    def choose(self, number: int) -> None:
        self.save_now()
        self._video = self._videos[number]
        for index, card in enumerate(self.cards):
            card.setProperty("selected", index == number)
            card.update()
        self._pages.setCurrentIndex(1)
        self.show_words()

    def show_words(self) -> None:
        """Fill the boxes from the text file."""
        video = self._video
        if video is None:
            return
        writing = self._win.post_is_being_written(video)
        self._post = post_file.load(post_file.beside(video))
        words = self._post.words if self._post else post_file.PostWords()
        self._showing = True
        for box, text in (
            (self.title, words.title), (self.description, words.description),
            (self.comment, words.comment),
            (self.show_name, self._post.show if self._post else ""),
        ):
            # Left alone when nothing changed, or another video finishing would
            # move the cursor of someone in the middle of typing.
            if box.text().strip() != text.strip():
                box.setText(text)
                if box is self.title:
                    box.setCursorPosition(0)
            box.setEnabled(not writing)
        self._showing = False
        self._show_ideas(words.other_titles, writing)
        can_write = self._win.can_write_post(video)
        source = self._post.source if self._post and self._post.kind != post_file.RECAP else ""
        there_is_one = bool(episode_transcript.load(source))
        self.transcript.setVisible(bool(source))
        self.transcript_button.setText("Change it" if there_is_one else "Add it")
        self.transcript_words.setText(
            "Added. Titles can say who did what." if there_is_one
            else "None yet. With one, titles can say who did what."
        )
        self.again_button.setEnabled(can_write and not writing)
        self.again_button.setText("Write new ones" if self._post else "Write them for me")
        set_role(self.again_button, "" if self._post else "Primary")
        set_role(self.upload_button, "Primary" if self._post else "")
        saved = self._win.upload_of(video)
        there = upload_words(saved)
        self.upload_button.setText("Open on YouTube" if there and saved.get("video_id") and saved.get("seen") != "gone"
            else "Upload to YouTube")
        if writing:
            note = "Writing the words for this one. It takes about 10 seconds, or up to a minute with a game open."
        elif self._post:
            note = "Read these before you post. Words can be misheard, and the AI can mix up who did what."
        elif can_write:
            note = "This one was made before ShortsFactory wrote titles and descriptions."
        else:
            note = "There's nothing saved about what is said in this one, so type your own."
        if there and not writing:
            note = f"{there}. {(saved or {}).get('warning') or LATER}" if saved.get("video_id") else f"{there}."
        self.note.setText(note)

    def _show_ideas(self, titles: list[str], writing: bool) -> None:
        layout = self.ideas.layout()
        while layout.count():
            old = layout.takeAt(0).widget()
            if old is not None:
                old.hide()
                old.deleteLater()
        for title in titles:
            idea = button(title, "Link", tip="Use this title instead.")
            idea.setAutoDefault(False)
            idea.setEnabled(not writing)
            idea.clicked.connect(lambda _checked=False, chosen=title: self._use_title(chosen))
            holder = QWidget()
            holder.setLayout(row(idea, None))
            layout.addWidget(holder)
        self.ideas.setVisible(bool(titles))
        self.ideas_label.setVisible(bool(titles))

    # ------------------------------------------------- changing the words

    def _count_title(self, text: str) -> None:
        self.title_count.setText(f"{len(text)} of {TITLE_MAX_CHARS}")

    def _typed(self, *_args) -> None:
        if not self._showing:
            self._save_timer.start()

    def _use_title(self, title: str) -> None:
        """Swaps it with the one in use, so nothing is lost."""
        self.save_now()
        if self._post is None:
            return
        words = self._post.words
        words.other_titles = [
            words.title if idea == title else idea for idea in words.other_titles
        ]
        words.title = title
        self._post.changed_by_hand = True
        self._store()
        # Not while the button being clicked is still in use.
        QTimer.singleShot(0, self.show_words)

    def _show_changed(self) -> None:
        if self._showing or self._video is None:
            return
        self.save_now()
        name = self.show_name.text().strip()
        if self._post is None or name == self._post.show:
            return
        try:
            post_file.change_show_everywhere(self._post, name)
        except OSError as exc:
            self.note.setText(f"This couldn't be saved: {exc}")
            return
        self.refresh()

    def save_now(self) -> None:
        if not self._save_timer.isActive():
            return
        self._save_timer.stop()
        if self._video is None:
            return
        if self._post is None:
            self._post = post_file.PostFile(post_file.beside(self._video))
        words = self._post.words
        words.title = " ".join(self.title.text().split())
        words.description = self.description.text().strip()
        words.comment = self.comment.text().strip()
        self._post.changed_by_hand = True
        self._store()

    def _store(self) -> None:
        try:
            self._post.save()
        except OSError as exc:
            self.note.setText(f"This couldn't be saved: {exc}")
            return
        if self._video in self._videos:
            self._name_card(self.cards[self._videos.index(self._video)], self._video)

    def _write_again(self) -> None:
        self.save_now()
        self._win.write_post_again(self._video, self._post)
        self.show_words()

    # ------------------------------------------------- YouTube

    def show_uploads(self) -> None:
        """Something changed on YouTube's side."""
        for card, video in zip(self.cards, self._videos):
            picture = card.picture()
            self._name_card(card, video)
            card.set_picture(picture)
        if self._video is not None:
            self.save_now()
            self.show_words()

    def _upload(self) -> None:
        self.save_now()
        saved = self._win.upload_of(self._video) or {}
        if saved.get("video_id") and saved.get("seen") != "gone":
            QDesktopServices.openUrl(QUrl(youtube_upload.page_of(saved["video_id"])))
        else:
            self._win.show_upload(self._video)

    # ------------------------------------------------- the video itself

    def _play(self) -> None:
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(self._video)))

    def _open_folder(self) -> None:
        if sys.platform.startswith("win"):  # with the video already picked out
            subprocess.Popen(f'explorer /select,"{os.path.normpath(self._video)}"')
        else:
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(self._video.parent)))

    def closeEvent(self, event) -> None:
        self.save_now()
        super().closeEvent(event)

    def reject(self) -> None:  # Esc
        self.save_now()
        super().reject()
