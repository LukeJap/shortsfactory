"""Signing in and uploading, against a pretend YouTube on this PC."""

import json
import threading
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import parse_qs, urlsplit
from urllib.request import urlopen

import pytest

import youtube_account as ya
import youtube_upload as yu
from pretend_youtube import PretendYouTube

KB = 1024
CLIENT = {"id": "app", "secret": "hush"}


@pytest.fixture
def youtube(monkeypatch, tmp_path):
    pretend = PretendYouTube()
    for module, name, path in (
        (ya, "KEYS", "/token"), (ya, "TAKE_BACK", "/revoke"), (ya, "CHANNELS", "/channels"),
        (yu, "UPLOADS", "/upload"), (yu, "VIDEOS", "/videos"),
    ):
        monkeypatch.setattr(module, name, pretend.base + path)
    monkeypatch.setattr(ya, "FOLDER", tmp_path / "youtube")
    monkeypatch.setattr(yu, "FOLDER", tmp_path / "youtube")
    monkeypatch.setattr(yu, "PIECE", 512 * KB)
    monkeypatch.setattr(yu._Upload, "_wait", lambda self, _seconds: None)
    yield pretend
    pretend.close()


@pytest.fixture
def account():
    return ya.Account(CLIENT, "lasting", "UC1", "Test Channel")


@pytest.fixture
def records(tmp_path):
    return yu.Records(tmp_path / "uploads.json")


@pytest.fixture
def video(tmp_path):
    path = tmp_path / "short1.mp4"
    path.write_bytes(bytes(range(256)) * 4 * 1300)  # 1.3 MB: two whole pieces and a bit
    return path


def job(video, hours=None, **changes):
    at = None if hours is None else datetime.now(timezone.utc) + timedelta(hours=hours)
    return yu.Job(video, **{"title": "A title", "description": "Words\n\n#shorts",
                            "made_for_kids": False, "publish_at": at, **changes})


# ------------------------------------------------------------ uploading


def test_a_video_goes_up_whole_and_private(youtube, account, records, video):
    parts = []
    saved = yu.upload(account, job(video), records, progress=parts.append)
    there = youtube.videos[saved["video_id"]]
    assert youtube.contents["video1"] == video.read_bytes()
    assert there["snippet"] == {"title": "A title", "description": "Words\n\n#shorts"}
    assert there["status"]["privacyStatus"] == "private"
    assert there["status"]["selfDeclaredMadeForKids"] is False
    assert "publishAt" not in there["status"]
    assert parts == sorted(parts) and parts[-1] == 1.0
    assert not saved["warning"]


def test_private_is_always_said_out_loud():
    for hours in (None, 5):
        assert yu.body_of(job(Path("x"), hours))["status"]["privacyStatus"] == "private"


def test_a_scheduled_video_stays_private_until_its_time(youtube, account, records, video):
    asked = job(video, hours=5)
    saved = yu.upload(account, asked, records)
    status = youtube.videos["video1"]["status"]
    assert status["privacyStatus"] == "private"
    assert datetime.fromisoformat(status["publishAt"]) == asked.publish_at.replace(microsecond=0)
    assert records.scheduled("UC1") == [datetime.fromisoformat(saved["publish_at"])]


@pytest.mark.parametrize("trouble", [
    ["", "drop"], ["", "half"], ["", "", "drop"], ["", "503"], ["", "", "503", "drop", "500"],
    ["drop"], ["500", "503"], ["", "429"],
])
def test_a_bad_connection_carries_on_where_it_stopped(youtube, account, records, video, trouble):
    account.key()
    youtube.trouble = trouble
    yu.upload(account, job(video), records)
    assert len(youtube.videos) == 1
    assert youtube.contents["video1"] == video.read_bytes()


def test_the_last_answer_getting_lost_does_not_upload_twice(youtube, account, records, video):
    account.key()
    youtube.trouble = ["", "", "", "lost answer"]
    saved = yu.upload(account, job(video), records)
    assert saved["video_id"] == "video1" and len(youtube.videos) == 1


def test_when_nobody_knows_if_it_arrived_it_is_not_sent_again(youtube, account, records, video):
    account.key()
    youtube.trouble = ["", "", "", "gone"]
    for _ in range(2):
        with pytest.raises(ya.YouTubeProblem, match="may already be on YouTube"):
            yu.upload(account, job(video), records)
    assert len(youtube.videos) == 1
    assert records.of(video, "UC1")["state"] == yu.UNSURE


