"""Non-widget helpers behind the "Make Clips" button (round 7, item 5).

The button wraps tools/batch_shorts.py; it does not reimplement it. Every time
the GUI and batch paths have diverged in this project -- persistent title, SFX
planning, emoji parity -- something silently stopped working on one side. So
everything here is argument building and process hygiene around the existing
runner:

* resolve the episode's transcript cache with subtitles.py's own lookup
  (NOT output/subtitles.json, which every render rewrites at clip level);
* snapshot the pinned ``output/`` plan files before a run and restore them
  after, because ``pipeline_paths.py`` pins every intermediate to a fixed
  global path -- a batch would otherwise silently replace the user's editor
  state on disk (moved emoji, resized SFX, persistent title...);
* kill a run's whole process tree on cancel. ``QProcess.kill()`` alone ends
  only batch_shorts.py; render.py and its ffmpeg would keep running and keep
  writing those same pinned files.

Nothing here imports Qt, so it is unit-testable.
"""
from __future__ import annotations

import os
import re
import shutil
import signal
import subprocess
import sys
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from pipeline_paths import WORK_DIR

ROOT = Path(__file__).resolve().parent.parent

BATCH_SCRIPT = ROOT / "tools" / "batch_shorts.py"
BATCH_PROFILE = ROOT / "profiles" / "signature.json"
OUTPUT_DIR = WORK_DIR

# Keep in step with tools/batch_shorts.py RUN_SUBDIR (its layout: MP4s in the
# batch folder, everything else here).
RUN_SUBDIR_NAME = "_run"

MIN_CLIPS = 1
MAX_CLIPS = 10

# Files at the top level of output/ that the pipeline pins and a run rewrites.
STATE_SUFFIXES = (".json", ".ass")
FFMPEG_IMAGE = "ffmpeg.exe"


# ---------------------------------------------------------------------
# Transcript
# ---------------------------------------------------------------------

def resolve_transcript_cache(video_path: Path, quality: str) -> Path | None:
    """The still-valid transcript cache for this exact video at this quality,
    found with subtitles.py's own identity rules (content hash included), or
    None when there is none. Legacy (pre-quality) caches are not returned:
    they need migrating, which Find Best Clips does."""
    import subtitles

    quality = subtitles.normalize_quality(quality)
    try:
        candidates = subtitles.build_cache_candidates(
            video_path,
            quality,
            subtitles.model_candidates_for_quality(quality),
        )
    except OSError:
        return None
    for candidate in candidates:
        if candidate["legacy"]:
            continue
        data = subtitles.read_json(candidate["path"])
        if data is not None and subtitles.cache_is_valid(data, candidate["identity"]):
            return Path(candidate["path"])
    return None


# ---------------------------------------------------------------------
# Command and folders
# ---------------------------------------------------------------------

def clamp_clip_count(value: object) -> int:
    try:
        count = int(value)  # type: ignore[call-overload]
    except (TypeError, ValueError):
        count = MAX_CLIPS
    return max(MIN_CLIPS, min(MAX_CLIPS, count))


def build_command(
    python: str,
    source: Path,
    transcript: Path,
    count: int,
    out_dir: Path,
    *,
    script: Path = BATCH_SCRIPT,
    profile: Path = BATCH_PROFILE,
) -> list[str]:
    return [
        python,
        str(script),
        "--source", str(source),
        "--transcript", str(transcript),
        "--profile", str(profile),
        "--max-clips", str(clamp_clip_count(count)),
        "--out-dir", str(out_dir),
    ]


def new_batch_dir(
    source: Path,
    *,
    root: Path = ROOT,
    now: datetime | None = None,
) -> Path:
    """A new, unique folder per run: batches/<source>_<timestamp>. Not created."""
    stamp = (now or datetime.now()).strftime("%Y%m%d_%H%M%S")
    slug = re.sub(r"[^a-z0-9]+", "-", source.stem.lower()).strip("-")[:40] or "episode"
    base = root / "batches" / f"{slug}_{stamp}"
    candidate, number = base, 2
    while candidate.exists():
        candidate = base.with_name(f"{base.name}-{number}")
        number += 1
    return candidate


