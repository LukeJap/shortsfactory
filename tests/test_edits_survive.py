"""Switching clips, episodes or restarting must never lose an edit."""
from __future__ import annotations

import itertools
import json
from pathlib import Path

import pytest
from PySide6.QtWidgets import QApplication

from editor_asset_plan import (
    clips_of_kind,
    load_editor_asset_plan,
    save_editor_asset_plan,
    upsert_clip,
)
from gui_app.main_window import ShortsFactoryWindow

DURATION_MS = 600_000
_SIZES = itertools.count(100)


def _open(window, path):
    window.load_video(path)
    window.duration_changed(DURATION_MS)


@pytest.fixture
def make_window(monkeypatch):
    app = QApplication.instance() or QApplication([])
    monkeypatch.setattr(ShortsFactoryWindow, "start_transcript_preload", lambda self: None)
    windows = []

    def make():
        window = ShortsFactoryWindow()
        windows.append(window)
        return window

    yield make
    for window in windows:
        window.close()
        window.deleteLater()
    app.processEvents()


@pytest.fixture
def episode(tmp_path):
    path = tmp_path / "episode one.mp4"
    # Projects are keyed by name and size; a new size gives each test its own.
    path.write_bytes(b"x" * next(_SIZES))
    return path


def _add_emoji(window, clip_id, start):
    window.ensure_current_editor_asset_context(clear_on_change=True)
    window.editor_asset_plan = upsert_clip(
        window.editor_asset_plan,
        {"id": clip_id, "kind": "EMOJI", "start": start, "end": start + 1, "active": True,
         "manual_override": True},
    )
    window.save_editor_asset_plan_state()


def _emoji(plan):
    return [clip["id"] for clip in clips_of_kind(plan, "EMOJI", active_only=True)]


def test_editing_a_second_clip_keeps_the_first_clips_edits(make_window, episode):
    window = make_window()
    _open(window, episode)
    window.select_ai_suggestion(1, 10_000, 40_000, 80)
    _add_emoji(window, "first", 12.0)
    window.select_ai_suggestion(2, 100_000, 140_000, 70)
    _add_emoji(window, "second", 105.0)
    assert _emoji(window.editor_asset_plan) == ["second"]

    window.select_ai_suggestion(1, 10_000, 40_000, 80)

    assert _emoji(window.editor_asset_plan) == ["first"]
    # The render reads the working file, so that has to follow too.
    assert _emoji(load_editor_asset_plan()) == ["first"]


def test_everything_comes_back_after_a_restart(make_window, episode):
    window = make_window()
    _open(window, episode)
    window.select_ai_suggestion(1, 10_000, 40_000, 80)
    _add_emoji(window, "first", 12.0)
    window.manual_cut_segments = {(15_000, 16_000)}
    window.save_manual_edit_plan()
    window.caption_position_x, window.caption_position_y = 0.4, 0.7
    window.save_render_settings()
    window.close()

    again = make_window()
    again.reopen_last_session()
    again.duration_changed(DURATION_MS)

    assert again.video_path == episode.resolve()
    assert (again.start_ms, again.end_ms) == (10_000, 40_000)
    assert _emoji(again.editor_asset_plan) == ["first"]
    assert again.manual_cut_segments == {(15_000, 16_000)}
    assert (again.caption_position_x, again.caption_position_y) == (0.4, 0.7)


def test_closing_before_the_video_has_loaded_keeps_the_saved_selection(make_window, episode):
    window = make_window()
    _open(window, episode)
    window.select_ai_suggestion(1, 10_000, 40_000, 80)
    window.close()
    early = make_window()
    early.load_video(episode)
    early.close()

    again = make_window()
    _open(again, episode)
    assert (again.start_ms, again.end_ms) == (10_000, 40_000)


def test_another_episode_does_not_inherit_edits(make_window, episode, tmp_path):
    other = tmp_path / "episode two.mp4"
    other.write_bytes(b"a different video" * 100)
    window = make_window()
    _open(window, episode)
    window.select_ai_suggestion(1, 10_000, 40_000, 80)
    _add_emoji(window, "first", 12.0)
    window.manual_cut_segments = {(15_000, 16_000)}
    window.save_manual_edit_plan()

    _open(window, other)
    assert window.manual_cut_segments == set()
    window.select_ai_suggestion(1, 10_000, 40_000, 80)
    assert window.visible_editor_asset_clips() == []

    _open(window, episode)
    assert _emoji(window.editor_asset_plan) == ["first"]
    assert window.manual_cut_segments == {(15_000, 16_000)}


