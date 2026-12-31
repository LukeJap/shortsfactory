"""
STEP 3: finds dead air and long pauses in the transcript and writes them to
output/edit_plan.json. apply_smart_edit.py (STEP 5) adds the repeated-word and
hand-made cuts and makes the tightened video.
"""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

from safe_io import read_json_required as load_json
from pipeline_paths import WORK_DIR

try:
    from .visual_emphasis import (
        auto_cut_profile,
        coerce_auto_cut_aggression,
        load_render_settings,
        normalize_energy,
    )
except ImportError:
    from visual_emphasis import (
        auto_cut_profile,
        coerce_auto_cut_aggression,
        load_render_settings,
        normalize_energy,
    )

try:
    from .pipeline_paths import EDIT_PLAN_PATH, SUBTITLES_PATH
except ImportError:
    from pipeline_paths import EDIT_PLAN_PATH, SUBTITLES_PATH

try:
    from .apply_smart_edit import apply_automatic_cut_safety, extract_pause_cuts
except ImportError:
    from apply_smart_edit import apply_automatic_cut_safety, extract_pause_cuts


ROOT = Path(__file__).resolve().parent.parent

INPUT_VIDEO = WORK_DIR / "rendered" / "short1_base.mp4"
# ============================================================
# SETTINGS
# ============================================================

# Defaults preserve backwards compatibility for direct function calls.
# Normal renders override these from the selected Edit Style profile.
DEFAULT_MIN_GAP_TO_EDIT = 1.15
DEFAULT_KEEP_GAP_SECONDS = 0.42

# Never create a tiny retained video segment.
MIN_KEEP_SEGMENT = 0.15


def get_video_duration(path: Path) -> float:
    command = [
        "ffprobe",
        "-v",
        "error",
        "-show_entries",
        "format=duration",
        "-of",
        "default=noprint_wrappers=1:nokey=1",
        str(path),
    ]

    result = subprocess.run(
        command,
        cwd=ROOT,
        capture_output=True,
        text=True,
    )

    if result.returncode != 0:
        raise RuntimeError(
            "Could not determine video duration."
        )

    return float(result.stdout.strip())


def detect_pause_cuts(
    words: list[dict],
    *,
    min_gap_to_edit: float = DEFAULT_MIN_GAP_TO_EDIT,
    keep_gap_seconds: float = DEFAULT_KEEP_GAP_SECONDS,
) -> list[dict]:

    cuts = []

    if len(words) < 2:
        return cuts

    for index in range(len(words) - 1):

        current_word = words[index]
        next_word = words[index + 1]

        current_end = float(
            current_word.get("end", 0)
        )

        next_start = float(
            next_word.get("start", 0)
        )

        gap = next_start - current_end

        if gap < min_gap_to_edit:
            continue

        # Leave natural breathing room around the cut instead of
        # snapping directly from one spoken word to the next.
        remove_start = (
            current_end
            + keep_gap_seconds / 2
        )

        remove_end = (
            next_start
            - keep_gap_seconds / 2
        )

        if remove_end <= remove_start:
            continue

        cuts.append(
            {
                "start": round(remove_start, 3),
                "end": round(remove_end, 3),
                "duration": round(
                    remove_end - remove_start,
                    3,
                ),
                "reason": "long_pause",
                "previous_word": str(
                    current_word.get("word", "")
                ),
                "next_word": str(
                    next_word.get("word", "")
                ),
                "original_gap": round(gap, 3),
            }
        )

    return cuts


def cuts_to_keep_ranges(
    cuts: list[dict],
    duration: float,
) -> list[tuple[float, float]]:

    if not cuts:
        return [(0.0, duration)]

    keep_ranges = []

    cursor = 0.0

    for cut in cuts:

        cut_start = float(cut["start"])
        cut_end = float(cut["end"])

        if cut_start - cursor >= MIN_KEEP_SEGMENT:

            keep_ranges.append(
                (
                    round(cursor, 3),
                    round(cut_start, 3),
                )
            )

        cursor = max(cursor, cut_end)

    if duration - cursor >= MIN_KEEP_SEGMENT:

        keep_ranges.append(
            (
                round(cursor, 3),
                round(duration, 3),
            )
        )

    return keep_ranges