# ---------------------------------------------------------------------
# Progress
# ---------------------------------------------------------------------

@dataclass
class BatchProgress:
    stage: str = "starting"   # starting | discovery | rendering | done
    index: int = 0            # 1-based clip being rendered
    total: int = 0
    ok: int = 0
    failed: int = 0
    title: str = ""
    doing: str = ""           # the step it is on, in plain words
    percent: int = 0          # how far through this clip, or through finding them

    @property
    def label(self) -> str:
        doing = f"\n{self.doing[:1].upper()}{self.doing[1:]}..." if self.doing else ""
        if self.stage == "discovery":
            return f"Finding the best clips{doing or '...'}"
        if self.stage == "rendering" and self.total:
            return f"Making Short {self.index} of {self.total}: {self.title}{doing}"
        if self.stage == "done":
            return f"Finished: {self.ok} rendered, {self.failed} failed."
        return "Starting..."

    def share_done(self, asked_for: int) -> float:
        """How much of the whole batch is done, 0 to 1. Finding the clips takes
        about as long as making one, so it counts as one."""
        if self.stage == "done":
            return 1.0
        found = 0 if self.stage in ("starting", "discovery") else 1
        finished = found + self.ok + self.failed + self.percent / 100
        return min(1.0, finished / ((self.total or asked_for) + 1))


_RANKED_RE = re.compile(r"(\d+) candidate clip\(s\) ranked")
_STEP_RE = re.compile(r"^  step (\d+)%: (.*)$")
_RENDERING_RE = re.compile(r'^\[(\d+)/(\d+)\] rendering .*?"(.*)"\s*$')


class ProgressParser:
    """Turns the runner's own stdout lines into BatchProgress. The runner's
    log format is the contract; this only reads it."""

    def __init__(self) -> None:
        self.progress = BatchProgress()

    def feed(self, line: str) -> BatchProgress:
        text = line.rstrip("\r\n")
        current = self.progress
        if "Running clip discovery" in text:
            current.stage = "discovery"
        elif match := _RANKED_RE.search(text):
            current.total = int(match.group(1))
        elif match := _RENDERING_RE.match(text):
            current.stage = "rendering"
            current.index = int(match.group(1))
            current.total = int(match.group(2))
            current.title = match.group(3)
            current.doing, current.percent = "", 0
        elif match := _STEP_RE.match(text):
            current.percent = int(match.group(1))
            current.doing = match.group(2)
        elif text.startswith("  OK ("):
            current.ok += 1
            current.doing, current.percent = "", 0
        elif text.startswith("  FAILED"):
            current.failed += 1
            current.doing, current.percent = "", 0
        elif text.startswith("Batch complete"):
            current.stage = "done"
        return current


# ---------------------------------------------------------------------
# Pinned-state snapshot / restore
# ---------------------------------------------------------------------

def _state_files(directory: Path) -> list[Path]:
    if not directory.is_dir():
        return []
    return sorted(
        path
        for path in directory.iterdir()
        if path.is_file() and path.suffix.lower() in STATE_SUFFIXES
    )


def snapshot_state(
    backup_dir: Path,
    output_dir: Path = OUTPUT_DIR,
) -> list[str]:
    """Copy the top-level plan/settings files aside; returns their names."""
    backup_dir.mkdir(parents=True, exist_ok=True)
    names = []
    for path in _state_files(output_dir):
        shutil.copy2(path, backup_dir / path.name)
        names.append(path.name)
    return names


