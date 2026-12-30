"""Switching clips, episodes or restarting must never lose an edit."""
from __future__ import annotations

import itertools

import pytest
from PySide6.QtWidgets import QApplication

from editor_asset_plan import clips_of_kind, load_editor_asset_plan, upsert_clip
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
