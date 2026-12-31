"""Titles and descriptions: only true ones are kept, there is always something
to post, and nothing typed by hand is ever lost."""

from __future__ import annotations

import json
import threading
from datetime import datetime
from types import SimpleNamespace

import pytest
from PySide6.QtWidgets import QApplication

import post_file
import post_words
from post_words import ClipFacts, PostWords

LINES = [
    "Okay, Patrick, on the count of three.",
    "Oh, wait, I can't count that high.",
    "Can we just jump on the count of one?",
    "Patrick, hop up on my back.",
]
FACTS = ClipFacts(LINES, "SpongeBob SquarePants", "Great Patty Caper",
                  frozenset({"patrick", "spongebob"}))


@pytest.fixture(autouse=True)
def folders(tmp_path, monkeypatch):
    monkeypatch.setattr(post_file, "WORK_DIR", tmp_path / "output")
    monkeypatch.setattr(post_file, "BATCHES", tmp_path / "batches")
    monkeypatch.setattr(post_file, "SHOWS", tmp_path / "output" / "posts" / "shows.json")


def _video(folder, name="short1.mp4"):
    folder.mkdir(parents=True, exist_ok=True)
    (folder / name).write_bytes(b"video")
    return folder / name


def _clip(**changes):
    return post_file.Clip(
        "great patty caper.mp4", "00:13:47.360", "00:14:38.240", list(LINES), **changes
    )


@pytest.mark.parametrize("title, why", [
    ("Patrick jumps on a trampoline", "not in the clip: trampolin"),
    ("Patrick's wild count", "could fit any video"),
    ("Someone can't count to three", "doesn't say who"),
    ("Patrick is very happy", "nothing from the clip in it"),
    ("Patrick: the count of three", "has a colon"),
    ("Patrick can't count, no copyright intended", "legal claim"),
    ("Patrick counts", "2 words"),
])
def test_titles_that_are_made_up_or_stale_are_left_out(title, why):
    assert post_words.title_problem(title, FACTS) == why


def test_a_true_title_is_kept():
    assert post_words.title_problem("Patrick can't count to three", FACTS) == ""


def test_a_shorts_title_is_a_line_really_said_and_the_ideas_come_after():
    lines = post_words.spoken_lines(FACTS)
    words = post_words.choose({"titles": ["Patrick can't count to three"]}, lines, FACTS)
    assert words.title == '"I can\'t count that high" | SpongeBob SquarePants'
    assert "Patrick can't count to three" in words.other_titles


def test_a_recaps_title_comes_from_the_ai_because_the_narrator_says_who_did_what():
    facts = ClipFacts(["Patrick can't count to three."], "SpongeBob", "", frozenset({"patrick"}),
                      told=True)
    assert post_words.funniest_lines(facts, host="", model="") == []
    words = post_words.choose({"titles": ["Patrick can't count to three"]}, [], facts)
    assert words.title == "Patrick can't count to three"


def test_without_the_ai_there_is_still_something_to_post():
    words = post_words.write(FACTS)
    assert words.title and words.comment
    assert any(line.rstrip(".") in words.description for line in LINES)
    assert 'From SpongeBob SquarePants, "Great Patty Caper".' in words.description
    assert "#shorts #spongebobsquarepants" in words.description


def test_a_clip_with_nothing_said_still_gets_a_title():
    assert post_words.write(ClipFacts([], "", "Great Patty Caper")).title


def test_a_blocked_word_never_reaches_the_file(monkeypatch):
    monkeypatch.setattr(post_words, "find_guarded_term", lambda text: "count" in text.lower())
    monkeypatch.setattr(post_words, "record_guarded_term_incident", lambda **_: None)
    said = []
    words = post_words.choose(
        {"titles": ["Patrick can't count to three"], "descriptions": ["Patrick can't count."]},
        post_words.spoken_lines(FACTS), FACTS, said.append,
    )
    assert "count" not in f"{words.title} {words.description} {words.comment}".lower()
    assert "count" not in " ".join(said)


@pytest.mark.parametrize("file, name", [
    ("s17e9b farmers market feud.mp4", "Farmers Market Feud"),
    ("s17e7a my tighty whiteys.mp4", "My Tighty Whiteys"),
    ("Malcom_In_The_Middle.mp4", "Malcom In The Middle"),
    ("Recording 2026-10-22 164001.mp4", ""),
    ("SpongeBob SquarePants S02E09 Survival of the Idiots&Dumped 1080p SKST WEB-DL.mkv",
     "Survival of the Idiots&Dumped"),
])
def test_the_episodes_name_comes_from_the_file(file, name):
    assert post_file.episode_name(file) == name