def main() -> int:

    print()
    print("========================================")
    print("        ShortsFactory Smart Edit")
    print("========================================")
    print()

    if not INPUT_VIDEO.exists():
        print(
            f"ERROR: Input video missing: "
            f"{INPUT_VIDEO}"
        )
        return 1

    data = load_json(SUBTITLES_PATH)

    words = data.get("words", [])

    if not isinstance(words, list):
        words = []

    if not words:
        print(
            "No word timestamps found; skipping pause-cut analysis "
            "and preserving the full selected clip."
        )

    settings = load_render_settings()
    energy = normalize_energy(
        settings.get(
            "edit_energy",
            "PUNCHY",
        )
    )
    aggression = coerce_auto_cut_aggression(settings.get("auto_cut_aggression"))
    profile = auto_cut_profile(aggression)

    min_gap_to_edit = float(
        profile.get(
            "auto_cut_min_gap",
            DEFAULT_MIN_GAP_TO_EDIT,
        )
    )
    keep_gap_seconds = float(
        profile.get(
            "auto_cut_keep_gap",
            DEFAULT_KEEP_GAP_SECONDS,
        )
    )

    duration = get_video_duration(
        INPUT_VIDEO
    )

    print(
        f"Edit style: {energy}"
    )
    print(f"AutoCut aggression: {aggression}")
    print(
        "Pause rule: edit gaps >= "
        f"{min_gap_to_edit:.2f}s and retain "
        f"{keep_gap_seconds:.2f}s of breathing room"
    )
    print()

    cuts = (
        []
        if aggression <= 0
        else detect_pause_cuts(
            words,
            min_gap_to_edit=min_gap_to_edit,
            keep_gap_seconds=keep_gap_seconds,
        )
    )

    # Apply the same natural pacing guard STEP 5 (apply_smart_edit.py)
    # will apply. No semantic cuts exist yet
    # at this point in the pipeline, so this only ever trims pause cuts
    # for spacing/removal-budget reasons, the same as STEP 5 will when it
    # has no approved semantic/manual cuts to merge in either.
    guarded_pause_cuts, _, pacing_warning = apply_automatic_cut_safety(
        extract_pause_cuts({"cuts": cuts}),
        [],
        duration,
        profile=profile,
        energy=energy,
    )
    kept_ranges = {
        (round(float(cut["start"]), 3), round(float(cut["end"]), 3))
        for cut in guarded_pause_cuts
    }
    cuts = [
        cut
        for cut in cuts
        if (round(float(cut["start"]), 3), round(float(cut["end"]), 3)) in kept_ranges
    ]

    if pacing_warning:
        print(pacing_warning)
        print()

    keep_ranges = cuts_to_keep_ranges(
        cuts,
        duration,
    )

    removed_seconds = sum(
        float(cut["duration"])
        for cut in cuts
    )

    estimated_duration = (
        duration - removed_seconds
    )

    edit_plan = {
        "mode": "light",
        "edit_energy": energy,
        "auto_cut_aggression": aggression,
        "pause_settings": {
            "minimum_gap_seconds": round(
                min_gap_to_edit,
                3,
            ),
            "retained_gap_seconds": round(
                keep_gap_seconds,
                3,
            ),
        },
        "original_duration_seconds": round(
            duration,
            3,
        ),
        "estimated_final_duration_seconds": round(
            estimated_duration,
            3,
        ),
        "removed_seconds": round(
            removed_seconds,
            3,
        ),
        "cut_count": len(cuts),
        "cuts": cuts,
        "keep_ranges": [
            {
                "start": start,
                "end": end,
                "duration": round(
                    end - start,
                    3,
                ),
            }
            for start, end in keep_ranges
        ],
    }

    with EDIT_PLAN_PATH.open(
        "w",
        encoding="utf-8",
    ) as f:

        json.dump(
            edit_plan,
            f,
            indent=2,
            ensure_ascii=False,
        )

    print(
        f"Original duration: "
        f"{duration:.2f}s"
    )

    print(
        f"Long pauses found: "
        f"{len(cuts)}"
    )

    print(
        f"Time removed: "
        f"{removed_seconds:.2f}s"
    )

    print(
        f"Estimated result: "
        f"{estimated_duration:.2f}s"
    )

    print(
        f"Edit plan: "
        f"{EDIT_PLAN_PATH}"
    )

    print("Done.")

    return 0


if __name__ == "__main__":
    sys.exit(main())
