"""Transcripts on the graphics card, and the slower way when there isn't one."""

from __future__ import annotations

import sys
import types
from pathlib import Path

import pytest

import fast_listener
import subtitles


def _segment(*words):
    return {
        "start": words[0][1], "end": words[-1][2], "text": " ".join(w[0] for w in words),
        "words": [{"word": w[0], "start": w[1], "end": w[2], "probability": 0.9} for w in words],
    }


def _times(segments):
    return [(w["start"], w["end"]) for s in segments for w in s["words"]]


def test_a_word_before_a_pause_ends_later_but_never_past_the_next_one():
    said = [_segment(("Wait.", 1.0, 1.4), ("Now", 1.5, 1.8), ("go", 3.0, 3.3))]
    fast_listener.fix_times(said, [])
    assert _times(said) == [(1.0, 1.5), (1.5, pytest.approx(1.96)), (3.0, pytest.approx(3.46))]
    assert said[0]["end"] == pytest.approx(3.46)


def test_the_border_between_two_words_moves_together():
    said = [_segment(("count", 1.0, 1.4), ("that", 1.4, 1.6), ("high.", 1.6, 2.0), ("Oh", 2.0, 2.4))]
    fast_listener.fix_times(said, [])
    times = _times(said)
    assert times[0][1] == times[1][0] == pytest.approx(1.5)  # not past the middle of "that"
    assert times[2][1] == times[3][0] == 2.0  # a new sentence starts where it did
    assert all(start < end for start, end in times)


def test_a_word_does_not_start_in_the_silence_before_it():
    said = [_segment(("Hop", 5.0, 5.9), ("up", 5.9, 6.2))]
    fast_listener.fix_times(said, [1.0, 5.5])
    assert said[0]["words"][0]["start"] == said[0]["start"] == pytest.approx(5.42)


def test_nothing_said_is_fine():
    fast_listener.fix_times([], [1.0])


def test_only_spots_with_a_voice_are_heard_again():
    said = [_segment(("Hi", 1.0, 2.0)), _segment(("there", 5.0, 6.0))]
    assert fast_listener.empty_spots(said, [(1.0, 2.0), (3.0, 3.6), (6.1, 6.3)], 9.0) == [(2.0, 5.0)]
    long = fast_listener.empty_spots([], [(0.0, 70.0)], 70.0)
    assert len(long) == 3 and long[0][0] == 0.0 and long[-1][1] == pytest.approx(70.0)


@pytest.mark.parametrize("text, sure, kept", [
    (" Checkmate, Krabs!", -0.5, True), (" We'll be right back.", -0.84, False),
    (" Ha ha ha!", -0.9, True), (" Whoa, whoa!", -1.0, True), (" AHHHH!", -1.0, True),
    (" Mm-hmm.", -0.8, True), (" Ha ha!", -1.3, False), (" You", -1.03, False),
])
def test_a_second_listen_is_only_trusted_when_sure_or_just_a_sound(text, sure, kept):
    assert fast_listener.worth_keeping({"text": text, "sure": sure}) is kept


def test_a_stuck_line_or_letter_is_shortened():
    said = [_segment(("Whoa!", n, n + 0.5)) for n in range(9)] + [_segment(("No" + "o" * 40, 9.0, 9.9))]
    kept = fast_listener.without_loops(said)
    assert len(kept) == 4 and kept[-1]["words"][0]["word"] == kept[-1]["text"] == "Noooo"


@pytest.fixture
def old_whisper(monkeypatch):
    asked = []

    class Model:
        def transcribe(self, *_a, **_k):
            return {"segments": [_segment(("Slowly", 0.0, 0.5))], "text": "Slowly", "language": "en"}

    def load(name):
        asked.append(name)
        return Model()

    monkeypatch.setitem(sys.modules, "whisper", types.SimpleNamespace(load_model=load))
    monkeypatch.delenv("SHORTSFACTORY_WHISPER_MODEL", raising=False)
    return asked


def _transcribe():
    return subtitles.transcribe(Path("episode.mp4"), {"id": 1}, "ACCURATE", "medium")


def test_the_card_is_used_when_it_works(old_whisper, monkeypatch):
    monkeypatch.setattr(fast_listener, "listen", lambda *_a: [_segment((" Quick", 0.0, 0.4))])
    made = _transcribe()
    assert made["engine"] == "faster-whisper" and made["text"] == "Quick"
    assert made["words"][0]["word"] == "Quick" and made["cache_identity"] == {"id": 1}
    assert old_whisper == []


def test_the_slower_way_takes_over(old_whisper, monkeypatch, capsys):
    def broken(*_a):
        raise RuntimeError("no NVIDIA graphics card was found")

    monkeypatch.setattr(fast_listener, "listen", broken)
    made = _transcribe()
    assert made["engine"] == "openai-whisper" and made["model"] == "medium"
    assert made["text"] == "Slowly" and old_whisper == ["medium"]
    assert "no NVIDIA graphics card" in capsys.readouterr().out


def test_asking_for_a_certain_model_still_works(old_whisper, monkeypatch):
    monkeypatch.setenv("SHORTSFACTORY_WHISPER_MODEL", "small")
    monkeypatch.setattr(fast_listener, "listen", lambda *_a: pytest.fail("not asked for"))
    assert _transcribe()["engine"] == "openai-whisper"
