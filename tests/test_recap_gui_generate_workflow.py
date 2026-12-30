"""Regression coverage for the AI Recap Generate Recap controller handoff."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from editor_asset_plan import load_editor_asset_plan, save_editor_asset_plan
import gui_app.mixins.recap as recap_module
from recap_media.artifacts import RecapArtifactContext
from recap_media.loader import RecapInputs
from recap_media.voiceover import SegmentSynthesisResult


class _Button:
    def __init__(self):
        self.enabled = None

    def setEnabled(self, value):
        self.enabled = value


class _RecapWindow(recap_module.RecapMixin):
    def __init__(self, context: RecapArtifactContext, inputs: RecapInputs):
        self.video_path = context.source_video
        self.recap_artifact_context = context
        self.recap_active_inputs = inputs
        self.recap_sequence = {"segments": [{"segment_id": "placeholder"}]}
        self.recap_script_valid = True
        self.recap_voice = "tara"
        self.recap_speed = 1.5
        self.recap_narration_speed = 1.0
        self.generate_recap_sequence_button = _Button()
        self.generate_recap_voiceover_button = _Button()
        self.editor_asset_plan = {"version": 1, "clips": []}
        self.log_lines: list[str] = []
        self.saved_plan = False
        self.timeline_refreshed = False

    def append_recap_log(self, message: str):
        self.log_lines.append(message)

    def ensure_current_editor_asset_context(self, clear_on_change: bool):
        assert clear_on_change is True

    def save_editor_asset_plan_state(self):
        self.saved_plan = True

    def refresh_editor_asset_timeline(self):
        self.timeline_refreshed = True

    def refresh_recap_voiceover_list(self):
        pass


def _context(tmp_path: Path) -> RecapArtifactContext:
    root = tmp_path / "recap_source_bound"
    voiceover_dir = root / "voiceover"
    source = (tmp_path / "episode.mkv").resolve()
    return RecapArtifactContext(
        root=root,
        source_video=source,
        episode_identity_path=root / "episode_identity.json",
        verified_story_map_path=root / "verified_story_map.json",
        recap_script_path=root / "recap_script.json",
        recap_sequence_path=root / "recap_sequence.json",
        voiceover_dir=voiceover_dir,
        voiceover_manifest_path=voiceover_dir / "voiceover_manifest.json",
        pasted_script_path=root / "external_recap_script_paste.json",
    )


def _inputs() -> RecapInputs:
    return RecapInputs(
        episode_identity={"title": "Example Episode"},
        verified_story_map={"beats": []},
        recap_script={
            "schema_version": 2,
            "segments": [
                {
                    "segment_id": "N_001",
                    "block_type": "narration",
                    "text": "The first narrated event.",
                    "beat_ids": ["B001"],
                    "presentation_hint": "narration_over_source",
                },
                {
                    "segment_id": "S_001",
                    "block_type": "source_moment",
                    "text": "",
                    "beat_ids": ["B001"],
                    "presentation_hint": "original_dialogue",
                },
                {
                    "segment_id": "N_002",
                    "block_type": "narration",
                    "text": "The second narrated event.",
                    "beat_ids": ["B002"],
                    "presentation_hint": "narration_over_source",
                },
            ],
        },
    )


def test_generate_recap_continues_from_voiceover_to_final_render():
    calls: list[str] = []

    class _Window:
        def append_recap_log(self, message: str):
            calls.append(message)

        def generate_recap_sequence(self):
            calls.append("sequence")
            return True

        def generate_recap_voiceover(self):
            calls.append("voiceover")
            return True

        def generate_recap_final_render(self):
            calls.append("render")
            return True

    window = _Window()

    assert recap_module.RecapMixin.generate_recap(window) is True
    assert calls == ["Generating recap sequence...", "sequence", "voiceover", "render"]


def test_open_recap_in_editor_loads_the_recap_owned_shared_asset_plan(tmp_path):
    context = _context(tmp_path)
    context.root.mkdir(parents=True)
    context.final_recap_path.write_bytes(b"preview")
    context.editor_base_recap_path.write_bytes(b"caption-free preview")
    context.voiceover_manifest_path.parent.mkdir(parents=True, exist_ok=True)
    context.voiceover_manifest_path.write_text(
        json.dumps(
            {
                "N_001": {"content_hash": "hash-1"},
                "N_002": {"content_hash": "hash-2"},
            }
        ),
        encoding="utf-8",
    )
    context.editor_base_metadata_path.write_text(
        json.dumps(
            {
                "schema_version": recap_module.RECAP_EDITOR_BASE_SCHEMA_VERSION,
                "kind": "ai_recap_clean_editor_base",
                "time_basis": "recap_final_timeline",
                "editable_overlays_baked": False,
                "recap_audio_settings": {
                    "playback_speed": 1.5,
                    "narration_speed": 1.0,
                    "narration_pitch_semitones": 1.8,
                    "source_pitch_semitones": 1.8,
                    "narration_gain_db": 4.0,
                },
                "narration_content_hashes": {"N_001": "hash-1", "N_002": "hash-2"},
            }
        ),
        encoding="utf-8",
    )
    save_editor_asset_plan(
        {
            "version": 1,
            "source_video": str(context.final_recap_path),
            "selection_start": 0.0,
            "selection_end": 6.0,
            "clips": [
                {"id": "sfx", "kind": "SFX", "start": 1.0, "end": 1.2},
                {"id": "emoji", "kind": "EMOJI", "start": 2.0, "end": 3.0},
                {"id": "motion", "kind": "RECAP_MOTION", "start": 3.0, "end": 3.5},
                {"id": "fx", "kind": "RECAP_VISUAL_FX", "start": 4.0, "end": 4.5},
            ],
        },
        context.editor_asset_plan_path,
    )
    window = _RecapWindow(context, _inputs())
    window.recap_sequence = {"total_duration_seconds": 9.0, "segments": [{"segment_id": "N_001"}]}
    opened: list[Path] = []
    window.load_video = lambda path: opened.append(path)

    recap_module.RecapMixin.open_recap_in_editor(window)

    assert opened == [context.editor_base_recap_path]
    assert window.recap_editor_asset_context == (str(context.final_recap_path), 0.0, 6.0)
    assert {clip["kind"] for clip in window.editor_asset_plan["clips"]} == {
        "SFX", "EMOJI", "RECAP_MOTION", "RECAP_VISUAL_FX"
    }


def test_open_recap_in_editor_builds_missing_caption_free_base_before_switching_media(
    monkeypatch,
    tmp_path,
):
    context = _context(tmp_path)
    context.root.mkdir(parents=True)
    context.final_recap_path.write_bytes(b"captioned recap")
    save_editor_asset_plan(
        {
            "version": 1,
            "source_video": str(context.final_recap_path),
            "selection_start": 0.0,
            "selection_end": 6.0,
            "clips": [],
        },
        context.editor_asset_plan_path,
    )
    window = _RecapWindow(context, _inputs())
    window.recap_sequence = {
        "total_duration_seconds": 9.0,
        "segments": [
            {"segment_id": "N_001"},
            {"segment_id": "S_001"},
            {"segment_id": "N_002"},
        ],
    }
    ensured: list[tuple[dict, Path]] = []

    def _ensure(_self, received_context, sequence, *_args):
        ensured.append((sequence, received_context.editor_base_recap_path))
        received_context.editor_base_recap_path.write_bytes(b"caption-free recap")
        return received_context.editor_base_recap_path

    monkeypatch.setattr(recap_module.RecapMixin, "_ensure_recap_editor_base", _ensure)
    opened: list[Path] = []
    window.load_video = lambda path: opened.append(Path(path))

    recap_module.RecapMixin.open_recap_in_editor(window)

    assert ensured == [(window.recap_sequence, context.editor_base_recap_path)]
    assert opened == [context.editor_base_recap_path]
    assert opened[0] != context.source_video
    assert [item["segment_id"] for item in ensured[0][0]["segments"]] == [
        "N_001",
        "S_001",
        "N_002",
    ]


def test_missing_editor_base_render_uses_persisted_assembled_inputs_without_captions(
    monkeypatch,
    tmp_path,
):
    context = _context(tmp_path)
    context.root.mkdir(parents=True)
    inputs = _inputs()
    window = _RecapWindow(context, inputs)
    sequence = {
        "total_duration_seconds": 9.0,
        "segments": [
            {"segment_id": "N_001", "order": 1, "shots": []},
            {"segment_id": "S_001", "order": 2, "shots": []},
            {"segment_id": "N_002", "order": 3, "shots": []},
        ],
    }
    captured: dict[str, object] = {}

    monkeypatch.setattr(recap_module, "load_portrait_framing_plan", lambda _path: {"filter_chain": "portrait"})
    monkeypatch.setattr(recap_module, "load_duck_plan", lambda _path: {"narration_keyframes": []})
    monkeypatch.setattr(recap_module, "validate_recap_media_file", lambda _path: {})
    monkeypatch.setattr(
        window,
        "_editor_base_voiceover_clips",
        lambda *_args: [{"id": "N_001", "kind": "VOICEOVER", "active": True}],
    )

    def _render(identity, received_sequence, clips, portrait, duck, **kwargs):
        captured.update(
            identity=identity,
            sequence=received_sequence,
            clips=clips,
            portrait=portrait,
            duck=duck,
            kwargs=kwargs,
        )
        kwargs["output_path"].write_bytes(b"caption-free recap")
        return kwargs["output_path"]

    monkeypatch.setattr(recap_module, "render_recap", _render)

    result = window._ensure_recap_editor_base(
        context,
        sequence,
        context.effects_plan_path,
        context.editor_asset_plan_path,
    )

    assert result == context.editor_base_recap_path
    assert [item["segment_id"] for item in captured["sequence"]["segments"]] == [
        "N_001",
        "S_001",
        "N_002",
    ]
    assert captured["kwargs"] == {
        "output_path": context.editor_base_recap_path.with_name("final_recap_editor_base.rendering.mp4"),
        "captions_ass_path": None,
        "allow_captionless": True,
        "recap_effects": recap_module._clean_recap_editor_effects(),
        "voiceover_dir": context.voiceover_dir,
        "playback_speed": 1.5,
        "narration_pitch_semitones": 1.8,
        "source_pitch_semitones": 1.8,
    }


def test_empty_editor_base_is_rebuilt_instead_of_being_loaded(monkeypatch, tmp_path):
    context = _context(tmp_path)
    context.root.mkdir(parents=True)
    context.editor_base_recap_path.write_bytes(b"")
    window = _RecapWindow(context, _inputs())
    sequence = {"segments": []}

    monkeypatch.setattr(recap_module, "load_portrait_framing_plan", lambda _path: {"filter_chain": "portrait"})
    monkeypatch.setattr(recap_module, "load_duck_plan", lambda _path: {"narration_keyframes": []})
    monkeypatch.setattr(recap_module, "validate_recap_media_file", lambda _path: {})
    monkeypatch.setattr(window, "_editor_base_voiceover_clips", lambda *_args: [])
    monkeypatch.setattr(recap_module, "load_recap_effects", lambda **_kwargs: {})
    calls: list[Path] = []

    def _render(*_args, **kwargs):
        calls.append(kwargs["output_path"])
        kwargs["output_path"].write_bytes(b"rebuilt recap")
        return kwargs["output_path"]

    monkeypatch.setattr(recap_module, "render_recap", _render)

    assert window._ensure_recap_editor_base(
        context,
        sequence,
        context.effects_plan_path,
        context.editor_asset_plan_path,
    ) == context.editor_base_recap_path
    assert calls == [
        context.editor_base_recap_path.with_name("final_recap_editor_base.rendering.mp4")
    ]


def test_editor_base_rebuilds_when_narration_content_changes_but_audio_settings_do_not(
    monkeypatch, tmp_path
):
    """The rendered editor base has narration baked in, so a script edit +
    narration regen must invalidate it even though recap_audio_settings
    (speed/pitch/gain) never changed."""

    context = _context(tmp_path)
    context.root.mkdir(parents=True)
    inputs = _inputs()
    window = _RecapWindow(context, inputs)
    sequence = {
        "total_duration_seconds": 9.0,
        "segments": [
            {"segment_id": "N_001", "order": 1, "shots": []},
            {"segment_id": "S_001", "order": 2, "shots": []},
            {"segment_id": "N_002", "order": 3, "shots": []},
        ],
    }

    context.editor_base_recap_path.write_bytes(b"old base")
    audio_settings = window._recap_audio_settings()
    context.editor_base_metadata_path.write_text(
        json.dumps(
            {
                "schema_version": recap_module.RECAP_EDITOR_BASE_SCHEMA_VERSION,
                "kind": "ai_recap_clean_editor_base",
                "time_basis": "recap_final_timeline",
                "editable_overlays_baked": False,
                "recap_audio_settings": audio_settings,
                "narration_content_hashes": {"N_001": "hash-old", "N_002": "hash-2"},
            }
        ),
        encoding="utf-8",
    )
    # Narration regenerated for N_001 after a script edit -- the manifest
    # now carries a hash the cached base was never rendered with.
    context.voiceover_manifest_path.parent.mkdir(parents=True, exist_ok=True)
    context.voiceover_manifest_path.write_text(
        json.dumps(
            {
                "N_001": {"content_hash": "hash-new"},
                "N_002": {"content_hash": "hash-2"},
            }
        ),
        encoding="utf-8",
    )

    monkeypatch.setattr(recap_module, "load_portrait_framing_plan", lambda _path: {"filter_chain": "portrait"})
    monkeypatch.setattr(recap_module, "load_duck_plan", lambda _path: {"narration_keyframes": []})
    monkeypatch.setattr(recap_module, "validate_recap_media_file", lambda _path: {})
    monkeypatch.setattr(
        window,
        "_editor_base_voiceover_clips",
        lambda *_args: [{"id": "N_001", "kind": "VOICEOVER", "active": True}],
    )
    rendered: list[Path] = []

    def _render(*_args, **kwargs):
        rendered.append(kwargs["output_path"])
        kwargs["output_path"].write_bytes(b"rebuilt base")
        return kwargs["output_path"]

    monkeypatch.setattr(recap_module, "render_recap", _render)

    result = window._ensure_recap_editor_base(
        context, sequence, context.effects_plan_path, context.editor_asset_plan_path
    )

    assert result == context.editor_base_recap_path
    assert rendered, "stale narration cache was reused instead of rebuilt"
    assert context.editor_base_recap_path.read_bytes() == b"rebuilt base"
    new_metadata = json.loads(context.editor_base_metadata_path.read_text(encoding="utf-8"))
    assert new_metadata["narration_content_hashes"] == {"N_001": "hash-new", "N_002": "hash-2"}


def test_editor_base_reuses_cache_when_narration_content_is_unchanged(monkeypatch, tmp_path):
    context = _context(tmp_path)
    context.root.mkdir(parents=True)
    inputs = _inputs()
    window = _RecapWindow(context, inputs)
    sequence = {"segments": []}

    context.editor_base_recap_path.write_bytes(b"current base")
    audio_settings = window._recap_audio_settings()
    context.editor_base_metadata_path.write_text(
        json.dumps(
            {
                "schema_version": recap_module.RECAP_EDITOR_BASE_SCHEMA_VERSION,
                "kind": "ai_recap_clean_editor_base",
                "time_basis": "recap_final_timeline",
                "editable_overlays_baked": False,
                "recap_audio_settings": audio_settings,
                "narration_content_hashes": {"N_001": "hash-1", "N_002": "hash-2"},
            }
        ),
        encoding="utf-8",
    )
    context.voiceover_manifest_path.parent.mkdir(parents=True, exist_ok=True)
    context.voiceover_manifest_path.write_text(
        json.dumps(
            {
                "N_001": {"content_hash": "hash-1"},
                "N_002": {"content_hash": "hash-2"},
            }
        ),
        encoding="utf-8",
    )

    def _fail_render(*_args, **_kwargs):
        raise AssertionError("render_recap should not run when the base is still current")

    monkeypatch.setattr(recap_module, "render_recap", _fail_render)

    result = window._ensure_recap_editor_base(
        context, sequence, context.effects_plan_path, context.editor_asset_plan_path
    )

    assert result == context.editor_base_recap_path
    assert context.editor_base_recap_path.read_bytes() == b"current base"


def test_editor_base_media_keeps_its_source_bound_recap_context(tmp_path):
    context = _context(tmp_path)
    context.root.mkdir(parents=True)
    context.editor_base_recap_path.write_bytes(b"caption-free recap")
    window = _RecapWindow(context, _inputs())
    window.video_path = context.editor_base_recap_path
    window.recap_editor_mode = True

    assert window._active_recap_artifact_context() is context


def _write_manifest(path: Path, entries: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(entries), encoding="utf-8")


def test_editor_base_voiceover_clips_rebuilds_when_narration_hash_differs(tmp_path):
    context = _context(tmp_path)
    context.root.mkdir(parents=True)
    inputs = _inputs()
    window = _RecapWindow(context, inputs)

    _write_manifest(
        context.voiceover_manifest_path,
        {
            "N_001": {"content_hash": "hash-new"},
            "N_002": {"content_hash": "hash-2"},
        },
    )
    editor_plan_path = context.editor_asset_plan_path
    save_editor_asset_plan(
        {
            "version": 1,
            "clips": [
                {"id": "N_001", "kind": "VOICEOVER", "narration_hash": "hash-old"},
                {"id": "N_002", "kind": "VOICEOVER", "narration_hash": "hash-2"},
            ],
        },
        editor_plan_path,
    )

    clips = window._editor_base_voiceover_clips(inputs, {"segments": []}, editor_plan_path, context)

    assert [clip["id"] for clip in clips] == ["N_001", "N_002"]
    assert any("stale" in line.lower() for line in window.log_lines)


def test_editor_base_voiceover_clips_reuses_plan_when_hashes_match(tmp_path):
    context = _context(tmp_path)
    context.root.mkdir(parents=True)
    inputs = _inputs()
    window = _RecapWindow(context, inputs)

    _write_manifest(
        context.voiceover_manifest_path,
        {
            "N_001": {"content_hash": "hash-1"},
            "N_002": {"content_hash": "hash-2"},
        },
    )
    editor_plan_path = context.editor_asset_plan_path
    save_editor_asset_plan(
        {
            "version": 1,
            "clips": [
                {"id": "N_001", "kind": "VOICEOVER", "narration_hash": "hash-1", "label": "kept"},
                {"id": "N_002", "kind": "VOICEOVER", "narration_hash": "hash-2", "label": "kept"},
            ],
        },
        editor_plan_path,
    )

    clips = window._editor_base_voiceover_clips(inputs, {"segments": []}, editor_plan_path, context)

    assert [clip["label"] for clip in clips] == ["kept", "kept"]
    assert window.log_lines == []


def test_editor_base_voiceover_clips_rebuilds_when_narration_hash_field_missing(tmp_path):
    """A plan persisted before this change has no narration_hash at all."""

    context = _context(tmp_path)
    context.root.mkdir(parents=True)
    inputs = _inputs()
    window = _RecapWindow(context, inputs)

    _write_manifest(
        context.voiceover_manifest_path,
        {
            "N_001": {"content_hash": "hash-1"},
            "N_002": {"content_hash": "hash-2"},
        },
    )
    editor_plan_path = context.editor_asset_plan_path
    save_editor_asset_plan(
        {
            "version": 1,
            "clips": [
                {"id": "N_001", "kind": "VOICEOVER"},
                {"id": "N_002", "kind": "VOICEOVER"},
            ],
        },
        editor_plan_path,
    )

    clips = window._editor_base_voiceover_clips(inputs, {"segments": []}, editor_plan_path, context)

    assert [clip["id"] for clip in clips] == ["N_001", "N_002"]
    assert any("stale" in line.lower() for line in window.log_lines)


def test_editor_base_voiceover_clips_rebuilds_when_segment_added(tmp_path):
    context = _context(tmp_path)
    context.root.mkdir(parents=True)
    inputs = _inputs()
    window = _RecapWindow(context, inputs)

    _write_manifest(context.voiceover_manifest_path, {"N_001": {"content_hash": "hash-1"}})
    editor_plan_path = context.editor_asset_plan_path
    save_editor_asset_plan(
        {
            "version": 1,
            "clips": [{"id": "N_001", "kind": "VOICEOVER", "narration_hash": "hash-1"}],
        },
        editor_plan_path,
    )

    clips = window._editor_base_voiceover_clips(inputs, {"segments": []}, editor_plan_path, context)

    assert [clip["id"] for clip in clips] == ["N_001", "N_002"]


def test_rebuild_voiceover_clips_writes_narration_hash(tmp_path):
    window = _RecapWindow(_context(tmp_path), _inputs())

    clips = window._rebuild_voiceover_clips(
        window.recap_active_inputs,
        {"N_001": 1.0, "N_002": 1.0},
        None,
        {"N_001": "hash-1", "N_002": "hash-2"},
    )

    assert {clip["id"]: clip["narration_hash"] for clip in clips} == {
        "N_001": "hash-1",
        "N_002": "hash-2",
    }


def test_recap_audio_controls_are_persisted_with_the_active_editor_plan(tmp_path):
    window = _RecapWindow(_context(tmp_path), _inputs())
    window.recap_speed = 1.25
    window.recap_narration_speed = 0.9
    window.recap_narration_pitch_semitones = 3.0
    window.recap_source_pitch_semitones = 0.0
    window.recap_narration_gain_db = 4.0

    settings = window._persist_recap_audio_settings()

    assert window.saved_plan is True
    assert settings == window.editor_asset_plan["recap_audio_settings"]
    assert settings == {
        "playback_speed": 1.25,
        "narration_speed": 0.9,
        "narration_pitch_semitones": 3.0,
        "source_pitch_semitones": 0.0,
        "narration_gain_db": 4.0,
    }


def test_recap_audio_updates_merge_and_round_trip_persistent_title_state(tmp_path):
    context = _context(tmp_path)
    window = _RecapWindow(context, _inputs())
    window.editor_asset_plan["persistent_title"] = {
        "text": "SPONGEBOB'S UNDERWEAR DISASTER",
        "x": 0.42,
        "y": 0.16,
        "scale": 1.35,
        "width": 0.72,
        "active": True,
    }
    window.recap_speed = 1.5
    window.recap_narration_speed = 0.9
    window.recap_narration_pitch_semitones = 3.0
    window.recap_source_pitch_semitones = 3.0
    window.recap_narration_gain_db = 4.0

    window._persist_recap_audio_settings()
    persisted = load_editor_asset_plan(context.editor_asset_plan_path)

    assert persisted["persistent_title"] == window.editor_asset_plan["persistent_title"]
    assert persisted["recap_audio_settings"] == {
        "playback_speed": 1.5,
        "narration_speed": 0.9,
        "narration_pitch_semitones": 3.0,
        "source_pitch_semitones": 3.0,
        "narration_gain_db": 4.0,
    }

    window.recap_speed = 1.0
    window.recap_narration_pitch_semitones = 0.0
    window.recap_source_pitch_semitones = 0.0
    window._persist_recap_audio_settings()

    reloaded = load_editor_asset_plan(context.editor_asset_plan_path)
    assert reloaded["persistent_title"] == persisted["persistent_title"]
    assert reloaded["recap_audio_settings"]["playback_speed"] == 1.0


def test_recap_narration_speed_restores_from_the_active_editor_plan(tmp_path):
    window = _RecapWindow(_context(tmp_path), _inputs())

    settings = window._restore_recap_audio_settings(
        {"recap_audio_settings": {"narration_speed": 0.9}}
    )

    assert window.recap_narration_speed == 0.9
    assert settings["narration_speed"] == 0.9


def test_editor_base_keeps_canonical_preview_when_staged_media_validation_fails(
    monkeypatch,
    tmp_path,
):
    context = _context(tmp_path)
    context.root.mkdir(parents=True)
    context.editor_base_recap_path.write_bytes(b"old playable editor base")
    window = _RecapWindow(context, _inputs())
    sequence = {"segments": []}

    monkeypatch.setattr(recap_module, "load_portrait_framing_plan", lambda _path: {})
    monkeypatch.setattr(recap_module, "load_duck_plan", lambda _path: {"narration_keyframes": []})
    monkeypatch.setattr(window, "_editor_base_voiceover_clips", lambda *_args: [])
    monkeypatch.setattr(
        recap_module,
        "render_recap",
        lambda *_args, **kwargs: kwargs["output_path"].write_bytes(b"partial render"),
    )
    monkeypatch.setattr(
        recap_module,
        "validate_recap_media_file",
        lambda _path: (_ for _ in ()).throw(recap_module.RecapRenderError("invalid staged media")),
    )

    with pytest.raises(recap_module.RecapRenderError, match="invalid staged media"):
        window._ensure_recap_editor_base(
            context,
            sequence,
            context.effects_plan_path,
            context.editor_asset_plan_path,
        )

    assert context.editor_base_recap_path.read_bytes() == b"old playable editor base"
    assert context.editor_base_recap_path.with_name(
        "final_recap_editor_base.rendering.mp4"
    ).read_bytes() == b"partial render"


def test_final_render_uses_the_active_root_and_only_narration_wavs(monkeypatch, tmp_path):
    context = _context(tmp_path)
    inputs = _inputs()
    window = _RecapWindow(context, inputs)
    window.recap_sequence = {
        "segments": [
            {"segment_id": "N_001", "order": 1, "shots": []},
            {"segment_id": "S_001", "order": 2, "shots": []},
            {"segment_id": "N_002", "order": 3, "shots": []},
        ]
    }
    window.recap_speed = 1.25
    window.recap_narration_pitch_semitones = 3.0
    window.recap_source_pitch_semitones = 0.0
    window.recap_narration_gain_db = 4.0
    window.editor_asset_plan = {
        "version": 1,
        "clips": [
            {"id": "N_001", "kind": "VOICEOVER", "active": True},
            {"id": "N_002", "kind": "VOICEOVER", "active": True},
        ],
    }
    captured: dict[str, object] = {}

    monkeypatch.setattr(recap_module, "resolve_recap_source_video", lambda identity: context.source_video)
    monkeypatch.setattr(
        recap_module, "build_portrait_framing_plan_for_video", lambda path, **_kwargs: {"source": path}
    )
    monkeypatch.setattr(recap_module, "write_portrait_framing_plan", lambda plan, path: captured.setdefault("portrait_path", path))

    def _captions(segments, **kwargs):
        captured["caption_wavs"] = kwargs["wav_paths_by_segment"]
        return {"segments": []}

    monkeypatch.setattr(recap_module, "build_narration_captions", _captions)
    monkeypatch.setattr(recap_module, "write_narration_captions", lambda captions, path: captured.setdefault("captions_path", path))
    monkeypatch.setattr(recap_module, "write_combined_recap_caption_plan", lambda plan, path: captured.setdefault("combined_path", path))
    monkeypatch.setattr(recap_module, "write_combined_recap_caption_ass", lambda plan, path: captured.setdefault("ass_path", path))
    monkeypatch.setattr(recap_module, "build_duck_plan", lambda sequence, **_kwargs: {"narration_keyframes": []})
    monkeypatch.setattr(recap_module, "write_duck_plan", lambda plan, path: captured.setdefault("duck_path", path))

    def _render(identity, sequence, clips, portrait, duck, **kwargs):
        captured["render_identity"] = identity
        captured["render_sequence"] = sequence
        captured["render_clips"] = clips
        captured["render_kwargs"] = kwargs
        return kwargs["output_path"]

    monkeypatch.setattr(recap_module, "render_recap", _render)

    assert window.generate_recap_final_render() is True
    assert set(captured["caption_wavs"]) == {"N_001", "N_002"}
    assert captured["portrait_path"] == context.portrait_framing_plan_path
    assert captured["captions_path"] == context.narration_captions_path
    assert captured["ass_path"] == context.narration_captions_ass_path
    assert captured["duck_path"] == context.audio_duck_plan_path
    assert captured["render_kwargs"] == {
        "captions_ass_path": context.narration_captions_ass_path,
        "output_path": context.final_recap_path,
        "recap_effects": {
            "visual_fx_events": [],
            "motion_events": [],
            "sfx_events": [],
            "emoji_events": [],
            "time_basis": "recap_final_timeline",
        },
        "voiceover_dir": context.voiceover_dir,
        "playback_speed": 1.25,
        "narration_pitch_semitones": 3.0,
        "source_pitch_semitones": 0.0,
    }
    assert [segment["segment_id"] for segment in captured["render_sequence"]["segments"]] == [
        "N_001",
        "S_001",
        "N_002",
    ]


def test_final_render_failure_is_logged_without_touching_cached_voiceover(monkeypatch, tmp_path):
    context = _context(tmp_path)
    context.voiceover_dir.mkdir(parents=True)
    cached_wav = context.voiceover_dir / "N_001.wav"
    cached_wav.write_bytes(b"cached voiceover")
    window = _RecapWindow(context, _inputs())
    window.recap_sequence = {"segments": [{"segment_id": "N_001", "order": 1, "shots": []}]}
    window.editor_asset_plan = {
        "version": 1,
        "clips": [{"id": "N_001", "kind": "VOICEOVER", "active": True}],
    }

    monkeypatch.setattr(recap_module, "resolve_recap_source_video", lambda identity: context.source_video)
    monkeypatch.setattr(
        recap_module, "build_portrait_framing_plan_for_video", lambda path, **_kwargs: {}
    )
    monkeypatch.setattr(recap_module, "write_portrait_framing_plan", lambda *args: None)
    monkeypatch.setattr(recap_module, "build_narration_captions", lambda *args, **kwargs: {"segments": []})
    monkeypatch.setattr(recap_module, "write_narration_captions", lambda *args: None)
    monkeypatch.setattr(recap_module, "build_duck_plan", lambda sequence, **_kwargs: {"narration_keyframes": []})
    monkeypatch.setattr(recap_module, "write_duck_plan", lambda *args: None)
    monkeypatch.setattr(
        recap_module,
        "render_recap",
        lambda *args, **kwargs: (_ for _ in ()).throw(recap_module.RecapRenderError("ffmpeg failed")),
    )

    assert window.generate_recap_final_render() is False
    assert cached_wav.read_bytes() == b"cached voiceover"
    assert any("ERROR: Recap render failed: ffmpeg failed" in line for line in window.log_lines)


def test_generate_recap_mixes_in_the_chosen_music(monkeypatch, tmp_path):
    context = _context(tmp_path)
    context.voiceover_dir.mkdir(parents=True)
    window = _RecapWindow(context, _inputs())
    window.recap_sequence = {"segments": [{"segment_id": "N_001", "order": 1, "shots": []}]}
    window.editor_asset_plan = {
        "version": 1,
        "clips": [{"id": "N_001", "kind": "VOICEOVER", "active": True}],
    }
    window.music_path = tmp_path / "song.mp3"
    window.music_volume = 25
    window.open_final_video = lambda path: None

    def render(*args, output_path, **kwargs):
        output_path.write_bytes(b"video")
        return output_path

    mixed = []
    monkeypatch.setattr(recap_module, "resolve_recap_source_video", lambda identity: context.source_video)
    monkeypatch.setattr(
        recap_module, "build_portrait_framing_plan_for_video", lambda path, **_kwargs: {}
    )
    monkeypatch.setattr(recap_module, "write_portrait_framing_plan", lambda *args: None)
    monkeypatch.setattr(recap_module, "build_narration_captions", lambda *args, **kwargs: {"segments": []})
    monkeypatch.setattr(recap_module, "write_narration_captions", lambda *args: None)
    monkeypatch.setattr(recap_module, "build_duck_plan", lambda sequence, **_kwargs: {"narration_keyframes": []})
    monkeypatch.setattr(recap_module, "write_duck_plan", lambda *args: None)
    monkeypatch.setattr(recap_module, "create_recap_effects_plan", lambda *args, **kwargs: None)
    monkeypatch.setattr(
        recap_module, "load_recap_effects", lambda **_kwargs: {"sfx_events": [{"start": 1, "end": 2}]}
    )
    monkeypatch.setattr(recap_module, "render_recap", render)
    monkeypatch.setattr(recap_module, "mix_music", lambda *args: mixed.append(args))

    assert window.generate_recap_final_render() is True, window.log_lines
    assert mixed == [
        (context.final_recap_path, window.music_path, 0.25, [{"start": 1, "end": 2}])
    ]


def test_v2_generate_voiceover_uses_active_root_and_only_narration(monkeypatch, tmp_path):
    context = _context(tmp_path)
    inputs = _inputs()
    window = _RecapWindow(context, inputs)
    window.recap_narration_speed = 0.9
    captured: dict[str, object] = {}

    class _Provider:
        def readiness(self):
            return {"state": "online"}

    def _synthesize(provider, segments, **kwargs):
        assert isinstance(provider, _Provider)
        captured["output_dir"] = kwargs["output_dir"]
        captured["manifest_path"] = kwargs["manifest_path"]
        captured["speed"] = kwargs["speed"]
        callback = kwargs["on_segment_start"]
        narration = [
            segment
            for segment in segments
            if segment.get("block_type") != "source_moment"
        ]
        captured["narration_ids"] = [segment["segment_id"] for segment in narration]
        for index, segment in enumerate(narration, start=1):
            callback(segment["segment_id"], index, len(narration))
        results = [
            SegmentSynthesisResult(
                segment_id=segment["segment_id"],
                wav_path=None,
                duration_seconds=float(index + 1),
                cache_hit=False,
            )
            for index, segment in enumerate(narration)
        ]
        completion = kwargs["on_segment_complete"]
        for index, result in enumerate(results, start=1):
            completion(result, index, len(results))
        return results

    sequence_paths: list[Path] = []
    monkeypatch.setattr(recap_module, "OrpheusProvider", _Provider)
    monkeypatch.setattr(recap_module, "synthesize_segments", _synthesize)
    monkeypatch.setattr(
        recap_module,
        "assemble_sequence",
        lambda *args, **kwargs: {"segments": [], "total_duration_seconds": 3.0},
    )
    monkeypatch.setattr(recap_module, "interweave_original_dialogue", lambda sequence, *args, **kwargs: sequence)
    monkeypatch.setattr(
        recap_module,
        "write_recap_sequence",
        lambda sequence, path: sequence_paths.append(path),
    )

    assert window.generate_recap_voiceover() is True
    assert captured["narration_ids"] == ["N_001", "N_002"]
    assert captured["output_dir"] == context.voiceover_dir
    assert captured["manifest_path"] == context.voiceover_manifest_path
    assert captured["speed"] == 0.9
    assert sequence_paths == [context.recap_sequence_path]
    assert any("Narration 1/2: N_001 processing" in line for line in window.log_lines)
    assert any("Narration 2/2: N_002 processing" in line for line in window.log_lines)
    assert any("Narration 1/2: N_001 complete" in line for line in window.log_lines)
    assert any("Narration 2/2: N_002 complete" in line for line in window.log_lines)
    assert any("Voiceover complete: 2/2 narration block(s)." in line for line in window.log_lines)


def test_voiceover_exception_is_logged_and_returned_to_the_controller(monkeypatch, tmp_path):
    context = _context(tmp_path)
    window = _RecapWindow(context, _inputs())

    class _Provider:
        def readiness(self):
            return {"state": "online"}

    monkeypatch.setattr(recap_module, "OrpheusProvider", _Provider)
    monkeypatch.setattr(
        recap_module,
        "synthesize_segments",
        lambda *args, **kwargs: (_ for _ in ()).throw(RuntimeError("server disconnected")),
    )

    assert window.generate_recap_voiceover() is False
    assert any("ERROR: Voiceover synthesis failed: server disconnected" in line for line in window.log_lines)
    assert window.generate_recap_voiceover_button.enabled is True
    assert window.generate_recap_sequence_button.enabled is True


def test_fatal_tts_timeout_is_visible_without_claiming_orpheus_is_offline(monkeypatch, tmp_path):
    context = _context(tmp_path)
    window = _RecapWindow(context, _inputs())

    class _Provider:
        def readiness(self):
            return {"state": "online"}

    def _timed_out(*args, **kwargs):
        result = SegmentSynthesisResult(
            segment_id="N_001",
            wav_path=None,
            duration_seconds=0.0,
            cache_hit=False,
            error="Orpheus-FastAPI timed out after 600s of active synthesis.",
            fatal=True,
        )
        kwargs["on_segment_start"]("N_001", 1, 2)
        kwargs["on_segment_complete"](result, 1, 2)
        return [result]

    monkeypatch.setattr(recap_module, "OrpheusProvider", _Provider)
    monkeypatch.setattr(recap_module, "synthesize_segments", _timed_out)
    monkeypatch.setattr(
        recap_module,
        "assemble_sequence",
        lambda *args, **kwargs: {"segments": [], "total_duration_seconds": 0.0},
    )
    monkeypatch.setattr(recap_module, "interweave_original_dialogue", lambda sequence, *args, **kwargs: sequence)
    monkeypatch.setattr(recap_module, "write_recap_sequence", lambda *args, **kwargs: None)

    assert window.generate_recap_voiceover() is False
    assert any("N_001: Orpheus-FastAPI timed out after 600s" in line for line in window.log_lines)
    assert any("Stopped after a fatal Orpheus failure" in line for line in window.log_lines)
    assert not any("isn't reachable" in line for line in window.log_lines)
