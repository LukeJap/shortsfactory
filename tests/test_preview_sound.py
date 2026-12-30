"""Sound effects and scrubbing in the editor preview."""
from __future__ import annotations

import subprocess

import numpy as np
import pytest
from PySide6.QtCore import QEventLoop, QTimer
from PySide6.QtWidgets import QApplication, QWidget

from gui_app.mixins.editor_assets import EditorAssetsMixin
from gui_app.scrub_audio import BURST_MS, BYTES_PER_MS, ScrubAudio
from gui_app.sfx_preview import RATE, SfxPreview


@pytest.fixture(scope="module")
def app():
    return QApplication.instance() or QApplication([])


def _wait(ms):
    loop = QEventLoop()
    QTimer.singleShot(ms, loop.quit)
    loop.exec()


@pytest.fixture(scope="module")
def tone(tmp_path_factory):
    path = tmp_path_factory.mktemp("sound") / "tone.wav"
    subprocess.run(
        ["ffmpeg", "-loglevel", "error", "-f", "lavfi", "-i", "sine=frequency=440:duration=3",
         str(path)], check=True)
    return path


class _Player:
    def __init__(self, rate=1.0):
        self.rate = rate

    def isPlaying(self):
        return True

    def playbackRate(self):
        return self.rate

    def playbackState(self):
        from PySide6.QtMultimedia import QMediaPlayer

        return QMediaPlayer.PlaybackState.PlayingState


class _Editor(EditorAssetsMixin):
    def __init__(self, clips):
        self.editor_asset_plan = {"clips": clips}
        self.player = _Player(1.65)
        self.sfx_preview_triggered = set()
        self.sfx_preview_last_position = -1
        self.played = []

    def editor_asset_context_matches_current_selection(self):
        return True

    def play_sfx_preview_clip(self, clip, late_ms=0):
        self.played.append((clip["id"], late_ms))


def _clip(clip_id, start, length):
    return {"id": clip_id, "kind": "SFX", "active": True, "start": start, "end": start + length,
            "duration": length}


def test_a_short_effect_between_two_position_reports_is_still_heard():
    editor = _Editor([_clip("tick", 1.02, 0.05)])
    for position in (900, 1000, 1165, 1330):
        editor.trigger_sfx_previews(position)
    assert editor.played == [("tick", 0)]


def test_each_effect_plays_once_per_pass_and_again_after_looping():
    editor = _Editor([_clip("a", 1.0, 0.5), _clip("b", 1.2, 0.5)])
    for position in (900, 1050, 1150, 1250, 1600, 1900, 900, 1050):
        editor.trigger_sfx_previews(position)
    assert [name for name, _late in editor.played] == ["a", "b", "a"]


def test_starting_in_the_middle_of_an_effect_starts_it_in_the_middle():
    editor = _Editor([_clip("long", 1.0, 2.0)])
    editor.trigger_sfx_previews(1800)
    assert editor.played == [("long", 800)]


def test_a_jump_forward_does_not_play_everything_it_skipped():
    editor = _Editor([_clip("a", 1.0, 0.2), _clip("b", 5.0, 0.2)])
    editor.trigger_sfx_previews(900)
    editor.trigger_sfx_previews(9000)
    assert editor.played == []


def _loaded(sounds, *paths, rate=1.0):
    for path in paths:
        sound = sounds.prepare(path, rate)
        for _ in range(100):
            if sound.samples is not None:
                break
            _wait(20)
        assert sound.samples is not None


@pytest.fixture
def sounds(app):
    parent = QWidget()
    preview = SfxPreview(parent)
    yield preview
    preview.shutdown()


def test_overlapping_effects_are_added_together(sounds, tone, monkeypatch):
    _loaded(sounds, tone)
    monkeypatch.setattr(sounds, "_pump", lambda: None)
    sounds.play(tone, duration_ms=200)
    alone = np.abs(sounds.mix(RATE // 100)).max()
    sounds.stop()
    sounds.play(tone, duration_ms=200)
    sounds.play(tone, duration_ms=2000)
    assert np.abs(sounds.mix(RATE // 100)).max() == pytest.approx(alone * 2, rel=0.01)
    sounds.mix(RATE // 4)
    # The short one is over; the long one keeps going.
    assert sounds.active_count() == 1


def test_effect_volume_and_preview_volume_both_apply(sounds, tone, monkeypatch):
    _loaded(sounds, tone)
    monkeypatch.setattr(sounds, "_pump", lambda: None)
    sounds.play(tone, gain=1.0)
    full = np.abs(sounds.mix(RATE // 100)).max()
    sounds.stop()
    sounds.set_master_volume(0.5)
    sounds.play(tone, gain=0.5)
    assert np.abs(sounds.mix(RATE // 100)).max() == pytest.approx(full / 4, rel=0.01)


def test_effects_speed_up_with_the_video(sounds, tone):
    _loaded(sounds, tone, rate=1.5)
    assert len(sounds.prepare(tone, 1.5).samples) / RATE == pytest.approx(2.0, abs=0.05)


def test_replaying_an_effect_quickly_never_locks_up(sounds, tone):
    # With QMediaPlayer this froze the window on the second or third replay.
    sounds.set_master_volume(0)
    sounds.play(tone, duration_ms=2000)
    _wait(300)
    for _ in range(40):
        sounds.play(tone, duration_ms=2000)
    _wait(50)
    sounds.stop()
    assert sounds.active_count() == 0


def test_scrubbing_slices_the_sound_under_the_playhead(app, tone):
    parent = QWidget()
    scrub = ScrubAudio(parent)
    scrub.play_at(tone, 1000, 0.0)
    for _ in range(60):
        if scrub.burst(1000):
            break
        _wait(50)
    data = scrub.burst(1000)
    assert len(data) == BURST_MS * BYTES_PER_MS
    samples = np.frombuffer(data, dtype="<i2")
    assert samples[0] == 0 and samples[-1] == 0  # faded, so no click
    assert np.abs(samples).max() > 1000
    decoded = scrub._process.processId(), len(scrub._samples)
    scrub.play_at(tone, 1500, 0.0)
    assert (scrub._process.processId(), len(scrub._samples)) == decoded  # not decoded again
    scrub.shutdown()
    assert scrub._sink is None and not scrub._samples


def test_a_sound_that_loads_late_joins_where_it_would_be_by_now(sounds, tone, monkeypatch):
    monkeypatch.setattr(sounds, "_pump", lambda: None)
    sounds.play(tone, trim_in_ms=100)
    sound = sounds.prepare(tone)
    (_sound, asked, voice), = sounds._waiting
    sounds._waiting = [(sound, asked - 0.3, voice)]
    for _ in range(100):
        if sound.samples is not None:
            break
        _wait(10)
    assert sounds._voices[0]["at"] >= round(0.4 * RATE)


def test_an_effect_just_after_pressing_play_is_not_skipped():
    editor = _Editor([_clip("pop", 1.03, 0.08)])
    playing = editor.player.playbackState
    editor.player.playbackState = lambda: None
    editor.trigger_sfx_previews(1000)
    editor.player.playbackState = playing
    editor.trigger_sfx_previews(1300)
    assert editor.played == [("pop", 0)]


def test_a_fast_drag_does_not_restart_decoding(app, tone):
    parent = QWidget()
    scrub = ScrubAudio(parent)
    scrub.prepare(tone)
    first = scrub._process.processId()
    for position in range(0, 40 * 60_000, 60_000):
        scrub.play_at(tone, position, 0.0)
    assert scrub._window_start_ms == 0
    assert scrub._process.processId() in (first, 0)
    scrub.shutdown()
