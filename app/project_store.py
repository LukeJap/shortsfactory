"""One saved project per source video, under output/projects/.

The editor and the render share a single working file
(output/editor_asset_plan.json), so before this existed, generating SFX or emoji
on a second clip erased the first clip's edits. A project keeps every clip's
edit plan, plus the manual cuts, the suggested clips, the last selection, the
caption placement and the music choice, so any of it can be brought back.
Transcript corrections already have their own per-episode file.
"""
from __future__ import annotations

import copy
import uuid
from pathlib import Path
from typing import Any

from pipeline_paths import WORK_DIR
from safe_io import read_json_recovering, write_json_atomic
from transcript_corrections_store import episode_key

PROJECTS_DIR = WORK_DIR / "projects"
SESSION_PATH = WORK_DIR / "session.json"
RECAP_ONLY_KINDS = {"VOICEOVER", "RECAP_VISUAL_FX", "RECAP_MOTION"}
SELECTION_TOLERANCE_SECONDS = 0.12


def new_edit_id() -> str:
    return uuid.uuid4().hex[:12]


def project_path(video_path: str | Path | None, directory: Path | None = None) -> Path | None:
    key = episode_key(video_path)
    return (directory or PROJECTS_DIR) / f"{key}.json" if key else None


def empty_project(video_path: str | Path) -> dict[str, Any]:
    return {"version": 1, "source_video": str(video_path), "clips": {}}


def load_project(video_path: str | Path, directory: Path | None = None) -> dict[str, Any]:
    path = project_path(video_path, directory)
    project = read_json_recovering(path) if path else {}
    if not isinstance(project.get("clips"), dict):
        project = {**empty_project(video_path), **project, "clips": {}}
    project["source_video"] = str(video_path)
    return project


def save_project(project: dict[str, Any], directory: Path | None = None) -> None:
    path = project_path(project.get("source_video"), directory)
    if path:
        write_json_atomic(path, project, keep_backup=True)


def store_clip_plan(project: dict[str, Any], plan: dict[str, Any]) -> None:
    edit_id = str(plan.get("edit_id") or "")
    if not edit_id:
        return
    kept = copy.deepcopy(plan)
    # Making a Recap borrows the same timeline; its pieces belong to the Recap.
    kept["clips"] = [
        clip
        for clip in kept.get("clips") or []
        if str(clip.get("kind", "")).upper() not in RECAP_ONLY_KINDS
    ]
    project.setdefault("clips", {})[edit_id] = kept


def find_clip_plan(
    project: dict[str, Any], selection_start: float, selection_end: float
) -> dict[str, Any] | None:
    """The saved plan for this selection, the closest one if two are near."""
    best: tuple[float, dict[str, Any]] | None = None
    for plan in project.get("clips", {}).values():
        try:
            start_gap = abs(float(plan["selection_start"]) - selection_start)
            end_gap = abs(float(plan["selection_end"]) - selection_end)
        except (KeyError, TypeError, ValueError):
            continue
        if max(start_gap, end_gap) > SELECTION_TOLERANCE_SECONDS:
            continue
        if best is None or start_gap + end_gap < best[0]:
            best = (start_gap + end_gap, plan)
    return copy.deepcopy(best[1]) if best else None


def save_session(video_path: str | Path) -> None:
    write_json_atomic(SESSION_PATH, {"source_video": str(video_path)})


def last_session_source() -> Path | None:
    text = str(read_json_recovering(SESSION_PATH).get("source_video") or "")
    return Path(text) if text and Path(text).is_file() else None


def recent_projects() -> list[dict[str, Any]]:
    """Episodes worked on before whose video is still there, newest first."""

    found = []
    for path in PROJECTS_DIR.glob("*.json"):
        project = read_json_recovering(path)
        source = Path(str(project.get("source_video") or ""))
        if not source.is_file():
            continue
        clips = project.get("clips") if isinstance(project.get("clips"), dict) else {}
        found.append(
            {
                "path": source,
                "modified": path.stat().st_mtime,
                "edited": sum(1 for plan in clips.values() if _has_edits(plan)),
                "found": _clips_found(project),
                "moment": _start_of_selection(project),
            }
        )
    return sorted(found, key=lambda entry: entry["modified"], reverse=True)


def _clips_found(project: dict[str, Any]) -> int:
    analysis = project.get("analysis")
    found = analysis.get("candidate_clips") if isinstance(analysis, dict) else None
    return len(found) if isinstance(found, list) else 0


def _has_edits(plan: Any) -> bool:
    if not isinstance(plan, dict):
        return False
    title = plan.get("persistent_title")
    return bool(plan.get("clips") or (isinstance(title, dict) and title.get("text")))


def _start_of_selection(project: dict[str, Any]) -> float:
    try:
        return max(0.0, float(project["selection_ms"][0]) / 1000)
    except (KeyError, IndexError, TypeError, ValueError):
        return 0.0