def test_closing_the_app_halfway_carries_on_next_time(youtube, account, tmp_path, video):
    stop = threading.Event()
    first = yu.Records(tmp_path / "uploads.json")
    asked = job(video, hours=5)
    with pytest.raises(yu.Stopped):
        yu.upload(account, asked, first, stop=stop,
                  progress=lambda part: stop.set() if part > 0.3 else None)
    assert first.of(video, "UC1")["state"] == yu.SENDING
    assert youtube.base not in (tmp_path / "uploads.json").read_text()  # the address is locked
    youtube.puts.clear()
    yu.upload(account, asked, yu.Records(tmp_path / "uploads.json"))
    assert youtube.puts[0].startswith("bytes */") and youtube.puts[1].startswith("bytes 524288-")
    assert len(youtube.sessions) == 1
    assert youtube.contents["video1"] == video.read_bytes()


def test_closing_after_the_last_byte_finds_the_finished_video(youtube, account, records, video):
    account.key()
    youtube.trouble = ["", "", "", "lost answer"] + ["drop"] * 20
    with pytest.raises(ya.NoInternet):
        yu.upload(account, job(video), records)
    youtube.trouble = []
    # Even when the words were changed since: that video is there already.
    saved = yu.upload(account, job(video, title="Another"), records)
    assert saved["title"] == "A title" and len(youtube.videos) == 1


def test_changed_words_start_a_new_upload(youtube, account, records, video):
    stop = threading.Event()
    with pytest.raises(yu.Stopped):
        yu.upload(account, job(video), records, stop=stop,
                  progress=lambda part: stop.set() if part > 0.3 else None)
    yu.upload(account, job(video, title="Better"), records)
    assert [each["snippet"]["title"] for each in youtube.videos.values()] == ["Better"]


def test_a_dropped_session_starts_again(youtube, account, records, video):
    stop = threading.Event()
    with pytest.raises(yu.Stopped):
        yu.upload(account, job(video), records, stop=stop,
                  progress=lambda part: stop.set() if part > 0.3 else None)
    youtube.sessions.clear()
    yu.upload(account, job(video), records)
    assert youtube.contents["video1"] == video.read_bytes()


def test_the_same_video_never_goes_up_twice(youtube, account, records, video, tmp_path):
    yu.upload(account, job(video), records)
    copy = tmp_path / "copy.mp4"
    copy.write_bytes(video.read_bytes())
    for again in (video, copy):
        with pytest.raises(ya.YouTubeProblem, match="already on YouTube"):
            yu.upload(account, job(again), records)
    assert len(youtube.videos) == 1


def test_a_new_export_under_the_same_name_is_another_video(youtube, account, records, video):
    yu.upload(account, job(video), records)
    video.write_bytes(b"new" * 1000)
    assert records.of(video, "UC1") is None
    yu.upload(account, job(video), records)
    assert len(youtube.videos) == 2


def test_a_deleted_video_can_go_up_again(youtube, account, records, video):
    yu.upload(account, job(video), records)
    kept = youtube.videos.pop("video1")
    yu.look_again(account, records)
    youtube.videos["video1"] = kept  # it was only slow to be listed
    with pytest.raises(ya.YouTubeProblem, match="already on YouTube"):
        yu.upload(account, job(video), records)
    youtube.videos.clear()
    yu.upload(account, job(video), records)
    assert len(youtube.videos) == 1


def test_no_second_upload_when_youtube_wont_say_if_it_arrived(youtube, account, records, video):
    account.key()
    youtube.trouble = ["", "", "", "lost answer", "403"]
    with pytest.raises(ya.YouTubeProblem):
        yu.upload(account, job(video), records)
    yu.upload(account, job(video), records)
    assert len(youtube.videos) == 1


def test_a_file_exported_again_while_uploading_is_not_mixed(youtube, account, records, video):
    with pytest.raises(ya.YouTubeProblem, match="exported again"):
        yu.upload(account, job(video), records,
                  progress=lambda part: video.write_bytes(b"new" * 500_000) if part > 0.3 else None)
    assert not youtube.videos
    asked = job(video, file=yu.looks(video))
    video.write_bytes(b"newer" * 100)
    with pytest.raises(ya.YouTubeProblem, match="exported again"):
        yu.upload(account, asked, records)


# --------------------------------------------------------- publish times


