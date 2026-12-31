"""The upload window: which videos go to YouTube, on which channel, and when.

Everything that will happen is on this one page, with every publish time, so
its button is the only yes that's needed.
"""

from __future__ import annotations

import re
from datetime import datetime, timedelta
from pathlib import Path

from PySide6.QtCore import QDateTime, Qt
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDateTimeEdit,
    QDialog,
    QFileDialog,
    QTextBrowser,
    QWidget,
)

import post_file
import youtube_account
import youtube_upload
from pipeline_paths import ROOT
from youtube_account import YouTubeProblem

from ..helpers import counted
from ..settings_keys import UPLOAD_FOR_KIDS, UPLOAD_HOURS, UPLOAD_ON_SCHEDULE
from .ask import confirm, say
from .common import ElidedLabel, NumberSlider, Switch, button, column, label, line, page, row, setting

STEPS = ROOT / "docs" / "youtube_setup.md"
HOURS = 8  # three a day, never two of one episode fighting for the same viewers
KIDS = (("", "Choose one"), ("no", "No, not made for kids"), ("yes", "Yes, made for kids"))


def day_and_time(moment: datetime) -> str:
    moment = moment.astimezone()
    clock = moment.strftime("%I:%M %p").lstrip("0")
    return f"{moment:%a, %b} {moment.day}, {clock}"


def in_order(videos: list[Path]) -> list[Path]:
    """Newest folder first, and short1 before short2 before short10 inside it."""
    folders = {}
    for video in videos:  # already newest first
        folders.setdefault(video.parent, len(folders))

    def place(video: Path):
        parts = re.split(r"(\d+)", video.name.lower())
        return folders[video.parent], [(part.isdigit(), int(part) if part.isdigit() else part)
                                       for part in parts if part]

    return sorted(videos, key=place)


def upload_words(saved: dict | None) -> str:
    """Where a video stands, in a few words. Nothing when it was never sent."""
    if not saved:
        return ""
    if saved["state"] == youtube_upload.UNSURE:
        return "May be on YouTube already"
    if saved["state"] == youtube_upload.SENDING:
        return "Stopped halfway"
    seen = saved.get("seen", "")
    if seen == "public":
        return "Public on YouTube"
    if seen == "gone":
        return "Deleted from YouTube"
    if seen and seen not in ("private", "unlisted"):
        return seen
    if saved.get("warning"):
        return "Check it in YouTube Studio"
    if saved.get("publish_at"):
        return f"Goes public {day_and_time(datetime.fromisoformat(saved['publish_at']))}"
    return "Unlisted on YouTube" if seen == "unlisted" else "Private on YouTube"


class _DateBox(QDateTimeEdit):
    """Never changes because the page was scrolled past it."""

    def wheelEvent(self, event):
        event.ignore()


class _Choice(QComboBox):
    def wheelEvent(self, event):
        event.ignore()


class _Video(QWidget):
    """One line of the list."""

    def __init__(self, video: Path, title: str, changed):
        super().__init__()
        self.video = video
        self.check = QCheckBox()
        self.check.setAccessibleName(title)
        self.check.toggled.connect(changed)
        self.title = ElidedLabel(title)
        self.title.setObjectName("Value")
        self.state = label("", "Soft")
        self.state.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        self.setLayout(row(self.check, self.title, self.state, margins=(0, 7, 0, 7), spacing=14))
        self.layout().setStretch(1, 1)
        self.problem = ""

    def mousePressEvent(self, event):  # the words work like the box itself
        if self.check.isEnabled() and event.button() == Qt.MouseButton.LeftButton:
            self.check.toggle()


