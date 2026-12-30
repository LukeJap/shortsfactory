"""Which finished Recap pieces no longer match what they were made from.

Compares content, never file dates: files are rewritten with the same content
all the time. A piece made before its inputs were recorded is left alone rather
than guessed about.
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any

from .artifacts import RecapArtifactContext
from .expression_tags import tts_text_for_segment
from .loader import RecapInputs
from .voiceover import (
    load_voiceover_content_hashes,
    narration_content_hash,
    wav_path_for_segment,
)


def content_hash(value: Any) -> str:
    text = json.dumps(value, sort_keys=True, ensure_ascii=False, default=str)
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def sequence_inputs_hash(inputs: RecapInputs) -> str:
    return content_hash([inputs.recap_script, inputs.verified_story_map])


def narration_segments(script: dict[str, Any]) -> list[dict[str, Any]]:
    return [
        segment
        for segment in script.get("segments", [])
        if isinstance(segment, dict)
        and segment.get("block_type") != "source_moment"
        and segment.get("presentation_hint") != "visual_only"
    ]


def _read(path: Path) -> dict[str, Any]:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def final_recap_record(
    sequence: dict[str, Any], narration_hashes: dict[str, str], audio_settings: dict[str, float]
) -> dict[str, Any]:
    return {
        "sequence_hash": content_hash(sequence),
        "narration_content_hashes": narration_hashes,
        "recap_audio_settings": audio_settings,
    }


def narration_to_record(
    context: RecapArtifactContext, inputs: RecapInputs, *, voice: str, narration_speed: float
) -> list[dict[str, Any]]:
    """Narrator parts with no recording that matches their words, voice and speed."""

    recorded = load_voiceover_content_hashes(context.voiceover_manifest_path)
    return [
        segment
        for segment in narration_segments(inputs.recap_script)
        if recorded.get(segment["segment_id"])
        != narration_content_hash(tts_text_for_segment(segment), voice, narration_speed)
        or not wav_path_for_segment(segment["segment_id"], context.voiceover_dir).is_file()
    ]


def outdated_recap_steps(
    context: RecapArtifactContext,
    inputs: RecapInputs,
    *,
    voice: str,
    audio_settings: dict[str, float],
) -> list[str]:
    """Plain-language warnings, in the order the steps should be redone."""

    warnings: list[str] = []
    recorded = load_voiceover_content_hashes(context.voiceover_manifest_path)
    if recorded:
        changed = narration_to_record(
            context, inputs, voice=voice, narration_speed=audio_settings["narration_speed"]
        )
        if changed:
            parts = "1 narrator part has" if len(changed) == 1 else f"{len(changed)} narrator parts have"
            warnings.append(f"{parts} changed since the last recording. Build again.")

    sequence = _read(context.recap_sequence_path)
    made_from = sequence.get("inputs_hash")
    if made_from and made_from != sequence_inputs_hash(inputs):
        warnings.append("The script changed since the recap was built. Build again.")

    if context.final_recap_path.is_file():
        record = _read(context.final_recap_metadata_path)
        if record and (
            warnings or record != final_recap_record(sequence, recorded, audio_settings)
        ):
            warnings.append("The finished video is older than your changes. Build again, or export after editing.")
    return warnings
