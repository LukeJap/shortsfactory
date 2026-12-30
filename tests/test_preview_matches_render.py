"""The program monitor shows the words, sizes and places the final video uses."""
from __future__ import annotations

import pytest

from caption_groups import caption_groups
from gui_app.mixins.caption_preview import (
    DEFAULT_CAPTION_POSITION_X,
    DEFAULT_CAPTION_POSITION_Y,
    CaptionPreviewMixin,
)
from gui_app.outlined_text import wrap_balanced
from make_captions import FONT_SIZE, build_caption


def _words(text, step=0.5, start=0.0):
    return [{"word": word, "start": start + i * step, "end": start + (i + 1) * step}
            for i, word in enumerate(text.split())]


class _Monitor(CaptionPreviewMixin):
    start_ms, end_ms = 0, 10_000
    caption_position_x = caption_position_y = caption_scale = None

    def __init__(self, *lines):
        self.transcript_corrections = {}
        self.source_transcript_segments = [
            {"start_ms": round(line[0]["start"] * 1000), "end_ms": round(line[-1]["end"] * 1000),
             "text": " ".join(word["word"] for word in line), "words": line}
            for line in lines
        ]

    def current_edit_energy(self):
        return "PUNCHY"

    def shown(self, ms):
        return [run.text for run in self.caption_preview_runs(ms)]


def test_words_are_grouped_two_two_three_like_the_render_always_did():
    sizes = [len(group) for group in caption_groups(_words("a b c d e f g h i j k"))]
    # Rule kept from the render: three words whenever the count so far lands on 2 mod 3.
    shown, expected = 0, []
    while shown < 11:
        size = min(2 if shown % 3 != 2 else 3, 11 - shown)
        expected.append(size)
        shown += size
    assert sizes == expected


def _spoken(*timed):
    return [{"word": word, "start": start, "end": end} for word, start, end in timed]


def _texts(groups):
    return [" ".join(word["word"] for word in group) for group in groups]


def test_a_caption_ends_at_a_long_pause_instead_of_giving_away_the_next_word():
    words = _spoken(("Oh,", 1.0, 1.2), ("right.", 1.2, 1.5), ("Free", 1.6, 1.8), ("Hot", 9.1, 9.4), ("sauce?", 9.4, 9.9))
    assert _texts(caption_groups(words)) == ["Oh, right.", "Free", "Hot sauce?"]


def test_a_pause_that_is_cut_out_does_not_split_the_preview_caption():
    # The export closes the gap, so both must show these two words together.
    words = _spoken(("hot", 1.0, 1.4), ("sauce", 8.4, 8.8))
    assert _texts(caption_groups(words, [(1.5, 8.3)])) == ["hot sauce"]
    assert _texts(caption_groups(words)) == ["hot", "sauce"]


def test_the_monitor_shows_the_current_words_not_the_whole_sentence():
    monitor = _Monitor(_words("they give away free samples of cake"))
    assert monitor.shown(100) == ["they", "give"]
    assert monitor.shown(1100) == ["away", "free", "samples"]


def test_highlight_size_and_color_match_the_rendered_caption():
    words = _words("free samples!")
    monitor = _Monitor(words)
    for ms, spoken in ((100, 0), (700, 1)):
        rendered = build_caption(words, spoken, "PUNCHY")
        for run, piece in zip(monitor.caption_preview_runs(ms), rendered.split(r"{\rShorts}")):
            red, green, blue = run.color[1:3], run.color[3:5], run.color[5:7]
            assert rf"\fs{run.size}" in piece
            assert rf"\c&H{blue}{green}{red}&".upper() in piece.upper()
            assert rf"\bord{run.outline}\shad{run.shadow}" in piece
            assert piece.endswith(run.text)


def test_a_corrected_line_shows_the_corrected_words():
    monitor = _Monitor(_words("they gave away"))
    monitor.transcript_corrections = {(0, 1500): "she gives"}
    assert monitor.shown(100) == ["she", "gives"]


def test_silence_shows_no_caption():
    monitor = _Monitor(_words("hello there"), _words("later on", start=5.0))
    assert monitor.shown(3000) == []


def test_recap_captions_are_plain_single_cues_at_the_recap_position():
    monitor = _Monitor(_words("Krusty"))
    assert monitor.current_caption_position() == (
        DEFAULT_CAPTION_POSITION_X, DEFAULT_CAPTION_POSITION_Y)
    monitor.recap_editor_asset_plan_path = "plan.json"
    assert monitor.current_caption_position() == (0.5, pytest.approx(1670 / 1920))
    (run,) = monitor.caption_preview_runs(100)
    assert (run.text, run.size, run.color) == ("Krusty", FONT_SIZE, "#FFFFFF")


def test_lines_are_balanced_instead_of_filled():
    # Filled greedily this is three words then one; the final video evens it out.
    assert wrap_balanced([30, 30, 30, 30], 5, 100) == [[0, 1], [2, 3]]
    assert wrap_balanced([30, 30], 5, 100) == [[0, 1]]
    assert wrap_balanced([200], 5, 100) == [[0]]


def test_a_line_marked_cut_is_left_out_and_the_words_after_it_regroup():
    monitor = _Monitor(_words("so um"), _words("they give away", start=2.0))
    monitor.manual_cut_segments = {(0, 1000)}
    assert monitor.shown(100) == []
    assert monitor.shown(2100) == ["they", "give"]
