"""A pasted transcript tells the titles who did what, for the right clip only."""

from __future__ import annotations

import io
import json

import pytest

import episode_transcript
import post_file
import post_words
from post_words import ClipFacts
from test_post_words import _video, _wait, folders, window  # noqa: F401

PAGE = """Sign In
Explore
Airdate: November 11, 2010
Episode №: 143

SpongeBob: Okay, Patrick, on the count of three we'll jump on, okay?
Patrick: Gotcha, pal. Oh, wait, I can't count that high. Can we just jump on the count of one?
[They come to a cliff. The train is still riding off.]
SpongeBob: Patrick, hop up on my back.
Patrick: [crying] Are you crazy? I don't think this is the right time for a piggyback ride.
Incidental 41: [over radio] This is Central Control to engine five.
Fish #2: I've got places to be.
Mr. Krabs: Third step's always sea salt.
SpongeBob: That's funny, I remember turmeric third.
Mr. Krabs: I'll just go and fetch the formula from me safe.
Plankton: [flies out of the safe on a rocket] I got your formula!
Community content is available under CC-BY-SA
"""
HEARD = ["Oh, wait, I can't count that high.", "Can we just jump on the count of one?",
         "Hop up on my back.", "I am breezy.", "This is the right time for a piggyback ride."]
SCENE = tuple(episode_transcript.scene(PAGE, HEARD))


def _finished(name, source, lines):
    clip = post_file.Clip(source, "00:00:01.000", "00:00:40.000", list(lines))
    return post_file.attach(post_file.make(clip), _video(post_file.WORK_DIR / "rendered", name))


def _facts():
    names = frozenset({"patrick", "spongebob"})
    return ClipFacts(HEARD, "SpongeBob", "Caper", names, scene=SCENE)


def test_the_page_around_the_transcript_is_left_out():
    who = [name for name, _ in episode_transcript.lines_of(PAGE)]
    assert who[:3] == ["SpongeBob", "Patrick", ""]
    assert not {"Airdate", "Episode №"} & set(who)
    assert "a fish" in " ".join(who).lower() and "41" not in " ".join(who)


def test_a_clip_is_found_by_its_words_even_when_some_are_misheard():
    assert SCENE[0].startswith("Patrick: Gotcha") and SCENE[-1].startswith("Patrick: [crying]")


def test_another_episode_does_not_match():
    other = ["Dewey, get out of the bathtub right now.", "I told you not to paint the dog again."]
    assert episode_transcript.scene(PAGE, other) == []
    assert episode_transcript.scene("", HEARD) == []


def test_text_without_names_is_turned_down():
    assert episode_transcript.problem_with("I can't count that high.\n" * 20)
    assert not episode_transcript.problem_with(PAGE)


def test_each_episode_keeps_its_own():
    episode_transcript.save("One.mp4", PAGE)
    assert episode_transcript.load("one.MP4").strip() == PAGE.strip()
    assert episode_transcript.load("two.mp4") == ""
    episode_transcript.save("One.mp4", " ")
    assert episode_transcript.load("One.mp4") == ""


def test_with_one_the_title_says_who_did_what():
    answer = {"titles": ["Patrick says he can't count", "Patrick refuses a piggyback ride at the cliff"],
              "best": 1, "descriptions": ["Patrick can't count to three."], "comments": []}
    words = post_words.choose(answer, post_words.spoken_lines(_facts()), _facts())
    assert words.title == "Patrick refuses a piggyback ride at the cliff"  # doing beats saying
    assert words.description.startswith("Patrick can't count")
    without = ClipFacts(HEARD, "SpongeBob", "Caper", frozenset({"patrick"}))
    assert post_words.choose(answer, post_words.spoken_lines(without), without).title.startswith('"')


def test_lines_quoted_from_it_have_no_names_or_actions():
    said = post_words.spoken_lines(_facts())
    assert said and not any("Patrick:" in line or "[" in line or "breezy" in line for line in said)


def test_the_ai_is_told_who_says_what():
    prompt = post_words.words_prompt(_facts())
    assert "- Patrick: Gotcha, pal." in prompt and "Nobody's name is marked" not in prompt


@pytest.mark.parametrize("installed, used", [
    (["gemma4:e4b", "llama3.1:8b"], "gemma4:e4b"), (["llama3.1:8b"], "llama3.1:8b"),
])
def test_the_title_ai_is_only_used_when_installed(monkeypatch, installed, used):
    answer = json.dumps({"models": [{"name": name} for name in installed]}).encode()
    monkeypatch.setattr(post_words, "urlopen", lambda *_a, **_k: io.BytesIO(answer))
    assert post_words.title_model() == used


# ------------------------------------------------------- the window


def test_saving_one_writes_new_words_but_not_over_typed_ones(window, monkeypatch):  # noqa: F811
    first, mine = (_finished(name, source="pasted.mp4", lines=HEARD) for name in ("short1.mp4", "short2.mp4"))
    mine.words.title, mine.changed_by_hand = "Mine", True
    mine.save()
    monkeypatch.setattr(post_words, "write", lambda facts, **_k: post_words.PostWords(facts.scene[0]))
    window.show_ready_to_post()
    window.show_transcript("pasted.mp4")
    pasted = window.transcript_window
    assert not pasted.save_button.isEnabled()
    pasted.text.setPlainText(PAGE)
    assert "1 finished video." in pasted.note.text()
    pasted.save_button.click()
    assert _wait(lambda: not window.post_writer.busy)
    assert post_file.load(first.path).words.title.startswith("Patrick: Gotcha")
    assert post_file.load(mine.path).words.title == "Mine"
    assert window.post_window.transcript_button.text() == "Change it"


def test_the_wrong_episode_is_pointed_out(window):  # noqa: F811
    _finished("short1.mp4", source="other.mp4", lines=["Dewey, get out of the bathtub right now."])
    window.show_transcript("other.mp4")
    window.transcript_window.text.setPlainText(PAGE)
    assert "right episode?" in window.transcript_window.note.text()


def test_with_no_episode_there_is_nothing_to_save(window, monkeypatch):  # noqa: F811
    monkeypatch.setattr(post_file, "finished_videos", lambda: [])
    window.show_transcript()
    window.transcript_window.text.setPlainText(PAGE)
    assert not window.transcript_window.save_button.isEnabled()


def test_removing_it_goes_back_to_none(window):  # noqa: F811
    episode_transcript.save("gone.mp4", PAGE)
    _finished("short1.mp4", "gone.mp4", HEARD)
    window.show_transcript("gone.mp4")
    assert window.transcript_window.text.toPlainText().strip() == PAGE.strip()
    window.transcript_window.remove_button.click()
    assert episode_transcript.load("gone.mp4") == ""
    assert not window.transcript_window.remove_button.isVisible()


def test_a_title_typed_while_it_is_open_is_kept(window, monkeypatch):  # noqa: F811
    made = _finished("short1.mp4", "typed.mp4", HEARD)
    monkeypatch.setattr(post_words, "write", lambda *_a, **_k: post_words.PostWords("From the AI"))
    window.show_ready_to_post()
    window.show_transcript("typed.mp4")
    window.transcript_window.text.setPlainText(PAGE)
    window.post_window.title.setText("Typed just now")
    window.post_window._typed()  # not saved yet: that waits for a pause in typing
    window.transcript_window.save_button.click()
    assert _wait(lambda: not window.post_writer.busy)
    assert post_file.load(made.path).words.title == "Typed just now"
