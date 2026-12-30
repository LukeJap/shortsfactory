"""Per-episode storage and render-time selection of transcript corrections.

Round 7, item 4. A transcript correction is keyed by absolute source time
(``start``/``end`` of a source-transcript segment), so it belongs to one episode
-- but it used to live in a single global ``output/transcript_corrections.json``
that was blanked on every source load. Correcting a line, opening another
episode and coming back lost the correction, and ``apply_transcript_corrections``
applied whatever that file held to whatever render was running, with no check
that the two had anything to do with each other (the staleness class
``editor_plan_context_matches()`` guards for editor plans).

The per-episode file is the source of truth. The global file remains as the
GUI's working copy, for anything that still reads it, and is never trusted
without being matched to the render's own source video.
"""
from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path
from typing import Any
from safe_io import write_text_atomic

try:
    from .pipeline_paths import OUTPUT_DIR
except ImportError:
    from pipeline_paths import OUTPUT_DIR

CORRECTIONS_DIR = OUTPUT_DIR / "transcript_corrections"


def episode_key(video_path: str | Path | None) -> str:
    """Stable identity for an episode: file name plus size in bytes, so moving
    the file to another folder keeps its corrections while a different episode
    does not collide. Empty for no video. A missing file falls back to the name
    alone."""
    if not video_path:
        return ""
    path = Path(str(video_path))
    name = path.name.lower()
    if not name:
        return ""
    try:
        size = path.stat().st_size
    except OSError:
        size = -1
    digest = hashlib.sha256(f"{name}|{size}".encode("utf-8")).hexdigest()[:16]
    slug = re.sub(r"[^a-z0-9]+", "-", path.stem.lower()).strip("-")[:40] or "episode"
    return f"{slug}-{digest}"


def same_episode(first: str | Path | None, second: str | Path | None) -> bool:
    key_first, key_second = episode_key(first), episode_key(second)
    return bool(key_first) and key_first == key_second


def episode_path(
    video_path: str | Path | None, directory: Path | None = None
) -> Path | None:
    key = episode_key(video_path)
    if not key:
        return None
    return (directory or CORRECTIONS_DIR) / f"{key}.json"


def _clean_entries(raw: Any) -> list[dict[str, Any]]:
    entries: list[dict[str, Any]] = []
    if not isinstance(raw, list):
        return entries
    for item in raw:
        if not isinstance(item, dict):
            continue
        try:
            start = float(item.get("start"))
            end = float(item.get("end", start))
        except (TypeError, ValueError):
            continue
        text = str(item.get("corrected_text", "") or "").strip()
        if not text or end < start:
            continue
        entries.append(
            {
                "start": start,
                "end": end,
                "original_text": str(item.get("original_text", "") or ""),
                "corrected_text": text,
            }
        )
    return entries


def load_episode_corrections(
    video_path: str | Path | None, directory: Path | None = None
) -> list[dict[str, Any]]:
    path = episode_path(video_path, directory)
    if path is None:
        return []
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return []
    return _clean_entries(data.get("corrections") if isinstance(data, dict) else None)


def save_episode_corrections(
    video_path: str | Path | None,
    corrections: list[dict[str, Any]],
    directory: Path | None = None,
) -> Path | None:
    """Write this episode's corrections. An empty list deletes the file, so a
    reset really does reset."""
    path = episode_path(video_path, directory)
    if path is None:
        return None
    entries = _clean_entries(corrections)
    try:
        if not entries:
            path.unlink(missing_ok=True)
            return path
        path.parent.mkdir(parents=True, exist_ok=True)
        payload = {
            "episode_key": episode_key(video_path),
            "source_video": str(video_path),
            "correction_count": len(entries),
            "corrections": entries,
        }
        write_text_atomic(path, json.dumps(payload, indent=2, ensure_ascii=False) + "\n")
    except OSError:
        return None
    return path


def _float_or_none(value: Any) -> float | None:
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def select_corrections_for_render(
    render_settings: dict[str, Any],
    working_payload: dict[str, Any],
    directory: Path | None = None,
) -> tuple[list[dict[str, Any]], float | None, list[str]]:
    """The corrections that belong to the render described by
    ``render_settings`` (its ``source_video`` and selection), the
    ``selection_start`` to map them with, and human-readable notes.

    Corrections are absolute source time, so the mapping origin is the current
    render's selection start -- not the one the GUI happened to have when the
    correction was saved (a 10-clip batch has ten different selections against
    one episode). Anything bound to a different episode, or outside this
    render's selection window, is dropped with a note."""
    notes: list[str] = []
    working = _clean_entries(working_payload.get("corrections"))
    source = str(render_settings.get("source_video", "") or "").strip()

    if not source:
        notes.append(
            "render settings name no source video; corrections cannot be "
            "validated against this render (using the working copy as-is)"
        )
        return working, _float_or_none(working_payload.get("selection_start")), notes

    stored = load_episode_corrections(source, directory)
    if stored:
        entries = stored
    elif same_episode(working_payload.get("source_video"), source):
        entries = working
    else:
        entries = []
        if working:
            notes.append(
                f"ignored {len(working)} correction(s) bound to a different "
                "episode than this render's source video"
            )

    selection_start = _float_or_none(render_settings.get("selection_start"))
    selection_end = _float_or_none(render_settings.get("selection_end"))
    if selection_start is None or selection_end is None or selection_end <= selection_start:
        return entries, selection_start, notes

    inside = [
        entry
        for entry in entries
        if entry["end"] > selection_start and entry["start"] < selection_end
    ]
    if len(inside) != len(entries):
        notes.append(
            f"skipped {len(entries) - len(inside)} correction(s) outside this "
            "render's selection window"
        )
    return inside, selection_start, notes