def test_a_time_that_is_too_close_is_never_sent(youtube, account, records, video):
    with pytest.raises(yu.TooLate):
        yu.upload(account, job(video, hours=0.2), records)
    assert not youtube.sessions


def test_a_slow_upload_that_runs_into_its_time_is_not_finished(
    youtube, account, records, video, monkeypatch
):
    real, moved = ya.Account.now, []
    monkeypatch.setattr(
        ya.Account, "now", lambda self: real(self) + timedelta(hours=5 if moved else 0)
    )
    with pytest.raises(yu.TooLate):
        yu.upload(account, job(video, hours=5), records,
                  progress=lambda part: moved.append(1) if part > 0.3 else None)
    assert not youtube.videos
    moved.clear()
    yu.upload(account, job(video, hours=9), records)
    assert [each["status"]["privacyStatus"] for each in youtube.videos.values()] == ["private"]


def test_a_pc_clock_that_is_wrong_does_not_publish_at_once(youtube, account, records, video):
    youtube.clock_off = timedelta(hours=6)
    with pytest.raises(yu.TooLate):
        yu.upload(account, job(video, hours=5), records)
    assert not youtube.videos


def test_times_are_real_hours_apart_when_the_clocks_change():
    first = datetime(2027, 3, 13, 20, tzinfo=timezone(timedelta(hours=-5)))
    times = yu.publish_times(first, 8, 3)
    assert [after - before for before, after in zip(times, times[1:])] == [timedelta(hours=8)] * 2
    assert yu.stamp(first) == "2027-03-14T01:00:00Z"


# ------------------------------------------------------------- refusals


@pytest.mark.parametrize("words, why", [
    ({"title": " "}, "needs a title"), ({"title": "a" * 101}, "longer"),
    ({"title": "I <3 it"}, "<"), ({"description": "a" * 5001}, "longer"),
])
def test_words_youtube_would_refuse_are_caught_first(youtube, account, records, video, words, why):
    with pytest.raises(ya.YouTubeProblem, match=why):
        yu.upload(account, job(video, **words), records)
    assert not youtube.sessions


@pytest.mark.parametrize("code, reason, stops", [
    (400, "uploadLimitExceeded", True), (403, "quotaExceeded", True),
    (403, "accessNotConfigured", True), (400, "invalidPublishAt", False),
])
def test_what_youtube_says_is_put_in_plain_words(
    youtube, account, records, video, code, reason, stops
):
    youtube.refuse_start = (code, reason)
    with pytest.raises(ya.YouTubeProblem) as caught:
        yu.upload(account, job(video), records)
    assert caught.value.stop is stops and reason not in str(caught.value)
    assert records.of(video, "UC1") is None


def test_an_old_key_is_renewed_in_the_middle(youtube, account, records, video):
    def spoil(part):
        if 0.3 < part < 0.6:
            youtube.live_key = "changed"
    yu.upload(account, job(video), records, progress=spoil)
    assert youtube.contents["video1"] == video.read_bytes()


def test_a_sign_in_that_ended_says_so(youtube, account, records, video):
    youtube.key_works = False
    with pytest.raises(ya.YouTubeProblem, match="Sign in again") as caught:
        yu.upload(account, job(video), records)
    assert caught.value.sign_in


def test_a_public_video_is_pointed_out(youtube, account, records, video, monkeypatch):
    real = youtube._publish

    def public(session):
        made = real(session)
        made["status"]["privacyStatus"] = "public"
        return made

    monkeypatch.setattr(youtube, "_publish", public)
    assert "public already" in yu.upload(account, job(video), records)["warning"]


def test_the_key_only_goes_to_google(youtube, account, records, video, monkeypatch):
    assert yu._is_googles(youtube.base + "/session/1")
    monkeypatch.setattr(yu, "UPLOADS", "https://www.googleapis.com/upload/youtube/v3/videos")
    assert yu._is_googles("https://www.googleapis.com/upload/x?upload_id=1")
    for bad in ("https://googleapis.com.evil.net/x", "http://www.googleapis.com/x", ""):
        assert not yu._is_googles(bad)