def test_the_text_file_reads_back_as_it_was_written(tmp_path):
    post = post_file.PostFile(
        tmp_path / "short1.txt",
        PostWords("A title", "One.\n\nTITLE\nstill the description\n\n#shorts", "Why?", ["B", "C"]),
        "SpongeBob", "Caper", "a.mp4", "00:00:01.000", "00:00:09.000", lines=LINES,
    )
    post.save()
    assert post_file.load(post.path) == post


def test_exporting_again_keeps_words_changed_by_hand():
    rendered = post_file.WORK_DIR / "rendered"
    first = post_file.attach(post_file.make(_clip()), _video(rendered))
    first.words.title, first.changed_by_hand = "My own title", True
    first.save()
    again = post_file.attach(post_file.make(_clip()), _video(rendered, "short2.mp4"))
    assert post_file.load(again.path).words.title == "My own title"


def test_exporting_another_clip_does_not_borrow_them():
    rendered = post_file.WORK_DIR / "rendered"
    first = post_file.attach(post_file.make(_clip()), _video(rendered))
    first.words.title, first.changed_by_hand = "My own title", True
    first.save()
    other = _clip()
    other.start = "00:00:05.000"
    second = post_file.attach(post_file.make(other), _video(rendered, "short2.mp4"))
    assert second.words.title != "My own title"


def test_the_show_is_asked_once_and_a_typed_one_wins(monkeypatch):
    asked = []
    monkeypatch.setattr(post_words, "guess_show", lambda *_a: asked.append(1) or "SpongeBob")
    names = frozenset()
    assert post_file.show_of("a.mp4", names, "") == "SpongeBob"
    post_file.remember_show("a.mp4", "Rugrats")
    assert post_file.show_of("a.mp4", names, "") == "Rugrats" and len(asked) == 1


def test_changing_the_show_updates_the_description():
    post = post_file.make(_clip(show="Rugrats"))
    post_file.change_show(post, "SpongeBob SquarePants")
    assert "Rugrats" not in post.words.description
    assert "#spongebobsquarepants" in post.words.description
    assert "Rugrats" not in post.words.title


def test_changing_the_show_keeps_a_description_typed_by_hand():
    post = post_file.make(_clip(show="Rugrats"))
    post.words.description = "Mine.\n\nMore of mine.\n\n#shorts #mytag"
    post_file.change_show(post, "SpongeBob")
    assert post.words.description == (
        'Mine.\n\nMore of mine.\n\nFrom SpongeBob, "Great Patty Caper".\n\n'
        "#shorts #spongebob #mytag"
    )
    post.words.description = "Only mine."
    post_file.change_show(post, "Rugrats")
    assert post.words.description == "Only mine."


def test_a_second_recap_does_not_get_the_first_ones_typed_words():
    def recap(folder, line):
        clip = post_file.Clip("c.mp4", "", "", [line], kind=post_file.RECAP, show="SpongeBob")
        return post_file.attach(
            post_file.make(clip), _video(post_file.WORK_DIR / folder, "final_recap.mp4")
        )

    first = recap("recap_one", "Patrick can't count to three.")
    first.words.title, first.changed_by_hand = "My own title", True
    first.save()
    assert recap("recap_two", "Plankton steals the key.").words.title != "My own title"
    assert recap("recap_again", "Patrick can't count to three.").words.title == "My own title"


def test_a_line_that_may_be_misheard_is_used_last():
    segment = {"start": 0, "end": 4, "text": "I never took a solomose.", "words": [
        {"word": "I", "probability": 0.01}, {"word": "never", "probability": 0.99},
        {"word": "took", "probability": 0.99}, {"word": "a", "probability": 0.5},
        {"word": "solomose.", "probability": 0.42},
    ]}
    assert post_file.unsure_words([segment]) == ["a solomose"]
    clip = _clip()
    clip.lines, clip.unsure = [segment["text"], "The solomose key is here somewhere."], ["a solomose"]
    post = post_file.attach(post_file.make(clip), _video(post_file.WORK_DIR / "rendered"))
    assert "key" in post.words.title and "a solomose" in post.words.other_titles[0]
    assert post_file.load(post.path).unsure == ["a solomose"]


