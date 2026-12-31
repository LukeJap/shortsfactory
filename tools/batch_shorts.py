r"""Phase A batch pipeline: one episode in, N finished Shorts out.

Chains the two existing headless CLIs the GUI already drives as subprocesses
-- app/analyze.py (clip discovery) and app/render.py (per-clip render) --
over every ranked candidate clip from one episode, applying a single locked
editing profile to every render. See docs/briefs/BRIEF_phaseA_batch_pipeline.md
for the design rationale.

    .\.venv\Scripts\python.exe tools\batch_shorts.py `
        --source "input\s17e9b farmers market feud.mp4" `
        --transcript "output\transcript_cache\6fe326....json" `
        --profile profiles\default.json `
        --max-clips 10 `
        --out-dir batches\farmers_market_feud

Runs strictly sequentially -- one render at a time, never in parallel.
app/pipeline_paths.py pins every intermediate plan file (subtitles.json,
sfx_plan.json, edit_plan.json, ...) to one fixed path under output/; two
renders in flight at once would overwrite each other's plans mid-render.
That's also fine on the merits: these renders are ffmpeg/GPU-bound and would
contend for the same GPU anyway. Do not "optimize" this into parallelism
without first giving render.py's pipeline stages a per-run output directory
(the brief sketches an SHORTSFACTORY_OUTPUT_DIR env-var override).

Failure policy is "degrade, never abort": one clip failing to render logs the
error, marks that clip "failed" in batch.json, and the batch continues. A
10-clip batch that produces 9 good Shorts is a good outcome.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import subprocess
import sys
import threading
import time
from concurrent.futures import Future
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
APP_DIR = ROOT / "app"
if str(APP_DIR) not in sys.path:
    sys.path.insert(0, str(APP_DIR))

from pipeline_paths import WORK_DIR  # noqa: E402
from render_problems import left_out  # noqa: E402
from render import timestamp_to_seconds  # noqa: E402  (needs APP_DIR on sys.path first)
from visual_emphasis import write_render_settings  # noqa: E402
from editor_asset_plan import (  # noqa: E402
    load_editor_asset_plan,
    save_editor_asset_plan,
    set_editor_plan_context,
)
from canvas_config import OUTPUT_WIDTH  # noqa: E402
from emoji_overlay import EMOJI_SIZE  # noqa: E402
from persistent_title import (  # noqa: E402
    fit_title_on_one_line,
    persistent_title_state_from_plan,
    set_persistent_title_on_plan,
    set_persistent_title_transform_on_plan,
)
from caption_term_guard import CaptionGuardViolation, check_generated_text  # noqa: E402
import post_file  # noqa: E402

# Round 7, item 5: the batch folder holds only the finished MP4s -- that is
# the point of the "Make 10 Clips" button -- so everything else (analyze.log,
# per-clip logs and metadata, batch.json, the emoji contact sheet) lives here.
RUN_SUBDIR = "_run"

ANALYZE_SCRIPT = APP_DIR / "analyze.py"
RENDER_SCRIPT = APP_DIR / "render.py"
ANALYSIS_PATH = WORK_DIR / "analysis.json"
DEFAULT_PROFILE_PATH = ROOT / "profiles" / "default.json"

# render.py always finishes a run at this fixed path (app/render.py's
# CAPTION_OUTPUT_PATH) regardless of --source/--start/--end -- see
# organize_rendered_output() (STEP 11), which leaves this one file in place
# and archives every other intermediate into output/rendered/_components.
RENDERED_OUTPUT_PATH = WORK_DIR / "rendered" / "short1_captioned.mp4"

# The rubric sub-scores app/analyze.py attaches to each candidate clip
# (analyze.py's RUBRIC_FIELDS).
RUBRIC_FIELDS = ("hook_strength", "self_contained", "payoff", "peak")

# Keys of a profile dict that map onto output/render_settings.json, matching
# what the GUI itself writes (app/gui_app/mixins/settings.py's
# save_render_settings()) and what app/render.py actually reads. "music" has
# no render_settings equivalent -- render.py's base pipeline has no music
# stage at all (music_overlay.py only runs from the editor, after a base
# render exists) -- so it is recorded in the profile/metadata for
# traceability but not written here.
RENDER_SETTINGS_KEYS = (
    "fx_intensity",
    "visual_fx_strength",
    "auto_cut_aggression",
    "sfx_mode",
    "emoji_enabled",
    "min_emoji_events",
    "standard_video_speed",
    "standard_audio_pitch_semitones",
    "caption_position_y",
    # Signature-style profile additions, read by make_captions.py's
    # choose_emoji_events() (see docs/briefs/brief-signature-style-
    # followups.md item 1's two-pass selection and item 2's blocklist).
    # persistent_emoji is a dict, passed straight through as JSON.
    #
    # Deliberately NOT here: "sfx_intensity", "emoji_placement",
    # "emoji_band" (originally in brief-signature-style-profile.md) --
    # dropped by the follow-up brief's item 3 because no pipeline stage
    # reads any of the three. A dead key recorded in a file whose hash is
    # stamped on every finished Short is worse than no key: a future edit
    # to it silently does nothing while the hash claims the render changed.
    "emoji_max_gap_seconds",
    "emoji_duration_seconds",
    "emoji_reuse_spacing_seconds",
    "emoji_blocklist",
    "persistent_emoji",
)

PERSISTENT_TITLE_MAX_CHARACTERS = 40
POST_WORDS_WAIT_SECONDS = 20


def log(message: str = "") -> None:
    print(message, flush=True)


# ---------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------

def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="ShortsFactory Phase A: one episode in, N finished Shorts out.",
    )
    parser.add_argument(
        "--source",
        required=True,
        help="Path to the source episode video.",
    )
    parser.add_argument(
        "--transcript",
        required=True,
        help=(
            "Path to the episode's Whisper transcript JSON. Episode-level "
            "transcription happens in the GUI, not in this CLI -- transcribe "
            "once there, then batch."
        ),
    )
    parser.add_argument(
        "--profile",
        default=str(DEFAULT_PROFILE_PATH),
        help="Locked editing profile JSON, applied to every clip (default: profiles/default.json).",
    )
    parser.add_argument(
        "--max-clips",
        type=int,
        default=10,
        help="Number of ranked clip candidates to discover and render (default: 10).",
    )
    parser.add_argument(
        "--out-dir",
        default=None,
        help=(
            "Batch folder (default: batches/<source-name>). It holds only the "
            "finished MP4s; logs, per-clip metadata, batch.json and the emoji "
            "contact sheet go in <out-dir>/_run/."
        ),
    )
    return parser.parse_args(argv)


def resolve_existing_path(value: str, flag: str) -> Path:
    path = Path(value)
    if not path.is_absolute():
        path = ROOT / path
    path = path.resolve()
    if not path.exists():
        raise SystemExit(f"{flag} does not exist: {path}")
    return path


def resolve_out_dir(value: str | None, source: Path) -> Path:
    if value:
        path = Path(value)
        if not path.is_absolute():
            path = ROOT / path
        return path.resolve()
    return ROOT / "batches" / slugify(source.stem)


# ---------------------------------------------------------------------
# Editing profile
# ---------------------------------------------------------------------

def load_profile(path: Path) -> dict[str, Any]:
    if not path.exists():
        raise SystemExit(f"Editing profile not found: {path}")
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise SystemExit(f"Editing profile is not valid JSON: {path} ({exc})") from exc
    if not isinstance(data, dict):
        raise SystemExit(f"Editing profile must be a JSON object: {path}")
    return data


def profile_hash(profile: dict[str, Any]) -> str:
    """Short, stable hash of the profile (independent of key order) so a
    finished Short can always be traced back to the exact settings that
    produced it."""
    canonical = json.dumps(profile, sort_keys=True, ensure_ascii=False)
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()[:12]


def render_settings_payload(
    profile: dict[str, Any],
    *,
    source: Path | None = None,
    selection_start: float | None = None,
    selection_end: float | None = None,
    persistent_emoji_choice: dict[str, Any] | None = None,
    transcript_quality: str = "",
) -> dict[str, Any]:
    payload = {key: profile[key] for key in RENDER_SETTINGS_KEYS if key in profile}
    if payload.get("caption_position_y") is None:
        # Matches the GUI: only include a manual caption position when one
        # is actually set, so the default falls back to render.py's own
        # MarginV-based placement instead of an explicit None.
        payload.pop("caption_position_y", None)

    # Round 3, item 6: a per-clip persistent-emoji choice (analyze.py's
    # add_persistent_emoji_to_selected_clips(), only produced when the
    # profile's own persistent_emoji.mode is "auto") overrides *a copy* of
    # the profile's persistent_emoji block, never the profile dict itself --
    # profile_hash() is computed once from the original profile and has to
    # keep describing the locked settings applied to every clip, not this
    # one clip's roll of the dice.
    profile_persistent_emoji = profile.get("persistent_emoji")
    if (
        persistent_emoji_choice
        and isinstance(profile_persistent_emoji, dict)
        and str(profile_persistent_emoji.get("mode", "fixed")).strip().lower() == "auto"
    ):
        merged_persistent_emoji = dict(profile_persistent_emoji)
        if persistent_emoji_choice.get("disabled"):
            # Round 7, item 2: analyze.py found nothing to draw from (empty
            # reaction-asset pool). Switch the persistent emoji off for this
            # clip -- do not let the profile's own configured glyph fill in.
            merged_persistent_emoji["enabled"] = False
            merged_persistent_emoji["emoji"] = ""
            merged_persistent_emoji["asset_path"] = ""
            merged_persistent_emoji["asset_description"] = ""
        else:
            merged_persistent_emoji["emoji"] = persistent_emoji_choice.get(
                "emoji", merged_persistent_emoji.get("emoji", "")
            )
            merged_persistent_emoji["asset_path"] = persistent_emoji_choice.get("asset_path", "")
            merged_persistent_emoji["asset_description"] = persistent_emoji_choice.get(
                "asset_description", ""
            )
        payload["persistent_emoji"] = merged_persistent_emoji

    if source is not None and selection_start is not None and selection_end is not None:
        # Lets render.py's STEP 2 (run_transcript_step -> source_transcript_
        # selection) slice this clip's captions straight out of the
        # episode-level transcript cache clip discovery already produced,
        # instead of re-running Whisper on short1_base.mp4 for every clip in
        # the batch. Without these three keys, source_transcript_selection()
        # returns None on an empty "source_video" and silently falls back to
        # a fresh transcription per clip -- it still works, just slower and
        # ignoring the --transcript the batch was given.
        payload["source_video"] = str(source)
        payload["selection_start"] = selection_start
        payload["selection_end"] = selection_end
    if transcript_quality:
        # Saved transcripts are kept apart by quality. Without this the export asks
        # for the default one and listens to the whole episode again to make it.
        payload["transcription_quality"] = transcript_quality

    return payload


def apply_profile(
    profile: dict[str, Any],
    *,
    source: Path | None = None,
    selection_start: float | None = None,
    selection_end: float | None = None,
    persistent_emoji_choice: dict[str, Any] | None = None,
    transcript_quality: str = "",
) -> None:
    """Write output/render_settings.json from the locked profile plus this
    clip's selection. The profile is the roadmap's "locked editing profile":
    the same numbers applied before every render in the batch, reproducible
    and recorded in each clip's metadata via profile_hash(). Reuses
    visual_emphasis.write_render_settings so legacy-preset migration and
    sfx_mode normalization stay identical to what the GUI itself writes.
    """
    write_render_settings(
        render_settings_payload(
            profile,
            source=source,
            selection_start=selection_start,
            selection_end=selection_end,
            persistent_emoji_choice=persistent_emoji_choice,
            transcript_quality=transcript_quality,
        )
    )


def transcript_quality(transcript: Path) -> str:
    """Which quality setting made this transcript, or "" when it doesn't say."""
    try:
        data = json.loads(transcript.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return ""
    return str(data.get("quality") or "") if isinstance(data, dict) else ""


def truncate_title_for_persistent_display(
    title: str,
    max_chars: int = PERSISTENT_TITLE_MAX_CHARACTERS,
) -> str:
    """Cap a ranker-produced title for the persistent on-screen title layer.

    This is a fallback for when the ranker overruns its own "at most
    TITLE_MAX_WORDS words" prompt instruction (analyze.py) -- truncation is
    the wrong *primary* layer (a title that stops mid-phrase reads as a bug),
    but is still needed as a backstop. MAX_TITLE_CHARACTERS (persistent_
    title.py) is 180 -- fine for the text field, but wraps badly at a
    profile's narrow persistent_title width. 40 chars comfortably covers a
    compliant short title (e.g. a 4-word title in the high 20s/low 30s) so
    this only fires on a genuine overrun, not on every render. Falls back to
    a word boundary rather than cutting mid-word.

    See apply_persistent_title() for the "log when it fires" caller.
    """
    title = " ".join(str(title or "").split())
    if len(title) <= max_chars:
        return title
    truncated = title[:max_chars]
    if " " in truncated:
        truncated = truncated.rsplit(" ", 1)[0]
    return truncated.rstrip()


def title_right_edge(profile: dict[str, Any]) -> float:
    """How far right a title may reach: up to the emoji beside it, if there is one."""
    emoji = profile.get("persistent_emoji")
    if not isinstance(emoji, dict) or not emoji.get("enabled"):
        return 0.97
    half = EMOJI_SIZE * float(emoji.get("scale") or 1.0) / 2 / OUTPUT_WIDTH
    return min(0.97, float(emoji.get("position_x") or 1.0) - half - 0.02)


def apply_persistent_title(
    profile: dict[str, Any],
    *,
    title: str,
    source: Path,
    selection_start: float,
    selection_end: float,
) -> None:
    """Write output/editor_asset_plan.json's persistent_title block from this
    clip's ranker title and the profile's transform, before invoking
    render.py -- render.py reads persistent_title off exactly this plan at
    the very start of its own main() (see persistent_title.py's
    write_persistent_title_ass()). Unlike render_settings.json, this plan
    isn't rewritten wholesale per clip by anything else in the batch path,
    so it's cleared and reset explicitly every time: a profile with no
    persistent_title (e.g. profiles/default.json) must not inherit a title
    left over from a previous clip or profile in the same session, and a
    stale SFX/EMOJI "clips" list from an earlier GUI session over this same
    output/ directory must not leak into a batch render either.
    """
    plan = load_editor_asset_plan()
    plan = set_editor_plan_context(
        plan,
        source,
        selection_start,
        selection_end,
        clear_clips_on_change=True,
    )

    transform = profile.get("persistent_title")
    display_title = ""
    if isinstance(transform, dict) and transform.get("active", True):
        normalized_title = " ".join(str(title or "").split())
        display_title = truncate_title_for_persistent_display(title)
        if display_title != normalized_title:
            # The ranker's prompt targets "at most TITLE_MAX_WORDS words"
            # (analyze.py) precisely so this shouldn't fire in the normal
            # case -- if it does, that's the prompt constraint not holding,
            # worth seeing rather than silently shipping a mid-phrase cut.
            log(
                f"  WARNING: persistent title truncated "
                f"({len(normalized_title)} chars -> {len(display_title)}): "
                f"{normalized_title!r} -> {display_title!r}"
            )

    plan = set_persistent_title_on_plan(plan, display_title)
    if display_title and isinstance(transform, dict):
        placed = persistent_title_state_from_plan({"persistent_title": transform})
        plan = set_persistent_title_transform_on_plan(
            plan,
            y=placed["y"],
            active=True,
            **fit_title_on_one_line(
                display_title, placed["x"], placed["scale"], title_right_edge(profile)
            ),
        )
    save_editor_asset_plan(plan)


# ---------------------------------------------------------------------
# Slugs
# ---------------------------------------------------------------------

def slugify(text: str, fallback: str = "clip") -> str:
    text = re.sub(r"[^a-z0-9]+", "-", (text or "").strip().lower()).strip("-")
    return text[:60] or fallback


def unique_slug(base: str, used: set[str]) -> str:
    if base not in used:
        return base
    for index in range(2, 1000):
        candidate = f"{base}-{index}"
        if candidate not in used:
            return candidate
    return f"{base}-{int(time.time())}"


# ---------------------------------------------------------------------
# Subprocess runners
# ---------------------------------------------------------------------

# What each render.py step is doing, in plain words, and how much of a Short's
# time has usually passed by then.
STEP_WORDS = {
    "1": ("cutting out the clip", 0),
    "2": ("looking for pauses and repeats", 26),
    "5": ("cutting out the pauses", 29),
    "6": ("adding camera moves and effects", 37),
    "9": ("adding captions and emojis", 68),
    "10": ("adding sound effects", 97),
}
_STEP_RE = re.compile(r"^=== STEP (\d+): ")
_CHECKED_RE = re.compile(r"Checked (scene|length) (\d+) of (\d+)")


def step_line(line: str) -> str | None:
    """What to tell the person watching when this line shows up in a step's log."""
    if match := _STEP_RE.match(line):
        words, percent = STEP_WORDS.get(match.group(1), ("", 0))
        return f"  step {percent}%: {words}" if words else None
    if match := _CHECKED_RE.search(line):
        what, done, total = match.group(1), int(match.group(2)), int(match.group(3))
        share = done / max(1, total)
        if what == "scene":
            return f"  step {round(60 * share)}%: checking scene {done} of {total}"
        return f"  step {round(60 + 30 * share)}%: trying other lengths for the best ones"
    return None


def stream_subprocess(cmd: list[str], log_path: Path) -> int:
    """Run cmd, writing its merged stdout/stderr to log_path as it arrives
    (so a long unattended run can be tailed), and return its exit code.
    Prints a short line whenever it starts something new."""
    log_path.parent.mkdir(parents=True, exist_ok=True)
    with log_path.open("w", encoding="utf-8") as log_file:
        process = subprocess.Popen(
            cmd,
            cwd=ROOT,
            env={**os.environ, "PYTHONUNBUFFERED": "1"},
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            encoding="utf-8",
            errors="replace",
            bufsize=1,
        )
        assert process.stdout is not None
        for line in process.stdout:
            log_file.write(line)
            log_file.flush()
            if doing := step_line(line):
                print(doing, flush=True)
        process.wait()
        return process.returncode


def read_log(log_path: Path) -> str:
    try:
        return log_path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return ""


def last_lines(log_path: Path, count: int = 4) -> list[str]:
    """What a failed step said at the end, which is where the reason is."""
    lines = read_log(log_path).splitlines()
    return [line.strip() for line in lines if line.strip()][-count:]


def run_analyze(source: Path, transcript: Path, max_clips: int, log_path: Path) -> int:
    cmd = [
        sys.executable,
        str(ANALYZE_SCRIPT),
        "--video", str(source),
        "--transcript", str(transcript),
        "--clip-discovery-only",
        "--max-clips", str(max_clips),
    ]
    return stream_subprocess(cmd, log_path)


def run_render(source: Path, start: str, end: str, log_path: Path) -> int:
    cmd = [
        sys.executable,
        str(RENDER_SCRIPT),
        "--source", str(source),
        "--start", start,
        "--end", end,
    ]
    return stream_subprocess(cmd, log_path)


# ---------------------------------------------------------------------
# Candidate clips
# ---------------------------------------------------------------------

def load_candidates(max_clips: int) -> list[dict[str, Any]]:
    if not ANALYSIS_PATH.exists():
        raise SystemExit(f"Clip discovery did not produce {ANALYSIS_PATH}.")
    data = json.loads(ANALYSIS_PATH.read_text(encoding="utf-8"))
    candidates = data.get("analysis", {}).get("candidate_clips", [])
    if not isinstance(candidates, list):
        candidates = []
    candidates = sorted(candidates, key=lambda c: c.get("score") or 0, reverse=True)
    return candidates[:max_clips]


def write_json(path: Path, data: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


# ---------------------------------------------------------------------
# Per-clip render
# ---------------------------------------------------------------------

def render_one_clip(
    index: int,
    total: int,
    candidate: dict[str, Any],
    source: Path,
    out_dir: Path,
    run_dir: Path,
    profile: dict[str, Any],
    phash: str,
    used_slugs: set[str],
    quality: str = "",
    words: PostWords | None = None,
) -> dict[str, Any]:
    title = str(candidate.get("title") or "").strip()
    start = str(candidate.get("start_timestamp") or "").strip()
    end = str(candidate.get("end_timestamp") or "").strip()
    duration = candidate.get("duration_seconds")

    # Round 6, item 1 backstop (brief-signature-style-round6.md): this title
    # is what the output filename (slugify() below) and the persistent
    # on-screen title (apply_persistent_title() below) are both built from.
    # analyze.py already rejects a blocked title before candidate["title"]
    # is ever set, so this should never fire -- it's here for a candidate
    # that reaches this function some other way (a stale candidates.json, a
    # future caller). Checked before the title is logged or slugified, so a
    # hit here can't leak the text into the console, batch.json, or the
    # filename itself; unlike analyze.py's titling pass there is no retry
    # available at this point, so this clip is skipped rather than reworked
    # -- still "cost the candidate, not the run".
    try:
        check_generated_text(
            title, clip_label=f"{source.name} [{start}-{end}]", field="persistent_title/filename"
        )
    except CaptionGuardViolation as exc:
        log(f"[{index}/{total}]  FAILED: {exc}")
        return {
            "index": index,
            "slug": "",
            "title": "",
            "hook": "",
            "persistent_emoji": candidate.get("persistent_emoji"),
            "score": candidate.get("score"),
            "sub_scores": {},
            "start_timestamp": start,
            "end_timestamp": end,
            "duration_seconds": duration,
            "source_video": source.name,
            "profile_hash": phash,
            "video": None,
            "metadata": None,
            "log": None,
            "render_seconds": None,
            "status": "failed",
            "error": str(exc),
        }

    display_title = title or f"clip {index}"
    log(f"[{index}/{total}] rendering {start} -> {end} \"{display_title}\"")

    slug = unique_slug(slugify(title) or f"clip-{index}", used_slugs)
    used_slugs.add(slug)
    stem = f"{index:02d}_{slug}"

    dest_video = out_dir / f"{stem}.mp4"
    dest_meta = run_dir / f"{stem}.json"
    clip_log_path = run_dir / f"{stem}.log"

    entry: dict[str, Any] = {
        "index": index,
        "slug": slug,
        "title": candidate.get("title", ""),
        "hook": candidate.get("hook", ""),
        # Round 7, item 1: title provenance -- "model", "hook", "hook-trim"
        # or "placeholder" (analyze.py), with title_note "ungrounded" when a
        # model title was kept despite sharing no content word with its clip,
        # and title_trimmed when the persistent on-screen title had to be
        # cut to fit (apply_persistent_title()).
        "title_source": candidate.get("title_source", ""),
        "title_note": candidate.get("title_note", ""),
        "title_trimmed": truncate_title_for_persistent_display(title)
        != " ".join(title.split()),
        # Round 3, item 6: which per-clip persistent emoji was chosen (None
        # means this clip's shortlist was empty and the profile's own
        # configured default applied instead) -- recorded for the same
        # traceability reason profile_hash is, since this is a data-driven
        # per-clip decision the locked profile alone doesn't describe.
        "persistent_emoji": candidate.get("persistent_emoji"),
        "score": candidate.get("score"),
        "sub_scores": {field: candidate[field] for field in RUBRIC_FIELDS if field in candidate},
        "start_timestamp": start,
        "end_timestamp": end,
        "duration_seconds": duration,
        "source_video": source.name,
        "profile_hash": phash,
        "video": None,
        "metadata": None,
        "log": str(clip_log_path),
        "render_seconds": None,
        "status": "failed",
        "error": None,
    }

    if not start or not end:
        entry["error"] = "Candidate is missing start/end timestamps."
        log(f"  FAILED: {entry['error']}")
        return entry

    selection_start = timestamp_to_seconds(start)
    selection_end = timestamp_to_seconds(end)

    try:
        apply_profile(
            profile,
            source=source,
            selection_start=selection_start,
            selection_end=selection_end,
            persistent_emoji_choice=candidate.get("persistent_emoji"),
            transcript_quality=quality,
        )
    except Exception as exc:  # profile write must never crash the batch
        entry["error"] = f"Could not write render_settings.json: {exc}"
        log(f"  FAILED: {entry['error']}")
        return entry

    try:
        apply_persistent_title(
            profile,
            title=candidate.get("title", ""),
            source=source,
            selection_start=selection_start,
            selection_end=selection_end,
        )
    except Exception as exc:  # plan write must never crash the batch
        entry["error"] = f"Could not write editor_asset_plan.json: {exc}"
        log(f"  FAILED: {entry['error']}")
        return entry

    render_start = time.monotonic()
    try:
        returncode = run_render(source, start, end, clip_log_path)
    except OSError as exc:
        entry["render_seconds"] = round(time.monotonic() - render_start, 1)
        entry["error"] = f"Could not launch render.py: {exc}"
        log(f"  FAILED: {entry['error']}")
        return entry
    entry["render_seconds"] = round(time.monotonic() - render_start, 1)

    if returncode != 0:
        entry["error"] = f"render.py exited with code {returncode}; see {clip_log_path.name}"
        log(f"  FAILED: {entry['error']}")
        return entry

    if not RENDERED_OUTPUT_PATH.exists():
        entry["error"] = f"render.py reported success but no output at {RENDERED_OUTPUT_PATH}"
        log(f"  FAILED: {entry['error']}")
        return entry

    try:
        RENDERED_OUTPUT_PATH.replace(dest_video)
    except OSError as exc:
        entry["error"] = f"Could not move rendered clip to {dest_video}: {exc}"
        log(f"  FAILED: {entry['error']}")
        return entry

    if words is not None:
        words.save(dest_video)
    entry["status"] = "success"
    entry["video"] = str(dest_video)
    write_json(dest_meta, entry)
    entry["metadata"] = str(dest_meta)

    log(f"  OK ({entry['render_seconds']:.0f}s) -> {dest_video.name}")
    missing = left_out(read_log(clip_log_path))
    if missing:
        log(f"  Made without {missing}. {clip_log_path.name} says why.")
    return entry


# ---------------------------------------------------------------------
# Words to post them with
# ---------------------------------------------------------------------

class PostWords:
    """The words for one Short. Each gets some at once from its own lines, and
    the AI's better ones when they are ready, so no video waits for them."""

    def __init__(self, clip: post_file.Clip) -> None:
        self.clip = clip
        self.video: Path | None = None
        self.better: Future = Future()

    def save(self, video: Path, wait: float = 0.0) -> bool:
        """Never costs a finished video: without words it can still be posted."""
        first = self.video is None
        self.video = video
        try:
            post_file.attach(self.better.result(timeout=wait), video)
            return True
        except Exception as exc:  # noqa: BLE001
            try:
                if first:
                    post_file.attach(post_file.make(self.clip, ai=False), video)
            except Exception:  # noqa: BLE001
                log(f"  Made without a title and description to post it with: {exc!r}")
            return False


def start_post_words(candidates: list[dict[str, Any]], source: Path, transcript: Path,
                     run_dir: Path) -> list[PostWords]:
    """Writes them one after another while the videos are being made."""
    notes = run_dir / "post_words.log"

    def say(text: str) -> None:
        with notes.open("a", encoding="utf-8") as file:
            file.write(text + "\n")

    waiting = [
        PostWords(post_file.clip_from_transcript(
            source.name, str(candidate["start_timestamp"]), str(candidate["end_timestamp"]),
            transcript,
        ))
        for candidate in candidates
    ]

    def write_all() -> None:
        for words in waiting:
            try:
                say(f"{words.clip.start} to {words.clip.end}")
                words.better.set_result(post_file.make(words.clip, say))
            except Exception as exc:  # noqa: BLE001
                words.better.set_exception(exc)

    # A daemon, so a slow AI can't keep a finished batch from ending.
    threading.Thread(target=write_all, daemon=True).start()
    return waiting


def finish_post_words(waiting: list[PostWords]) -> None:
    """At the end of the batch: the last ones get a moment more, once."""
    until = time.monotonic() + POST_WORDS_WAIT_SECONDS
    for words in waiting:
        if words.video is not None:
            words.save(words.video, max(0.0, until - time.monotonic()))


# ---------------------------------------------------------------------
# Batch summary
# ---------------------------------------------------------------------

def write_batch_summary(
    out_dir: Path,
    run_dir: Path,
    args: argparse.Namespace,
    source: Path,
    transcript: Path,
    profile_path: Path,
    profile: dict[str, Any],
    phash: str,
    results: list[dict[str, Any]],
    wall_clock_seconds: float,
) -> Path:
    succeeded = [r for r in results if r["status"] == "success"]
    summary = {
        "generated_at_utc": datetime.now(timezone.utc).isoformat(),
        "source_video": str(source),
        "transcript": str(transcript),
        "profile_path": str(profile_path),
        "profile": profile,
        "profile_hash": phash,
        "max_clips": args.max_clips,
        "out_dir": str(out_dir),
        "wall_clock_seconds": round(wall_clock_seconds, 1),
        "total_clips": len(results),
        "succeeded": len(succeeded),
        "failed": len(results) - len(succeeded),
        "clips": results,
    }
    path = run_dir / "batch.json"
    write_json(path, summary)
    return path


def write_contact_sheet(run_dir: Path) -> Path | None:
    """Emoji contact sheet for this batch, in run_dir. Best effort: it is a
    review aid, so any failure is logged and never fails the batch."""
    try:
        import emoji_contact_sheet
        from emoji_overlay import load_emoji_blocklist

        usage, unresolved = emoji_contact_sheet.collect_usage(run_dir)
        sheet = run_dir / "emoji_contact_sheet.html"
        sheet.write_text(
            emoji_contact_sheet.render_sheet_html(
                usage, unresolved, run_dir.parent.name, load_emoji_blocklist()
            ),
            encoding="utf-8",
        )
        return sheet
    except Exception as exc:  # noqa: BLE001 - never fail a finished batch over this
        log(f"Contact sheet skipped: {exc}")
        return None


# ---------------------------------------------------------------------
# Entry point
# ---------------------------------------------------------------------

def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)

    source = resolve_existing_path(args.source, "--source")
    transcript = resolve_existing_path(args.transcript, "--transcript")

    profile_path = Path(args.profile)
    if not profile_path.is_absolute():
        profile_path = ROOT / profile_path
    profile = load_profile(profile_path)
    phash = profile_hash(profile)

    out_dir = resolve_out_dir(args.out_dir, source)
    run_dir = out_dir / RUN_SUBDIR
    run_dir.mkdir(parents=True, exist_ok=True)

    log("=== ShortsFactory Phase A batch ===")
    log(f"Source: {source}")
    log(f"Transcript: {transcript}")
    log(f"Profile: {profile_path} ({phash})")
    log(f"Output directory: {out_dir}")
    log()

    # Round 3, item 6: analyze.py's persistent-emoji pass reads render_
    # settings.json for persistent_emoji.mode and the emoji blocklist, so
    # the profile has to reach disk before clip discovery runs, not just
    # before each clip's render. No source/selection yet -- this clip
    # discovery pass covers the whole episode, not one clip's slice.
    apply_profile(profile)

    log("Running clip discovery...")
    analyze_log = run_dir / "analyze.log"
    returncode = run_analyze(source, transcript, args.max_clips, analyze_log)
    if returncode != 0:
        log("Finding clips didn't work:")
        for line in last_lines(analyze_log):
            log(f"  {line}")
        raise SystemExit(f"Everything it said is in {analyze_log}")

    candidates = load_candidates(args.max_clips)
    if not candidates:
        raise SystemExit("Clip discovery returned zero usable candidate clips.")

    log(
        f"{len(candidates)} candidate clip(s) ranked; rendering sequentially, "
        "one at a time."
    )
    log()

    used_slugs: set[str] = set()
    results: list[dict[str, Any]] = []
    batch_start = time.monotonic()
    quality = transcript_quality(transcript)

    try:
        words = start_post_words(candidates, source, transcript, run_dir)
    except Exception as exc:  # noqa: BLE001  the videos matter more
        log(f"  No titles and descriptions this time: {exc!r}")
        words = []

    for index, candidate in enumerate(candidates, start=1):
        results.append(
            render_one_clip(
                index,
                len(candidates),
                candidate,
                source,
                out_dir,
                run_dir,
                profile,
                phash,
                used_slugs,
                quality=quality,
                words=words[index - 1] if words else None,
            )
        )
    finish_post_words(words)

    wall_clock = time.monotonic() - batch_start
    summary_path = write_batch_summary(
        out_dir, run_dir, args, source, transcript, profile_path, profile, phash, results,
        wall_clock,
    )
    write_contact_sheet(run_dir)

    succeeded = sum(1 for r in results if r["status"] == "success")
    log()
    log(f"Batch complete: {succeeded}/{len(results)} clip(s) rendered in {wall_clock / 60:.1f} min.")
    log(f"Summary: {summary_path}")

    return 0 if succeeded else 1


if __name__ == "__main__":
    sys.exit(main())
