"""Recap: out-of-date warnings, music in the final video, no frozen window."""
from __future__ import annotations

import copy
import json
import threading

import pytest
from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QApplication, QWidget

import music_overlay
import project_store
from gui_app.helpers import run_with_wait_box
from recap_media.freshness import final_recap_record, outdated_recap_steps, sequence_inputs_hash
from recap_media.voiceover import narration_content_hash
from test_recap_gui_generate_workflow import _context, _inputs

AUDIO = {"playback_speed": 1.5, "narration_speed": 1.0}


@pytest.fixture
def finished(tmp_path):
    """A complete, up-to-date recap on disk."""
    context, inputs = _context(tmp_path), _inputs()
    context.voiceover_dir.mkdir(parents=True)
    manifest = {}
    for segment in inputs.recap_script["segments"]:
        if segment["block_type"] == "narration":
            (context.voiceover_dir / f"{segment['segment_id']}.wav").write_bytes(b"wav")
            manifest[segment["segment_id"]] = {
                "content_hash": narration_content_hash(segment["text"], "tara", 1.0)
            }
    context.voiceover_manifest_path.write_text(json.dumps(manifest), encoding="utf-8")
    sequence = {"segments": [], "inputs_hash": sequence_inputs_hash(inputs)}
    context.recap_sequence_path.write_text(json.dumps(sequence), encoding="utf-8")
    context.final_recap_path.write_bytes(b"video")
    hashes = {key: entry["content_hash"] for key, entry in manifest.items()}
    context.final_recap_metadata_path.write_text(
        json.dumps(final_recap_record(sequence, hashes, AUDIO)), encoding="utf-8"
    )
    return context, inputs


def _steps(finished, voice="tara", audio=AUDIO):
    return outdated_recap_steps(*finished, voice=voice, audio_settings=audio)


def test_a_finished_recap_has_no_warnings(finished):
    assert _steps(finished) == []


def test_rewording_one_block_names_every_step_to_redo(finished):
    context, inputs = finished
    script = copy.deepcopy(inputs.recap_script)
    script["segments"][0]["text"] = "A different line."
    changed = type(inputs)(inputs.episode_identity, inputs.verified_story_map, script)
    warnings = _steps((context, changed))
    assert warnings[0].startswith("1 narrator part has changed")
    assert len(warnings) == 3
    assert all("Build again" in warning for warning in warnings)


def test_a_new_voice_only_dates_the_narration_and_the_video(finished):
    warnings = _steps(finished, voice="leo")
    assert warnings[0].startswith("2 narrator parts have changed")
    assert len(warnings) == 2


def test_playback_speed_only_dates_the_video(finished):
    warnings = _steps(finished, audio={**AUDIO, "playback_speed": 1.25})
    assert len(warnings) == 1 and "finished video is older" in warnings[0]


def test_a_recap_made_before_this_check_is_not_guessed_about(finished):
    context, _inputs_ = finished
    context.final_recap_metadata_path.unlink()
    context.recap_sequence_path.write_text('{"segments": []}', encoding="utf-8")
    assert _steps(finished) == []


def test_recap_pieces_never_stick_to_a_standard_clip():
    project = project_store.empty_project("x.mp4") if hasattr(project_store, "empty_project") else {}
    project_store.store_clip_plan(project, {"edit_id": "a", "clips": [
        {"id": "N_001", "kind": "VOICEOVER"}, {"id": "e", "kind": "EMOJI"}]})
    assert [clip["id"] for clip in project["clips"]["a"]["clips"]] == ["e"]


def test_a_failed_music_mix_keeps_the_finished_video(tmp_path, monkeypatch):
    video, music = tmp_path / "final.mp4", tmp_path / "song.mp3"
    video.write_bytes(b"finished")
    music.write_bytes(b"song")

    def fail(command):
        (tmp_path / "final_music_tmp.mp4").write_bytes(b"half")
        raise RuntimeError("ffmpeg stopped")

    monkeypatch.setattr(music_overlay, "run", fail)
    with pytest.raises(RuntimeError):
        music_overlay.mix_music(video, music, 0.2, [])
    assert video.read_bytes() == b"finished"
    assert not (tmp_path / "final_music_tmp.mp4").exists()


def test_long_work_keeps_the_window_alive_and_reports_back():
    app = QApplication.instance() or QApplication([])
    window = QWidget()
    ticks, heard = [], []
    timer = QTimer()
    timer.timeout.connect(lambda: ticks.append(1))
    timer.start(5)
    worker_thread = []

    def work(say):
        worker_thread.append(threading.current_thread() is threading.main_thread())
        say("halfway")
        threading.Event().wait(0.3)
        return 42

    assert run_with_wait_box(window, "Working", work, heard.append) == 42
    assert worker_thread == [False]
    assert heard == ["halfway"]
    assert len(ticks) > 5

    def broken(_say):
        raise ValueError("no")

    with pytest.raises(ValueError):
        run_with_wait_box(window, "Working", broken)
    app.processEvents()


def test_changing_one_sound_setting_keeps_the_recaps_other_saved_ones(tmp_path):
    from editor_asset_plan import load_editor_asset_plan, save_editor_asset_plan
    from gui_app.mixins.recap import RecapMixin

    context = _context(tmp_path)
    context.editor_asset_plan_path.parent.mkdir(parents=True, exist_ok=True)
    saved = {"playback_speed": 1.25, "narration_speed": 1.0, "narration_pitch_semitones": 1.5,
             "source_pitch_semitones": 1.4, "narration_gain_db": 4.0}
    save_editor_asset_plan(
        {"version": 1, "clips": [], "recap_audio_settings": saved}, context.editor_asset_plan_path
    )

    class Window(RecapMixin):
        # What another recap, or a fresh install, left behind.
        recap_speed, recap_narration_speed, recap_narration_gain_db = 1.5, 1.0, 4.0
        recap_narration_pitch_semitones = recap_source_pitch_semitones = 1.8
        recap_artifact_context = None

    window = Window()
    window.editor_asset_plan = {"version": 1, "clips": []}
    window._bind_recap_context(context)
    window.recap_speed = 1.35
    window._persist_recap_audio_settings()
    kept = load_editor_asset_plan(context.editor_asset_plan_path)["recap_audio_settings"]
    assert kept == {**saved, "playback_speed": 1.35}