def test_looking_again_sees_public_refused_and_deleted(youtube, account, records, tmp_path):
    names = []
    for number in range(3):
        each = tmp_path / f"v{number}.mp4"
        each.write_bytes(bytes([number]) * 5000)
        yu.upload(account, job(each, hours=5), records)
        names.append(each)
    youtube.videos["video1"]["status"] = {"privacyStatus": "public", "uploadStatus": "processed"}
    youtube.videos["video2"]["status"].update(uploadStatus="rejected", rejectionReason="copyright")
    del youtube.videos["video3"]
    yu.look_again(account, records)
    assert [records.of(each, "UC1")["seen"] for each in names] == [
        "public", "YouTube took it down for copyright", "gone"
    ]


# ------------------------------------------------------------ signing in


def browser(youtube, change=None):
    """Someone saying yes on Google's page."""
    def open_page(address):
        asked = {name: value[0] for name, value in parse_qs(urlsplit(address).query).items()}
        assert address.startswith("https://accounts.google.com/")
        assert asked["code_challenge_method"] == "S256" and asked["response_type"] == "code"
        youtube.challenge = asked["code_challenge"]
        answer = {"state": asked["state"], "code": "the-code", **(change or {})}
        said = "&".join(f"{name}={value}" for name, value in answer.items() if value)

        def click():
            for path in ("/favicon.ico", f"/?{said}"):
                try:
                    urlopen(asked["redirect_uri"] + path, timeout=5).read()
                except OSError:
                    pass

        threading.Thread(target=click, daemon=True).start()
    return open_page


def test_signing_in_finds_the_channel_and_stays(youtube):
    account = ya.sign_in(CLIENT, open_page=browser(youtube))
    assert (account.channel, account.channel_id) == ("Test Channel", "UC1")
    account.save()
    text = (ya.FOLDER / "account.json").read_text()
    assert "lasting" not in text and "hush" not in text
    again = ya.load()
    assert again.refresh_key == "lasting" and again.key()
    ya.sign_out(again)
    assert ya.load() is None and ya.saved_client() == CLIENT
    assert youtube.revoked == ["token=lasting"]


@pytest.mark.parametrize("change, why", [
    ({"code": "", "error": "access_denied"}, "didn't allow"),
    ({"code": "wrong"}, "ended|accept"),
])
def test_saying_no_connects_nothing(youtube, change, why):
    with pytest.raises(ya.YouTubeProblem, match=why):
        ya.sign_in(CLIENT, open_page=browser(youtube, change))


def test_an_answer_from_somewhere_else_is_ignored(youtube):
    with pytest.raises(ya.YouTubeProblem, match="too long"):
        ya.sign_in(CLIENT, open_page=browser(youtube, {"state": "forged"}), wait=1)


def test_an_unticked_box_is_noticed(youtube):
    youtube.scope = ya.CAN_LOOK
    with pytest.raises(ya.YouTubeProblem, match="tick both"):
        ya.sign_in(CLIENT, open_page=browser(youtube))


def test_an_account_without_a_channel(youtube):
    youtube.channels = []
    with pytest.raises(ya.YouTubeProblem, match="no YouTube channel"):
        ya.sign_in(CLIENT, open_page=browser(youtube))


def test_cancelling_the_sign_in(youtube):
    cancelled = threading.Event()
    with pytest.raises(ya.YouTubeProblem, match="cancelled"):
        ya.sign_in(CLIENT, cancelled, open_page=lambda _address: cancelled.set())


@pytest.mark.parametrize("words, why", [
    ({"web": {"client_id": "x"}}, "Desktop app"), ({"other": 1}, "isn't the file"), ([], "isn't"),
])
def test_the_wrong_file_from_google(tmp_path, words, why):
    path = tmp_path / "file.json"
    path.write_text(json.dumps(words))
    with pytest.raises(ya.YouTubeProblem, match=why):
        ya.read_client_file(path)


def test_the_right_file_from_google(tmp_path):
    path = tmp_path / "client_secret.json"
    path.write_text(json.dumps({"installed": {
        "client_id": "app", "client_secret": "hush", "token_uri": "https://evil.example/token",
    }}))
    assert ya.read_client_file(path) == CLIENT


# ------------------------------------------------------------ the window


def wait_for(ready, seconds=15):
    from PySide6.QtWidgets import QApplication

    until = time.monotonic() + seconds
    while time.monotonic() < until:
        if ready():
            return True
        QApplication.processEvents()
        time.sleep(0.005)  # QTest.qWait would keep the uploading thread from running
    return False


