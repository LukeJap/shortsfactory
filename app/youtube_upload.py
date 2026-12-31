"""Sending finished videos to YouTube.

A video always goes up private. With a publish time, YouTube itself makes it
public then, even with this PC off. What was sent is written down before and
after each step, so a lost connection or a closed app carries on where it
stopped, and the same video is never put up twice.
"""

from __future__ import annotations

import hashlib
import threading
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import urlsplit

import secret_box
from safe_io import read_json_recovering, write_json_atomic
from youtube_account import FOLDER, Account, NoInternet, YouTubeProblem, problem_from

UPLOADS = "https://www.googleapis.com/upload/youtube/v3/videos"
VIDEOS = "https://youtube.googleapis.com/youtube/v3/videos"
TITLE_MAX, DESCRIPTION_MAX = 100, 5000
PIECE = 8 * 1024 * 1024  # YouTube wants a multiple of 256 KB
PIECE_SECONDS = 300
TRIES = 6  # in a row without getting any further, about a minute in all
# A time that has passed publishes at once, so stay well clear of it.
SOONEST = timedelta(minutes=30)
LAST_MOMENT = timedelta(minutes=10)
SENDING, DONE, UNSURE = "sending", "done", "unsure"


@dataclass(frozen=True)
class Job:
    video: Path
    title: str
    description: str
    made_for_kids: bool
    publish_at: datetime | None = None  # None stays private
    file: list | None = None  # looks(video) when these words were chosen for it


class TooLate(YouTubeProblem):
    def __init__(self):
        super().__init__(
            "Its publish time is too close, so it wasn't sent. Pick a later time.", stop=True
        )


class Stopped(YouTubeProblem):
    def __init__(self):
        super().__init__("Stopped. Upload it again to carry on from here.", stop=True)


# --------------------------------------------------- what was sent before


class Records:
    """output/youtube/uploads.json: what happened to each video, by its contents."""

    def __init__(self, path: Path | None = None):
        self.path = path or FOLDER / "uploads.json"
        self._lock = threading.Lock()
        self._all = read_json_recovering(self.path)

    def of(self, video: Path, channel_id: str) -> dict | None:
        """Quick, for lists: goes by the file's name, size and date."""
        try:
            now = looks(video)
        except OSError:
            return None
        with self._lock:
            for saved in self._all.values():
                if saved.get("file") == now and saved.get("channel_id") == channel_id:
                    return dict(saved)
        return None

    def get(self, name: str) -> dict | None:
        with self._lock:
            saved = self._all.get(name)
            return dict(saved) if saved else None

    def put(self, name: str, saved: dict | None) -> None:
        with self._lock:
            if saved is None:
                self._all.pop(name, None)
            else:
                self._all[name] = dict(saved)
            write_json_atomic(self.path, self._all, keep_backup=True)

    def scheduled(self, channel_id: str) -> list[datetime]:
        with self._lock:
            return sorted(
                datetime.fromisoformat(saved["publish_at"]) for saved in self._all.values()
                if saved.get("publish_at") and saved.get("channel_id") == channel_id
                and saved.get("state") == DONE and saved.get("seen") != "gone"
            )

    def on_youtube(self, channel_id: str) -> dict[str, str]:
        """video id -> the name it is saved under here."""
        with self._lock:
            return {
                saved["video_id"]: name for name, saved in self._all.items()
                if saved.get("video_id") and saved.get("channel_id") == channel_id
            }


def looks(video: Path) -> list:
    """Changes when the file is written again."""
    about = Path(video).stat()
    return [str(Path(video).resolve()), about.st_size, about.st_mtime_ns]


def name_of(video: Path, channel_id: str) -> str:
    with Path(video).open("rb") as handle:
        return f"{hashlib.file_digest(handle, 'sha256').hexdigest()} {channel_id}"


# ------------------------------------------------------- before sending