def test_undo_and_redo_step_through_edits(make_window, episode):
    window = make_window()
    _open(window, episode)
    window.select_ai_suggestion(1, 10_000, 40_000, 80)
    _add_emoji(window, "a", 12.0)
    _add_emoji(window, "b", 14.0)
    window.undo_edit()
    assert _emoji(window.editor_asset_plan) == ["a"]
    assert _emoji(load_editor_asset_plan()) == ["a"]
    window.undo_edit()
    assert _emoji(window.editor_asset_plan) == []
    window.undo_edit()  # nothing left: a no-op
    window.redo_edit()
    window.redo_edit()
    assert sorted(_emoji(window.editor_asset_plan)) == ["a", "b"]


def test_undo_never_crosses_into_another_clip_and_covers_cuts(make_window, episode):
    window = make_window()
    _open(window, episode)
    window.select_ai_suggestion(1, 10_000, 40_000, 80)
    _add_emoji(window, "first", 12.0)
    window.select_ai_suggestion(2, 100_000, 140_000, 70)
    _add_emoji(window, "second", 105.0)
    window.manual_cut_segments = {(110_000, 111_000)}
    window.save_manual_edit_plan()
    window.undo_edit()
    assert window.manual_cut_segments == set()
    assert _emoji(window.editor_asset_plan) == ["second"]
    for _ in range(5):
        window.undo_edit()
    assert "first" not in _emoji(window.editor_asset_plan)
    window.select_ai_suggestion(1, 10_000, 40_000, 80)
    assert _emoji(window.editor_asset_plan) == ["first"]


def test_a_title_is_saved_with_the_clip_on_screen(make_window, episode):
    window = make_window()
    _open(window, episode)
    window.select_ai_suggestion(1, 10_000, 40_000, 80)
    window.persistent_title_input.setText("First title")
    window.select_ai_suggestion(2, 100_000, 140_000, 70)
    window.persistent_title_input.setText("Second title")
    window.select_ai_suggestion(1, 10_000, 40_000, 80)
    assert window.persistent_title_input.text() == "First title"


def test_a_job_that_cannot_start_gives_the_button_back(make_window, episode, monkeypatch):
    from gui_app.mixins import render_pipeline

    window = make_window()
    _open(window, episode)
    window.select_ai_suggestion(1, 10_000, 40_000, 80)
    monkeypatch.setattr(render_pipeline.sys, "executable", str(episode.parent / "missing.exe"))
    window.generate_short()
    QApplication.processEvents()
    assert window.generate_button.isEnabled()
    assert "could not start" in window.render_log.toPlainText()


def test_sound_moves_to_a_new_device_with_the_same_volume(make_window):
    window = make_window()
    window.audio_output.setVolume(0.25)
    old = window.audio_output
    window.recover_audio_output()
    if window.audio_output is old:
        pytest.skip("this machine has no sound output")
    assert window.player.audioOutput() is window.audio_output
    assert window.audio_output.volume() == pytest.approx(0.25)


def test_sound_recovery_gives_up_instead_of_looping(make_window):
    window = make_window()
    window._audio_attempts = 5
    window._last_audio_recovery = __import__("time").monotonic()
    window.audio_device_lost()
    assert not window._audio_recovery_timer.isActive()
    window.audio_devices_changed()  # a real change always gets a fresh try
    assert window._audio_recovery_timer.isActive()


# ------------------------------------------- races and long gestures


def _sfx(clip_id, start, **extra):
    return {"id": clip_id, "kind": "SFX", "start": start, "end": start + 0.5, "duration": 0.5,
            "active": True, "asset_path": "", **extra}


def _add_sfx(window, clip_id, start):
    window.ensure_current_editor_asset_context(clear_on_change=True)
    window.editor_asset_plan = upsert_clip(window.editor_asset_plan, _sfx(clip_id, start))
    window.save_editor_asset_plan_state()


def _sfx_ids(plan):
    return [clip["id"] for clip in clips_of_kind(plan, "SFX", active_only=True)]


def test_one_long_drag_is_one_undo_step(make_window, episode):
    window = make_window()
    _open(window, episode)
    window.select_ai_suggestion(1, 10_000, 40_000, 80)
    _add_sfx(window, "s", 12.0)
    window.timeline.dragging_asset_clip = True
    for step in range(60):
        window.editor_asset_clip_changed("SFX", _sfx("s", 12.0 + step / 10))
    window.timeline.dragging_asset_clip = False
    window.editor_asset_clip_changed("SFX", _sfx("s", 17.9))
    window.undo_edit()
    assert clips_of_kind(window.editor_asset_plan, "SFX")[0]["start"] == 12.0
    # The step before the drag is still there.
    window.undo_edit()
    assert _sfx_ids(window.editor_asset_plan) == []