class UploadWindow(QDialog):
    def __init__(self, win):
        super().__init__(win)
        self._win = win
        self.rows: list[_Video] = []
        self._times: dict[Path, datetime] = {}
        self.setWindowTitle("Upload to YouTube")
        self.resize(760, 760)
        self.setMinimumSize(620, 520)

        self.channel = label("", "Value")
        self.connect_button = button("Connect YouTube", "Primary", self._connect)
        self.leave_button = button("Disconnect", "Link", self._disconnect)
        self.steps_button = button("Show me the setup steps", "Link", self._show_steps)
        self.other_file_button = button("Use another Google file", "Link", self._pick_file)
        self.channel_note = label("", "Soft", wrap=True)

        settings = win.settings
        self.schedule = Switch("Publish them on a schedule")
        self.schedule.setChecked(settings.value(UPLOAD_ON_SCHEDULE, False, type=bool))
        self.first = _DateBox()
        self.first.setDisplayFormat("ddd, MMM d, yyyy   h:mm AP")
        self.hours = NumberSlider(
            1, 48, float(settings.value(UPLOAD_HOURS, HOURS)), 1,
            lambda value: counted(round(value), "hour"),
        )
        self.kids = _Choice()
        for value, words in KIDS:
            self.kids.addItem(words, value)
        self.kids.setCurrentIndex(max(0, self.kids.findData(settings.value(UPLOAD_FOR_KIDS, ""))))
        self.first_row = setting("First one", "Your own time zone.", self.first)
        self.hours_row = setting("Time between them", "", self.hours)
        self.private_note = label(
            "They go up private. You make each one public yourself, in YouTube Studio.",
            "Soft", wrap=True,
        )
        self.schedule.toggled.connect(self._changed)
        self.first.dateTimeChanged.connect(self._changed)
        self.hours.valueChanged.connect(self._changed)
        self.kids.currentIndexChanged.connect(self._changed)

        self.batch_button = button("Tick the whole batch", "Link", self._tick_batch)
        self.list = QWidget()
        self.list.setLayout(column())

        body, layout = page()
        layout.setSpacing(20)
        layout.addLayout(row(self.channel, None, self.leave_button, self.connect_button))
        layout.addWidget(self.channel_note)
        layout.addLayout(row(self.steps_button, self.other_file_button, None, spacing=22))
        layout.addWidget(line())
        layout.addLayout(row(self.schedule, None))
        layout.addWidget(self.private_note)
        layout.addWidget(self.first_row)
        layout.addWidget(self.hours_row)
        layout.addWidget(setting(
            "Made for kids?", "YouTube needs an answer. Yes turns comments off.", self.kids
        ))
        layout.addWidget(line())
        # Last, because it can be long and the rest would end up far below it.
        layout.addLayout(row(label("Videos", "Heading"), None, self.batch_button))
        layout.addWidget(self.list)
        layout.addStretch(1)

        self.note = label("", "Soft", wrap=True)
        self.stop_button = button("Stop", "", self._stop)
        self.go_button = button("Upload", "Primary", self._go)
        for each in self.findChildren(type(self.go_button)):
            each.setAutoDefault(False)  # Enter in the date box must not send anything
        for each in (self.stop_button, self.go_button):
            each.setAutoDefault(False)
        self.setLayout(column(
            body, line(),
            row(self.note, self.stop_button, self.go_button, margins=(28, 14, 28, 14)),
        ))
        self.layout().setStretch(0, 1)
        self.layout().itemAt(2).layout().setStretch(0, 1)

    # ------------------------------------------------- opening it

    def open_for(self, video: Path) -> None:
        if self._win.youtube.doing != "upload":
            self._fill(video)
        self.show()
        self.raise_()
        self.activateWindow()
        self._win.look_at_uploads()

    def _fill(self, chosen: Path) -> None:
        for old in self.rows:
            old.hide()
            old.deleteLater()
        self.rows = []
        videos = post_file.finished_videos()[:60]
        if chosen not in videos:
            videos.insert(0, chosen)
        for video in in_order(videos):
            post = post_file.load(post_file.beside(video))
            each = _Video(
                video, (post.words.title if post else "") or video.stem, self._changed
            )
            each.check.blockSignals(True)
            each.check.setChecked(video == chosen)
            each.check.blockSignals(False)
            self.list.layout().addWidget(each)
            self.rows.append(each)
        self._chosen = chosen
        self._suggest_first()
        self._changed()

    def _suggest_first(self) -> None:
        """After what's already planned, or the next full hour that isn't too soon."""
        now = datetime.now().astimezone()
        soon = (now + timedelta(hours=2)).replace(minute=0, second=0, microsecond=0)
        account = self._win.youtube_account
        planned = self._win.upload_records.scheduled(account.channel_id) if account else []
        if planned:
            soon = max(soon, planned[-1].astimezone() + timedelta(hours=self.hours.value()))
        self.first.blockSignals(True)
        self.first.setDateTime(QDateTime.fromSecsSinceEpoch(int(soon.timestamp())))
        self.first.blockSignals(False)

    # ------------------------------------------------- what is shown

    def _ticked(self) -> list[_Video]:
        return [each for each in self.rows if each.check.isChecked() and each.check.isEnabled()]

    def _changed(self, *_args) -> None:
        settings = self._win.settings
        settings.setValue(UPLOAD_ON_SCHEDULE, self.schedule.isChecked())
        settings.setValue(UPLOAD_HOURS, self.hours.value())
        settings.setValue(UPLOAD_FOR_KIDS, self.kids.currentData())
        self.refresh()

    def refresh(self) -> None:
        doing = self._win.youtube.doing
        account = self._win.youtube_account
        sending = doing == "upload"
        self._show_channel(account, doing)

        for each in self.rows:
            saved = self._win.upload_of(each.video)
            done = bool(saved) and saved["state"] == youtube_upload.DONE and saved.get("seen") != "gone"
            each.check.setEnabled(not sending and not done)
            if done:
                each.check.blockSignals(True)
                each.check.setChecked(False)
                each.check.blockSignals(False)
        if not sending:
            ticked = self._ticked()
            self._times = {}
            if self.schedule.isChecked():
                first = datetime.fromtimestamp(self.first.dateTime().toSecsSinceEpoch()).astimezone()
                taken = self._win.upload_records.scheduled(account.channel_id) if account else ()
                times = youtube_upload.publish_times(
                    first, self.hours.value(), len(ticked), taken
                )
                self._times = {each.video: at for each, at in zip(ticked, times)}
            for each in self.rows:
                self._show_state(each)

        on = self.schedule.isChecked()
        self.first_row.setVisible(on)
        self.hours_row.setVisible(on)
        self.private_note.setVisible(not on)
        for control in (self.schedule, self.first, self.hours, self.kids, self.batch_button):
            control.setEnabled(not sending)
        self.stop_button.setVisible(sending)
        self.go_button.setVisible(not sending)
        count = len(self._ticked())
        words = "Schedule" if on else "Upload"
        self.go_button.setText(f"{words} {counted(count, 'video')}" if count else words)
        missing = "" if sending else self._missing()
        self.go_button.setEnabled(not missing and not doing)
        self.note.setText(
            "You can keep working while they upload." if sending else missing or self._summary()
        )

    def _summary(self) -> str:
        """Said beside the button too: the page above may be scrolled away."""
        if self._win.youtube_account is None:
            return ""
        kids = "made for kids" if self.kids.currentData() == "yes" else "not made for kids"
        return f"To {self._win.youtube_account.channel}, {kids}."

    def _show_channel(self, account, doing: str) -> None:
        signing = doing == "sign in"
        ended = account is not None and self._win.youtube.sign_in_ended
        self.leave_button.setVisible(account is not None)
        self.leave_button.setEnabled(not doing)
        self.connect_button.setVisible(account is None or ended or signing)
        self.connect_button.setText(
            "Cancel" if signing else "Sign in again" if ended else "Connect YouTube"
        )
        self.connect_button.setEnabled(signing or not doing)
        self.steps_button.setVisible(account is None and not signing)
        self.other_file_button.setVisible(
            account is None and not signing and youtube_account.saved_client() is not None
        )
        if account is not None:
            self.channel.setText(f"Goes to {account.channel}")
            self.channel_note.hide()
            return
        self.channel.setText("YouTube isn't connected yet")
        self.channel_note.setText(
            "Finish on Google's page in your browser, then come back here." if signing else
            "It lets ShortsFactory upload videos and see how they're doing. "
            "It can't change or delete your videos."
        )
        self.channel_note.show()

    def _show_state(self, each: _Video) -> None:
        saved = upload_words(self._win.upload_of(each.video))
        at = self._times.get(each.video)
        if at:
            each.state.setText(", ".join(part for part in (each.problem, day_and_time(at)) if part))
        else:
            each.state.setText(saved or each.problem)

    def _missing(self) -> str:
        """What still has to be done before anything can be sent."""
        ticked = self._ticked()
        if self._win.youtube_account is None:
            return "" if self._win.youtube.doing else "Connect YouTube first."
        if self._win.youtube.sign_in_ended:
            return "Your YouTube sign-in has ended. Sign in again."
        if not ticked:
            return "Tick the videos to upload."
        if any(self._win.post_is_being_written(each.video) for each in ticked):
            return "One of these is still getting its title. It takes a few seconds."
        for each in ticked:
            post = post_file.load(post_file.beside(each.video))
            problem = youtube_upload.words_problem(
                post.words.title if post else "", post.words.description if post else ""
            )
            if problem:
                return f"{each.title.text()}: {problem}"
        if self._times and min(self._times.values()) < (
            self._win.youtube_account.now() + youtube_upload.SOONEST
        ):
            return "The first one has to be at least half an hour from now."
        if not self.kids.currentData():
            return 'Answer "Made for kids?" first.'
        return ""

    # ------------------------------------------------- the account

    def _connect(self) -> None:
        if self._win.youtube.doing == "sign in":
            self._stop()
            return
        client = youtube_account.saved_client()
        if client is None:
            self._pick_file()
            return
        self._win.connect_youtube(client)
        self.refresh()

    def _pick_file(self) -> None:
        path, _kind = QFileDialog.getOpenFileName(
            self, "Pick the file from Google", str(Path.home() / "Downloads"),
            "The file from Google (*.json)",
        )
        if not path:
            return
        try:
            client = youtube_account.read_client_file(Path(path))
        except YouTubeProblem as exc:
            say(self, "That file won't work", str(exc))
            return
        self._win.connect_youtube(client)
        self.refresh()

    def _disconnect(self) -> None:
        if confirm(
            self, "Disconnect YouTube?",
            "Videos already sent still go public at their times.", "Disconnect",
        ):
            self._win.disconnect_youtube()
            self.refresh()

    def _show_steps(self) -> None:
        window = QDialog(self)
        window.setWindowTitle("Setting up YouTube")
        window.resize(640, 700)
        words = QTextBrowser()
        words.setOpenExternalLinks(True)
        words.setMarkdown(STEPS.read_text(encoding="utf-8"))
        window.setLayout(column(words))
        window.show()

    # ------------------------------------------------- sending

    def _tick_batch(self) -> None:
        for each in self.rows:
            if each.video.parent == self._chosen.parent and each.check.isEnabled():
                each.check.blockSignals(True)
                each.check.setChecked(True)
                each.check.blockSignals(False)
        self._changed()

    def _go(self) -> None:
        if self._win.post_window is not None:
            self._win.post_window.save_now()
        self.refresh()  # the clock moved on since this was last looked at
        if self._missing():
            return
        jobs = []
        for each in self._ticked():
            saved = self._win.upload_of(each.video)
            if saved and saved["state"] == youtube_upload.UNSURE and not self._really(each):
                return
            file = youtube_upload.looks(each.video)
            words = post_file.load(post_file.beside(each.video)).words
            each.problem = ""
            jobs.append(youtube_upload.Job(
                each.video, words.title, words.description,
                self.kids.currentData() == "yes", self._times.get(each.video), file,
            ))
        if self._win.start_uploads(jobs):
            for each in self._ticked():
                each.state.setText("Waiting")
            self.refresh()

    def _really(self, each: _Video) -> bool:
        if not confirm(
            self, "Is it on YouTube already?",
            f"\u201c{each.title.text()}\u201d was all sent before, but no answer came back. "
            "Look in YouTube Studio first. If it isn't there, send it again.",
            "It isn't there, send it",
        ):
            return False
        account = self._win.youtube_account
        self._win.upload_records.put(
            youtube_upload.name_of(each.video, account.channel_id), None
        )
        return True

    def _stop(self) -> None:
        self._win.youtube.stop.set()
        self.note.setText("Stopping.")

    def _row_of(self, video: Path) -> _Video | None:
        return next((each for each in self.rows if each.video == video), None)

    def show_progress(self, video: Path, part: float) -> None:
        each = self._row_of(video)
        if each is not None:
            each.state.setText(f"Uploading, {int(part * 100)}%")

    def show_sent(self, video: Path, saved: dict | None, problem: str) -> None:
        each = self._row_of(video)
        if each is not None:
            each.problem = "" if saved else "Not sent"
            each.setToolTip(problem)
            each.state.setText(upload_words(saved) or each.problem)
        if problem:
            self._last_problem = f"{each.title.text()}: {problem}" if each else problem

    def finished(self, name: str, problem: str) -> None:
        last, self._last_problem = getattr(self, "_last_problem", ""), ""
        if name == "sign in":
            self._suggest_first()
        self.refresh()
        if name == "upload" and self._times:  # the ones left keep their times
            self.first.setDateTime(
                QDateTime.fromSecsSinceEpoch(int(min(self._times.values()).timestamp()))
            )
        words = (last or problem) if name == "upload" else problem
        # Looking how they are doing is only a nicety, so it fails quietly.
        if words and name != "look":
            self.note.setText(words)