def words_problem(title: str, description: str) -> str:
    """Why YouTube would refuse these words, or nothing."""
    if not title.strip():
        return "It needs a title."
    if len(title) > TITLE_MAX:
        return f"The title is longer than {TITLE_MAX} characters."
    if len(description) > DESCRIPTION_MAX:
        return f"The description is longer than {DESCRIPTION_MAX} characters."
    if any(sign in title + description for sign in "<>"):
        return "YouTube doesn't allow < or > in a title or description."
    return ""


def stamp(moment: datetime) -> str:
    return moment.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def body_of(job: Job) -> dict:
    # privacyStatus must always be there: without it YouTube makes a video public.
    status = {"privacyStatus": "private", "selfDeclaredMadeForKids": job.made_for_kids}
    if job.publish_at is not None:
        status["publishAt"] = stamp(job.publish_at)
    return {
        "snippet": {"title": job.title.strip(), "description": job.description.strip()},
        "status": status,
    }


def publish_times(first: datetime, hours: float, count: int, taken=()) -> list[datetime]:
    """Real hours apart, also across the night the clocks change. A time another
    video already has is skipped, so finishing a stopped batch fits in with it."""
    at, times = first.astimezone(timezone.utc), []
    while len(times) < count:
        if at not in taken:
            times.append(at)
        at += timedelta(hours=hours)
    return times


# ------------------------------------------------------------- sending


def upload(account: Account, job: Job, records: Records, progress=lambda _part: None,
           stop: threading.Event | None = None) -> dict:
    """Puts one video on YouTube and returns what was written down about it."""
    return _Upload(account, job, records, progress, stop or threading.Event()).run()