def test_two_drags_are_two_undo_steps(make_window, episode):
    window = make_window()
    _open(window, episode)
    window.select_ai_suggestion(1, 10_000, 40_000, 80)
    _add_sfx(window, "s", 12.0)
    for first in (20.0, 30.0):
        window.timeline.dragging_asset_clip = True
        for step in range(5):
            window.editor_asset_clip_changed("SFX", _sfx("s", first + step))
        window.timeline.dragging_asset_clip = False
        window.editor_asset_clip_changed("SFX", _sfx("s", first + 4))
    window.undo_edit()
    assert clips_of_kind(window.editor_asset_plan, "SFX")[0]["start"] == 24.0


def test_undo_while_typing_leaves_the_timeline_alone(make_window, episode, monkeypatch):
    window = make_window()
    _open(window, episode)
    window.select_ai_suggestion(1, 10_000, 40_000, 80)
    _add_sfx(window, "s", 12.0)
    monkeypatch.setattr(QApplication, "focusWidget", lambda: window.persistent_title_input)
    window.persistent_title_input.setText("")
    window.persistent_title_input.insert("typed")
    window.undo_edit()
    assert window.persistent_title_input.text() == ""
    assert _sfx_ids(window.editor_asset_plan) == ["s"]


@pytest.mark.parametrize("kind", ["SFX", "EMOJI"])
def test_a_generator_result_goes_to_the_clip_it_was_started_for(
    make_window, episode, tmp_path, monkeypatch, kind
):
    window = make_window()
    _open(window, episode)
    process = window.sfx_process if kind == "SFX" else window.emoji_generate_process
    started = []
    monkeypatch.setattr(process, "start", lambda _exe, args: started.append(args))
    transcript = tmp_path / "words.json"
    transcript.write_text("{}", encoding="utf-8")
    monkeypatch.setattr(window, "editor_asset_generation_transcript_path", lambda: transcript)
    window.select_ai_suggestion(1, 10_000, 40_000, 80)
    (window.generate_sfx if kind == "SFX" else window.generate_emoji)()
    window.select_ai_suggestion(2, 100_000, 140_000, 70)
    _add_sfx(window, "mine", 105.0)

    # The generator finishes, writing to the plan path it was given.
    path = Path(started[0][started[0].index("--editor-plan-path") + 1])
    result = load_editor_asset_plan(path)
    result = upsert_clip(result, {**_sfx("generated", 12.0), "kind": kind})
    save_editor_asset_plan(result, path)
    finished = window.sfx_finished if kind == "SFX" else window.emoji_generate_finished
    finished(0, None)

    assert _sfx_ids(window.editor_asset_plan) == ["mine"]
    assert _emoji(window.editor_asset_plan) == []
    assert _sfx_ids(load_editor_asset_plan()) == ["mine"]
    window.select_ai_suggestion(1, 10_000, 40_000, 80)
    ids = [clip["id"] for clip in clips_of_kind(window.editor_asset_plan, kind, active_only=True)]
    assert ids == ["generated"]


def test_found_clips_go_to_the_episode_that_was_searched(make_window, episode, tmp_path, monkeypatch):
    from gui_app.mixins import ai_clip_hunter

    other = tmp_path / "other.mp4"
    other.write_bytes(b"y" * next(_SIZES))
    window = make_window()
    _open(window, episode)
    monkeypatch.setattr(window.analysis_process, "start", lambda *_args: None)
    window.start_clip_analyzer()
    _open(window, other)
    analysis = {"candidate_clips": [
        {"start_timestamp": "00:01:00", "end_timestamp": "00:01:40", "score": 90, "title": "One"}
    ]}
    (ai_clip_hunter.WORK_DIR / "analysis.json").write_text(
        json.dumps({"analysis": analysis}), encoding="utf-8")
    window.analysis_finished(0, None)
    assert window.ai_candidates == []
    _open(window, episode)
    assert len(window.ai_candidates) == 1


def test_a_reopened_clip_shows_its_own_first_frame(make_window, episode, monkeypatch):
    window = make_window()
    _open(window, episode)
    window.select_ai_suggestion(1, 10_000, 40_000, 80)
    window.close()
    again = make_window()
    again.load_video(episode)
    assert again.preview_prime_position_ms == 0
    again.duration_changed(DURATION_MS)
    assert again.preview_prime_position_ms == 10_000