def restore_state(
    backup_dir: Path,
    snapshot_names: list[str],
    output_dir: Path = OUTPUT_DIR,
) -> dict[str, list[str]]:
    """Put the snapshotted files back and remove any top-level plan file the
    run created that did not exist before, so the interactive session sees
    exactly the state it had. Call only after the run's process tree is dead:
    a restore before that is overwritten by an in-flight render."""
    restored: list[str] = []
    for name in snapshot_names:
        source = backup_dir / name
        if source.is_file():
            shutil.copy2(source, output_dir / name)
            restored.append(name)
    removed: list[str] = []
    known = set(snapshot_names)
    for path in _state_files(output_dir):
        if path.name not in known:
            try:
                path.unlink()
                removed.append(path.name)
            except OSError:
                pass
    return {"restored": restored, "removed": removed}


# ---------------------------------------------------------------------
# Process hygiene
# ---------------------------------------------------------------------

def remove_backup(backup_dir: Path) -> None:
    """Delete the snapshot once it has been restored, so the batch folder ends
    up holding only the MP4s and _run/'s logs."""
    shutil.rmtree(backup_dir, ignore_errors=True)


def kill_process_tree(pid: int) -> bool:
    """Kill a process and all its descendants. On Windows that is
    `taskkill /T /F` on the exact PID -- never a command-line match, which can
    hit unrelated processes."""
    if pid <= 0:
        return False
    if sys.platform.startswith("win"):
        result = subprocess.run(
            ["taskkill", "/PID", str(pid), "/T", "/F"],
            capture_output=True,
            text=True,
        )
        return result.returncode == 0
    try:
        os.killpg(os.getpgid(pid), signal.SIGKILL)
        return True
    except (OSError, ProcessLookupError):
        return False


def parse_tasklist_pids(output: str) -> set[int]:
    """PIDs from `tasklist /FO CSV /NH` output."""
    pids: set[int] = set()
    for line in output.splitlines():
        parts = [part.strip().strip('"') for part in line.split('","')]
        if len(parts) >= 2 and parts[1].strip('"').isdigit():
            pids.add(int(parts[1].strip('"')))
    return pids


def running_pids(image_name: str = FFMPEG_IMAGE) -> set[int]:
    """PIDs of running processes with this image name (Windows)."""
    if not sys.platform.startswith("win"):
        result = subprocess.run(
            ["pgrep", "-x", Path(image_name).stem], capture_output=True, text=True
        )
        return {int(p) for p in result.stdout.split() if p.isdigit()}
    result = subprocess.run(
        ["tasklist", "/FI", f"IMAGENAME eq {image_name}", "/FO", "CSV", "/NH"],
        capture_output=True,
        text=True,
    )
    return parse_tasklist_pids(result.stdout)


def new_pids(before: set[int], after: set[int]) -> set[int]:
    """Processes that appeared during the run and are still alive."""
    return set(after) - set(before)


def pids_mentioning(pids: set[int], folders: list[Path]) -> set[int]:
    """The ones whose command names one of these folders. Another program may be
    using FFmpeg at the same time (a screen recorder, say), and that one isn't ours."""
    if not pids or not sys.platform.startswith("win"):
        return set(pids)
    wanted = " or ".join(f"ProcessId={pid}" for pid in sorted(pids))
    result = subprocess.run(
        [
            "powershell", "-NoProfile", "-NonInteractive", "-Command",
            "[Console]::OutputEncoding = [Text.Encoding]::UTF8; "
            f"Get-CimInstance Win32_Process -Filter '{wanted}' | "
            "ForEach-Object { \"$($_.ProcessId) $($_.CommandLine)\" }",
        ],
        capture_output=True, text=True, encoding="utf-8", errors="replace",
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )
    names = [str(folder).lower() for folder in folders]
    found = set()
    for line in result.stdout.splitlines():
        pid, _, command = line.partition(" ")
        if pid.isdigit() and any(name in command.lower() for name in names):
            found.add(int(pid))
    return found


def kill_pids(pids: set[int]) -> int:
    return sum(1 for pid in sorted(pids) if kill_process_tree(pid))