def test_a_shorts_comment_and_description_do_not_say_who_did_it():
    answer = {"descriptions": ["Patrick can't count to three.", "Nobody can count that high."],
              "comments": ["Did Patrick's friend jump?", "Can you count that high?"]}
    lines = post_words.spoken_lines(FACTS)
    words = post_words.choose(answer, lines, FACTS)
    assert words.description.startswith("Nobody can count")
    assert words.comment == "Can you count that high?"
    told = ClipFacts(LINES, "", "", FACTS.names, told=True)
    assert post_words.choose(answer, lines, told).comment == "Did Patrick's friend jump?"


def test_a_wrong_show_is_put_right_for_the_whole_episode():
    folder = post_file.BATCHES / "caper_1"
    posts = [post_file.attach(post_file.make(_clip(show=show)), _video(folder, f"0{n}.mp4"))
             for n, show in enumerate(("Rugrats", "Rugrats", "Mine"))]
    post_file.change_show_everywhere(posts[0], "SpongeBob")
    saved = [post_file.load(post.path) for post in posts]
    assert [post.show for post in saved] == ["SpongeBob", "SpongeBob", "Mine"]
    assert "#spongebob" in saved[1].words.description


def test_an_older_batch_can_still_get_words(tmp_path):
    folder = post_file.BATCHES / "caper_1"
    video = _video(folder, "01_a.mp4")
    said = tmp_path / "said.json"
    said.write_text(json.dumps({"segments": [
        {"start": 1, "end": 3, "text": "Before it."}, {"start": 5, "end": 8, "text": LINES[1]},
    ]}), encoding="utf-8")
    (folder / "_run").mkdir()
    (folder / "_run" / "batch.json").write_text(json.dumps({"transcript": str(said), "clips": [
        {"video": str(video), "source_video": "caper.mp4", "start_timestamp": "00:00:04.000",
         "end_timestamp": "00:00:09.000"}]}), encoding="utf-8")
    assert post_file.clip_of(video).lines == [LINES[1]]
    assert post_file.clip_of(_video(folder, "02_b.mp4")) is None


# ------------------------------------------------------- the window


@pytest.fixture
def window():
    from gui_app.main_window import ShortsFactoryWindow

    app = QApplication.instance() or QApplication([])
    window = ShortsFactoryWindow()
    window.thumbnails.request = window.thumbnails.add = lambda *_a: None
    yield window
    window.close()
    window.deleteLater()
    app.processEvents()


def _wait(condition):
    from PySide6.QtTest import QTest

    for _ in range(100):
        if condition():
            return True
        QTest.qWait(20)
    return False


def _finished(name="short1.mp4", **changes):
    return post_file.attach(
        post_file.make(_clip(**changes)), _video(post_file.WORK_DIR / "rendered", name)
    )


def test_what_is_typed_is_saved_when_the_window_closes(window):
    post = _finished()
    window.show_ready_to_post()
    window.post_window.title.setText("Typed title")
    window.post_window._typed()
    window.post_window.description.setText("Typed description")
    window.post_window.close()
    saved = post_file.load(post.path)
    assert (saved.words.title, saved.words.description) == ("Typed title", "Typed description")
    assert saved.changed_by_hand


def test_looking_changes_nothing(window):
    post = _finished()
    before = post.path.read_bytes()
    _finished("short2.mp4")
    window.show_ready_to_post()
    window.post_window.choose(1)
    window.post_window.choose(0)
    window.post_window.close()
    assert post.path.read_bytes() == before


def test_another_title_swaps_places_with_the_one_in_use(window):
    post = _finished()
    title, idea = post.words.title, post.words.other_titles[0]
    window.show_ready_to_post()
    window.post_window._use_title(idea)
    saved = post_file.load(post.path).words
    assert saved.title == idea and title in saved.other_titles


def test_copy_copies_what_is_shown(window):
    _finished()
    window.show_ready_to_post()
    window.post_window.title.setText("Now showing")
    copy = [b for b in window.post_window.findChildren(type(window.post_button))
            if b.accessibleName() == "Copy the title"][0]
    copy.click()
    assert QApplication.clipboard().text() == "Now showing"