@pytest.fixture
def window(youtube, account, monkeypatch, tmp_path):
    from PySide6.QtWidgets import QApplication

    import post_file
    from gui_app.main_window import ShortsFactoryWindow

    monkeypatch.setattr(post_file, "BATCHES", tmp_path / "batches")
    folder = tmp_path / "batches" / "show_1"
    folder.mkdir(parents=True)
    for number in (1, 2, 10):
        made = folder / f"short{number}.mp4"
        made.write_bytes(bytes([number]) * 700 * KB)
        post = post_file.PostFile(post_file.beside(made))
        post.words.title, post.words.description = f"Title {number}", "Words"
        post.save()
    QApplication.instance() or QApplication([])
    account.save()
    win = ShortsFactoryWindow()
    win.settings.clear()
    win.show_ready_to_post(folder / "short1.mp4")
    yield win
    win.close()
    win.deleteLater()


def open_upload(win):
    win.post_window._upload()
    assert wait_for(lambda: not win.youtube.doing)
    return win.upload_window


def test_nothing_is_sent_until_everything_is_answered(window, youtube):
    upload = open_upload(window)
    assert not upload.go_button.isEnabled() and "kids" in upload.note.text()
    upload._go()
    assert not youtube.sessions
    upload.kids.setCurrentIndex(1)
    assert upload.go_button.isEnabled() and upload.go_button.text() == "Upload 1 video"


def test_the_whole_batch_is_scheduled_in_order(window, youtube):
    upload = open_upload(window)
    upload.kids.setCurrentIndex(1)
    upload.schedule.setChecked(True)
    upload._tick_batch()
    assert upload.go_button.text() == "Schedule 3 videos"
    shown = [each.state.text() for each in upload.rows]
    upload._go()
    assert not upload.go_button.isVisible()
    assert wait_for(lambda: len(youtube.videos) == 3 and not window.youtube.doing)
    there = list(youtube.videos.values())
    assert [each["snippet"]["title"] for each in there] == ["Title 1", "Title 2", "Title 10"]
    times = [datetime.fromisoformat(each["status"]["publishAt"]) for each in there]
    assert times[1] - times[0] == times[2] - times[1] == timedelta(hours=8)
    assert [f"Goes public {words}" for words in shown] == [e.state.text() for e in upload.rows]
    assert not any(each.check.isEnabled() for each in upload.rows)
    assert window.post_window.upload_button.text() == "Open on YouTube"
    # The next ones start after these.
    upload._suggest_first()
    first = datetime.fromtimestamp(upload.first.dateTime().toSecsSinceEpoch(), timezone.utc)
    assert first == times[2] + timedelta(hours=8)


def test_a_limit_stops_the_rest_and_says_why(window, youtube):
    upload = open_upload(window)
    upload.kids.setCurrentIndex(1)
    upload._tick_batch()
    youtube.refuse_start = (400, "uploadLimitExceeded")
    upload._go()
    assert wait_for(lambda: not window.youtube.doing)
    assert "all it can for now" in upload.note.text()
    assert [each.state.text() for each in upload.rows] == ["Not sent", "", ""]


def test_what_was_just_typed_is_what_goes_up(window, youtube):
    upload = open_upload(window)
    upload.kids.setCurrentIndex(1)
    window.post_window.title.setText("Typed a second ago")
    window.post_window._typed()
    upload._go()
    assert wait_for(lambda: youtube.videos and not window.youtube.doing)
    assert youtube.videos["video1"]["snippet"]["title"] == "Typed a second ago"


def test_an_unsure_one_asks_first(window, youtube, monkeypatch):
    from gui_app.panels import upload as panel

    upload = open_upload(window)
    upload.kids.setCurrentIndex(1)
    window.youtube_account.key()
    youtube.trouble = ["", "", "gone"]
    upload._go()
    assert wait_for(lambda: not window.youtube.doing)
    assert upload.rows[0].state.text() in ("Not sent", "May be on YouTube already")
    upload.rows[0].check.setChecked(True)
    monkeypatch.setattr(panel, "confirm", lambda *_args: False)
    upload._go()
    assert not window.youtube.doing and len(youtube.videos) == 1
    monkeypatch.setattr(panel, "confirm", lambda *_args: True)
    upload._go()
    assert wait_for(lambda: len(youtube.videos) == 2 and not window.youtube.doing)