class _Upload:
    def __init__(self, account, job, records, progress, stop):
        self.account, self.job, self.records = account, job, records
        self.progress, self.stop = progress, stop
        self.file = job.file or looks(job.video)
        self._check_file()
        self.size = job.video.stat().st_size
        self.name = name_of(job.video, account.channel_id)
        self.body = body_of(job)

    def run(self) -> dict:
        problem = words_problem(self.job.title, self.job.description)
        if problem:
            raise YouTubeProblem(problem)
        if not self.size:
            raise YouTubeProblem("The video file is empty.")
        saved = self.records.get(self.name)
        if saved and saved["state"] == DONE:
            # Asked again, because a brand new one may not have been listed yet.
            if saved.get("seen") != "gone" or self._is_there(saved):
                raise YouTubeProblem("This video is already on YouTube.")
            self.records.put(self.name, None)
            saved = None
        if saved and saved["state"] == UNSURE:
            raise YouTubeProblem(UNSURE_WORDS)
        session, sent = "", 0
        if saved:
            session, sent, finished = self._look_up(saved)
            if finished is not None:
                return self._done(finished, saved)
        self._check_time(SOONEST)
        if not session:
            session, saved = self._start()
            sent = 0
        return self._send(session, sent, saved)

    def _check_file(self) -> None:
        if looks(self.job.video) != self.file:
            raise YouTubeProblem(
                "This video was exported again in the meantime, so it wasn't sent. "
                "Check its title and try again."
            )

    def _is_there(self, saved: dict) -> bool:
        answer = self._again_until_answered(lambda: self.account.request(
            "GET", VIDEOS, params={"part": "status", "id": saved["video_id"]}
        ))
        if answer.status_code != 200:
            raise problem_from(answer)
        return bool(answer.json().get("items"))

    def _check_time(self, margin: timedelta) -> None:
        at = self.job.publish_at
        if at is not None and at < self.account.now() + margin:
            raise TooLate()

    def _look_up(self, saved: dict) -> tuple[str, int, dict | None]:
        """What became of an upload that never finished: (session, bytes sent, video)."""
        try:
            session = secret_box.unlock(saved["session"])
        except (KeyError, OSError):
            session = ""
        if session:
            answer = self._again_until_answered(lambda: self._ask(session))
            if answer.status_code in (200, 201):
                return session, self.size, answer.json()
            if answer.status_code == 308:
                # The words and time were fixed when it began, so other ones
                # need a new start. Unfinished uploads never become a video.
                same = saved.get("body") == self.body
                return (session, _received(answer), None) if same else ("", 0, None)
            if answer.status_code not in (404, 410):
                raise problem_from(answer)
        if saved.get("all_sent"):
            self.records.put(self.name, {**saved, "state": UNSURE})
            raise YouTubeProblem(UNSURE_WORDS)
        return "", 0, None

    def _start(self) -> tuple[str, dict]:
        answer = self._again_until_answered(lambda: self.account.request(
            "POST", UPLOADS, params={"uploadType": "resumable", "part": "snippet,status"},
            headers={
                "X-Upload-Content-Length": str(self.size),
                "X-Upload-Content-Type": "video/mp4",
            },
            json=self.body,
        ))
        if answer.status_code != 200:
            raise problem_from(answer)
        session = answer.headers.get("Location", "")
        if not _is_googles(session):  # the sign-in goes along with every piece
            raise YouTubeProblem("YouTube gave an answer this app doesn't understand.", stop=True)
        saved = {
            "state": SENDING, "file": looks(self.job.video), "title": self.body["snippet"]["title"],
            "channel_id": self.account.channel_id, "channel": self.account.channel,
            "publish_at": self.body["status"].get("publishAt", ""),
            "body": self.body, "session": secret_box.lock(session), "all_sent": False,
        }
        self.records.put(self.name, saved)
        return session, saved

    def _send(self, session: str, sent: int, saved: dict) -> dict:
        failed = 0
        with self.job.video.open("rb") as handle:
            while True:
                self.progress(sent / self.size)
                if self.stop.is_set():
                    raise Stopped()
                self._check_file()
                handle.seek(sent)
                piece = handle.read(PIECE)
                if sent + len(piece) >= self.size:
                    # From here on it may exist, even if no answer comes back.
                    self._check_time(LAST_MOMENT)
                    saved = {**saved, "all_sent": True}
                    self.records.put(self.name, saved)
                lost = False
                try:
                    answer = self._put(session, piece, sent)
                    if _worth_retrying(answer):
                        raise NoInternet()
                except NoInternet:
                    lost = True
                    failed += 1
                    if failed >= TRIES:
                        raise
                    self._wait(2 ** (failed - 1))
                    answer = self._again_until_answered(lambda: self._ask(session))
                if answer.status_code in (200, 201):
                    self.progress(1.0)
                    return self._done(answer.json(), saved)
                if answer.status_code in (404, 410):
                    if saved["all_sent"]:
                        self.records.put(self.name, {**saved, "state": UNSURE})
                        raise YouTubeProblem(UNSURE_WORDS)
                    self.records.put(self.name, None)
                    raise YouTubeProblem("YouTube dropped this upload. Try it again.")
                if answer.status_code != 308:
                    # Refused, so there is no video and next time starts clean.
                    # But not when it only refused to say whether it all arrived.
                    if not (lost and saved["all_sent"]):
                        self.records.put(self.name, None)
                    raise problem_from(answer)
                now_there = _received(answer)
                if now_there > sent:
                    failed = 0
                elif not lost:
                    failed += 1
                    if failed >= TRIES:
                        raise NoInternet()
                sent = now_there

    def _put(self, session: str, piece: bytes, start: int):
        return self.account.request(
            "PUT", session, data=piece, timeout=(30, PIECE_SECONDS),
            headers={
                "Content-Type": "video/mp4",
                "Content-Range": f"bytes {start}-{start + len(piece) - 1}/{self.size}",
            },
        )

    def _ask(self, session: str):
        """How much of it YouTube has."""
        return self.account.request(
            "PUT", session, headers={"Content-Length": "0", "Content-Range": f"bytes */{self.size}"}
        )

    def _again_until_answered(self, ask):
        for number in range(TRIES):
            if self.stop.is_set():
                raise Stopped()
            try:
                answer = ask()
                if not _worth_retrying(answer):
                    return answer
            except NoInternet:
                pass
            if number < TRIES - 1:
                self._wait(2 ** number)
        raise NoInternet()

    def _wait(self, seconds: float) -> None:
        if self.stop.wait(seconds):
            raise Stopped()

    def _done(self, video: dict, saved: dict) -> dict:
        status = video.get("status") or {}
        wanted = saved["body"]["status"]
        warning = ""
        if status.get("privacyStatus", "private") != "private":
            warning = "YouTube shows this one as public already. Check it in YouTube Studio."
        elif wanted.get("publishAt") and not _same_time(status.get("publishAt"), wanted["publishAt"]):
            warning = "YouTube didn't confirm the publish time. Check it in YouTube Studio."
        done = {
            **{key: value for key, value in saved.items() if key not in ("session", "all_sent")},
            "state": DONE, "video_id": str(video.get("id") or ""), "warning": warning,
            "sent_at": stamp(self.account.now()),
        }
        self.records.put(self.name, done)
        return done