def test_a_single_export_gets_its_words_with_cuts_and_fixes(window, tmp_path):
    window.video_path = tmp_path / "caper.mp4"
    window.start_ms, window.end_ms = 1000, 9000
    window.source_transcript_segments = [
        {"start_ms": 1000, "end_ms": 3000, "text": LINES[0]},
        {"start_ms": 3000, "end_ms": 5000, "text": "I cant cownt that high."},
        {"start_ms": 5000, "end_ms": 7000, "text": LINES[2]},
        {"start_ms": 12000, "end_ms": 14000, "text": "Much later."},
    ]
    window.manual_cut_segments = {(1000, 3000)}
    window.transcript_corrections = {(3000, 5000): "I can't count that high."}
    window.remember_clip_for_post()
    video = _video(post_file.WORK_DIR / "rendered")
    window.write_post_for_export(video)
    assert window.post_button.text() == "Ready to post (1)"
    assert _wait(lambda: not window.post_is_being_written(video))
    saved = post_file.load(post_file.beside(video))
    assert saved.lines == ["I can't count that high.", LINES[2]]
    window.show_ready_to_post()
    assert window.post_button.text() == "Ready to post"


def test_a_finished_recap_gets_its_words_from_the_script(window):
    folder = post_file.WORK_DIR / "recap_caper"
    video = _video(folder, "final_recap.mp4")
    (folder / "recap_script.json").write_text(
        json.dumps({"segments": [{"text": "Patrick can't count to three. <chuckle>"}]}),
        encoding="utf-8",
    )
    (folder / "episode_identity.json").write_text(json.dumps({
        "title": "SpongeBob", "episode_title": "Caper", "query": {"source_filename": "c.mp4"},
    }), encoding="utf-8")
    window.write_post_for_recap(SimpleNamespace(root=folder, final_recap_path=video))
    assert _wait(lambda: not window.post_is_being_written(video))
    saved = post_file.load(folder / "final_recap.txt")
    assert (saved.kind, saved.show, saved.episode) == ("Recap", "SpongeBob", "Caper")
    assert "<" not in "".join(saved.lines) and saved.words.title


def test_write_new_ones_replaces_them(window, monkeypatch):
    post = _finished()
    window.show_ready_to_post()
    monkeypatch.setattr(post_words, "write", lambda *_a, **_k: PostWords("Fresh", "New.", "Eh?"))
    window.post_window._write_again()
    assert not window.post_window.title.isEnabled()
    assert _wait(lambda: window.post_window.title.isEnabled())
    assert window.post_window.title.text() == "Fresh"
    assert post_file.load(post.path).words.title == "Fresh"


def test_another_video_finishing_does_not_move_the_cursor(window):
    _finished()
    window.show_ready_to_post()
    box = window.post_window.description
    box.setText("Half a sentence ")
    cursor = box.textCursor()
    cursor.setPosition(6)
    box.setTextCursor(cursor)
    window.note_new_posts(1)
    assert box.textCursor().position() == 6 and box.text() == "Half a sentence "


def test_closing_the_app_never_leaves_a_video_without_words(window, monkeypatch):
    from gui_app.mixins import posting

    started, let_go = [], threading.Event()

    def stuck(*_a, **_k):  # an answer that never comes, even when closing
        started.append(1)
        let_go.wait(20)
        raise OSError("stopped")

    monkeypatch.setattr(post_words, "ask", stuck)
    monkeypatch.setattr(posting, "CLOSING_SECONDS", 0.1)
    video = _video(post_file.WORK_DIR / "rendered")
    window.clip_being_exported = _clip()
    window.write_post_for_export(video)
    assert _wait(lambda: started)
    window.close()
    saved = post_file.load(post_file.beside(video))
    let_go.set()
    assert saved.words.title and saved.lines == LINES


def test_a_video_from_before_can_be_typed_for(window):
    video = _video(post_file.WORK_DIR / "rendered")
    window.show_ready_to_post()
    assert not window.post_window.again_button.isEnabled()
    window.post_window.title.setText("Mine")
    window.post_window._typed()
    window.post_window.save_now()
    assert post_file.load(post_file.beside(video)).words.title == "Mine"


def test_when_a_video_was_made():
    from gui_app.panels.ready_to_post import when

    now = datetime(2026, 12, 30, 21, 0)
    assert when(datetime(2026, 12, 30, 8, 5), now) == "Today, 8:05 AM"
    assert when(datetime(2026, 12, 29, 20, 5), now) == "Yesterday, 8:05 PM"
    assert when(datetime(2026, 12, 3, 0, 5), now) == "Dec 3, 12:05 AM"