def test_copy_and_paste_puts_a_new_clip_at_the_playhead(make_window, episode, monkeypatch):
    window = make_window()
    _open(window, episode)
    window.select_ai_suggestion(1, 10_000, 40_000, 80)
    window.paste_clip()  # nothing copied yet: a no-op
    _add_sfx(window, "s", 12.0)
    window.selected_sfx_clip_id = "s"
    window.copy_selected_clip()
    window.selected_sfx_clip_id = None
    monkeypatch.setattr(window, "paste_position_ms", lambda: 20_000)
    window.paste_clip()
    window.paste_clip()
    clips = clips_of_kind(window.editor_asset_plan, "SFX", active_only=True)
    assert len({clip["id"] for clip in clips}) == 3
    assert [(clip["start"], clip["end"]) for clip in clips[1:]] == [(20.0, 20.5)] * 2
    assert window.selected_sfx_clip_id == clips[-1]["id"] or window.selected_sfx_clip_id in {
        clip["id"] for clip in clips[1:]}
    window.undo_edit()
    assert len(_sfx_ids(window.editor_asset_plan)) == 2
    monkeypatch.setattr(window, "paste_position_ms", lambda: 39_900)
    window.paste_clip()
    assert max(c["end"] for c in clips_of_kind(window.editor_asset_plan, "SFX", active_only=True)) == 40.0
    monkeypatch.setattr(window, "paste_position_ms", lambda: 50_000)
    before = len(_sfx_ids(window.editor_asset_plan))
    window.paste_clip()
    assert len(_sfx_ids(window.editor_asset_plan)) == before


def _trim_end(window, *ends):
    """Drag the clip's right edge through these times and let go."""
    timeline = window.timeline
    timeline.dragging_handle = "end"
    for end in ends:
        timeline.selection_end = end
        window.timeline_selection_changed(timeline.selection_start, end)
    timeline.dragging_handle = None
    window.timeline_selection_changed(timeline.selection_start, ends[-1])


def test_a_trim_is_saved_once_and_is_one_undo_step(make_window, episode, monkeypatch):
    window = make_window()
    _open(window, episode)
    window.select_ai_suggestion(1, 10_000, 40_000, 80)
    _add_emoji(window, "a", 12.0)
    saves = []
    save = window.save_editor_asset_plan_state
    monkeypatch.setattr(window, "save_editor_asset_plan_state", lambda: (saves.append(1), save())[-1])
    _trim_end(window, *range(40_500, 50_500, 500))
    assert len(saves) == 1
    assert load_editor_asset_plan()["selection_end"] == 50.0
    assert _emoji(window.editor_asset_plan) == ["a"]

    window.undo_edit()
    assert (window.start_ms, window.end_ms) == (10_000, 40_000)
    assert window.timeline.selection_end == 40_000
    assert _emoji(window.editor_asset_plan) == ["a"]
    assert load_editor_asset_plan()["selection_end"] == 40.0
    window.redo_edit()
    assert window.end_ms == 50_000
    window.undo_edit()
    window.undo_edit()
    assert _emoji(window.editor_asset_plan) == []


def test_a_title_survives_a_trim(make_window, episode):
    window = make_window()
    _open(window, episode)
    window.select_ai_suggestion(1, 10_000, 40_000, 80)
    window.persistent_title_input.setText("Keep me")
    _trim_end(window, 45_000, 50_000)
    _add_emoji(window, "a", 12.0)
    assert window.persistent_title_input.text() == "Keep me"
    assert "Keep me" in json.dumps(window.editor_asset_plan)


def test_undo_on_an_untouched_clip_leaves_the_last_clip_alone(make_window, episode):
    window = make_window()
    _open(window, episode)
    window.select_ai_suggestion(1, 10_000, 40_000, 80)
    _add_emoji(window, "a", 12.0)
    _trim_end(window, 45_000, 50_000)
    window.select_ai_suggestion(2, 100_000, 140_000, 70)
    for _ in range(3):
        window.undo_edit()
    assert (window.start_ms, window.end_ms) == (100_000, 140_000)
    window.select_ai_suggestion(1, 10_000, 50_000, 80)
    assert _emoji(window.editor_asset_plan) == ["a"]


def test_a_trim_before_any_effects_is_undone_and_reopened(make_window, episode):
    window = make_window()
    _open(window, episode)
    window.select_ai_suggestion(1, 10_000, 40_000, 80)
    window.persistent_title_input.setText("Keep me")
    window.manual_cut_segments = {(20_000, 21_000)}
    window.save_manual_edit_plan()
    _trim_end(window, 45_000, 50_000)
    window.undo_edit()
    assert (window.start_ms, window.end_ms) == (10_000, 40_000)
    assert window.manual_cut_segments == {(20_000, 21_000)}
    assert window.persistent_title_input.text() == "Keep me"
    window.redo_edit()
    assert window.end_ms == 50_000
    window.close()

    again = make_window()
    _open(again, episode)
    assert (again.start_ms, again.end_ms) == (10_000, 50_000)
    assert again.manual_cut_segments == {(20_000, 21_000)}
    assert again.persistent_title_input.text() == "Keep me"


def test_a_trim_with_no_edits_at_all_can_be_undone(make_window, episode):
    window = make_window()
    _open(window, episode)
    window.select_ai_suggestion(1, 10_000, 40_000, 80)
    _trim_end(window, 45_000, 50_000)
    window.undo_edit()
    assert (window.start_ms, window.end_ms) == (10_000, 40_000)