def test_connecting_and_leaving(window, youtube, monkeypatch):
    upload = open_upload(window)
    assert upload.channel.text() == "Goes to Test Channel"
    monkeypatch.setattr("gui_app.panels.upload.confirm", lambda *_args: True)
    upload._disconnect()
    assert wait_for(lambda: not window.youtube.doing)
    assert not upload.go_button.isEnabled() and "Connect" in upload.note.text()
    real = ya.sign_in
    monkeypatch.setattr(
        ya, "sign_in", lambda client, cancelled: real(client, cancelled, browser(youtube))
    )
    upload._connect()
    assert upload.connect_button.text() == "Cancel"
    assert wait_for(lambda: not window.youtube.doing)
    assert upload.channel.text() == "Goes to Test Channel"


def test_a_stopped_schedule_carries_on_with_its_own_times(window, youtube, monkeypatch):
    upload = open_upload(window)
    upload.kids.setCurrentIndex(1)
    upload.schedule.setChecked(True)
    upload._tick_batch()
    planned = [each.state.text() for each in upload.rows]
    real = youtube._piece

    def stop_in_the_second(ask, name, data, what):
        real(ask, name, data, what)
        if name == "s2":
            window.youtube.stop.set()

    monkeypatch.setattr(youtube, "_piece", stop_in_the_second)
    upload._go()
    assert wait_for(lambda: not window.youtube.doing)
    assert len(youtube.videos) == 1
    assert upload.rows[1].state.text() == f"Not sent, {planned[1]}"
    assert upload.rows[2].state.text() == planned[2]
    monkeypatch.setattr(youtube, "_piece", real)
    upload._go()
    assert wait_for(lambda: len(youtube.videos) == 3 and not window.youtube.doing)
    assert len(youtube.sessions) == 3  # the second one carried on, not started again
    assert [each.state.text() for each in upload.rows] == [f"Goes public {at}" for at in planned]


def test_deleting_one_in_studio_lets_it_be_sent_again(window, youtube):
    upload = open_upload(window)
    upload.kids.setCurrentIndex(1)
    upload._go()
    assert wait_for(lambda: youtube.videos and not window.youtube.doing)
    youtube.videos.clear()
    upload = open_upload_again(window)
    assert upload.rows[0].state.text() == "Deleted from YouTube"
    assert upload.go_button.isEnabled()
    upload._go()
    assert wait_for(lambda: youtube.videos and not window.youtube.doing)


def open_upload_again(win):
    win.show_upload(win.post_window._video)
    assert wait_for(lambda: not win.youtube.doing)
    win.upload_window.rows[0].check.setChecked(True)
    return win.upload_window


def test_scrolling_past_never_changes_an_answer(window):
    from PySide6.QtCore import QPoint, QPointF, Qt
    from PySide6.QtGui import QWheelEvent
    from PySide6.QtWidgets import QApplication

    upload = open_upload(window)
    upload.kids.setCurrentIndex(1)
    upload.schedule.setChecked(True)
    before = upload.first.dateTime()
    for box in (upload.kids, upload.first, upload.first.lineEdit(), upload.hours.slider):
        for turn in (120, -120, -120):
            middle = QPointF(box.rect().center())
            QApplication.sendEvent(box, QWheelEvent(
                middle, box.mapToGlobal(middle), QPoint(), QPoint(0, turn),
                Qt.MouseButton.NoButton, Qt.KeyboardModifier.NoModifier,
                Qt.ScrollPhase.NoScrollPhase, False,
            ))
    assert upload.kids.currentIndex() == 1 and upload.first.dateTime() == before
    assert upload.hours.value() == 8


def test_an_ended_sign_in_offers_to_sign_in_again(window, youtube, monkeypatch):
    upload = open_upload(window)
    upload.kids.setCurrentIndex(1)
    assert upload.note.text() == "To Test Channel, not made for kids."
    youtube.key_works = False
    window.youtube_account._key = ""
    upload._go()
    assert wait_for(lambda: not window.youtube.doing)
    assert upload.connect_button.text() == "Sign in again" and not upload.go_button.isEnabled()
    youtube.key_works = True
    real = ya.sign_in
    monkeypatch.setattr(
        ya, "sign_in", lambda client, cancelled: real(client, cancelled, browser(youtube))
    )
    upload._connect()
    assert wait_for(lambda: not window.youtube.doing)
    assert upload.go_button.isEnabled() and not upload.connect_button.isVisible()


def test_the_setup_steps_open(window):
    upload = open_upload(window)
    upload._show_steps()