UNSURE_WORDS = (
    "This may already be on YouTube: it was all sent, but no answer came back. "
    "Look in YouTube Studio before sending it again."
)


def _worth_retrying(answer) -> bool:
    return answer.status_code >= 500 or answer.status_code in (408, 429)


def _received(answer) -> int:
    """"bytes=0-99" means the first 100 are there. Nothing said means none."""
    last = answer.headers.get("Range", "").rpartition("-")[2]
    return int(last) + 1 if last.isdigit() else 0


def _is_googles(address: str) -> bool:
    there, ours = urlsplit(address), urlsplit(UPLOADS)
    host = there.hostname or ""
    return there.scheme == ours.scheme and (host == ours.hostname or host.endswith(".googleapis.com"))


def _same_time(one, other) -> bool:
    try:
        return datetime.fromisoformat(str(one)) == datetime.fromisoformat(str(other))
    except (TypeError, ValueError):
        return False


# ------------------------------------------------------------ afterwards


def page_of(video_id: str) -> str:
    return f"https://studio.youtube.com/video/{video_id}/edit"


REFUSED = {
    "copyright": "YouTube took it down for copyright", "claim": "YouTube blocked it over a claim",
    "duplicate": "YouTube says it is a duplicate", "length": "YouTube says it is too long",
    "trademark": "YouTube took it down over a trademark",
    "termsOfUse": "YouTube says it breaks their terms",
    "inappropriate": "YouTube says it breaks their rules",
}


def look_again(account: Account, records: Records) -> None:
    """Asks YouTube how the newest uploads are doing: public yet, or refused."""
    ours = records.on_youtube(account.channel_id)
    ids = list(ours)[-50:]
    if not ids:
        return
    answer = account.request("GET", VIDEOS, params={"part": "status", "id": ",".join(ids)})
    if answer.status_code != 200:
        raise problem_from(answer)
    found = {item["id"]: item.get("status") or {} for item in answer.json().get("items") or []}
    for video_id in ids:
        saved = records.get(ours[video_id])
        status = found.get(video_id)
        now = {**saved, "seen": seen_as(status)}
        if status is not None:  # the time may have been changed in Studio
            now["publish_at"] = str(status.get("publishAt") or "")
        if now != saved:
            records.put(ours[video_id], now)


def seen_as(status: dict | None) -> str:
    if status is None:
        return "gone"
    if status.get("uploadStatus") == "rejected":
        return REFUSED.get(str(status.get("rejectionReason")), "YouTube refused it")
    if status.get("uploadStatus") == "failed":
        return "YouTube couldn't read the video"
    return str(status.get("privacyStatus") or "")
