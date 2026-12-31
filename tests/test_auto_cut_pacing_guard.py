"""
STEP 3 (auto_cut.py) limits its pause cuts the same way STEP 5
(apply_smart_edit.py) does, so the plan it writes is the plan that gets used.
"""

from __future__ import annotations

import json
import subprocess
from pathlib import Path

import auto_cut
import apply_smart_edit


def _make_source_video(path: Path, duration: float = 10.0) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    subprocess.run(
        [
            "ffmpeg", "-y",
            "-f", "lavfi", "-i", f"color=c=blue:s=64x64:d={duration}",
            "-f", "lavfi", "-i", "anullsrc=r=8000:cl=mono",
            "-t", str(duration),
            "-c:v", "libx264", "-preset", "veryfast", "-crf", "30",
            "-c:a", "aac",
            str(path),
        ],
        check=True,
        capture_output=True,
    )


def _words_with_frequent_gaps() -> list[dict]:
    # 8 words, ~1.0s gaps between each -- well over MAXIMUM's
    # auto_cut_min_gap (0.9s), and with min_spacing=0.9s/max_removal_
    # ratio=0.35 on a 10s clip, this reliably triggers BOTH the crowding
    # rejection and the removal-budget rejection (mirroring the real
    # render log this fix was based on: "Skipped 2 crowded cuts and 1
    # cuts over the removal budget").
    words = []
    t = 0.0
    for i in range(8):
        words.append({"word": f"w{i}", "start": round(t, 3), "end": round(t + 0.3, 3)})
        t += 1.3
    return words


def test_auto_cut_applies_same_pacing_guard_as_apply_smart_edit(tmp_path, monkeypatch):
    input_video = tmp_path / "short1_base.mp4"
    edit_plan_path = tmp_path / "edit_plan.json"
    subtitles_path = tmp_path / "subtitles.json"

    _make_source_video(input_video, duration=10.0)
    subtitles_path.write_text(
        json.dumps({"words": _words_with_frequent_gaps()}), encoding="utf-8"
    )

    monkeypatch.setattr(auto_cut, "INPUT_VIDEO", input_video)
    monkeypatch.setattr(auto_cut, "EDIT_PLAN_PATH", edit_plan_path)
    monkeypatch.setattr(auto_cut, "SUBTITLES_PATH", subtitles_path)
    # auto_cut_aggression=75 is the direct successor to the old MAXIMUM
    # energy preset (see visual_emphasis.AUTO_CUT_AGGRESSION_BY_ENERGY) --
    # supplied explicitly here since this monkeypatch bypasses the real
    # load_render_settings()'s legacy edit_energy->aggression migration.
    monkeypatch.setattr(
        auto_cut,
        "load_render_settings",
        lambda: {"edit_energy": "MAXIMUM", "auto_cut_aggression": 75},
    )

    exit_code = auto_cut.main()
    assert exit_code == 0

    edit_plan = json.loads(edit_plan_path.read_text(encoding="utf-8"))
    written_keep_ranges = [
        (item["start"], item["end"]) for item in edit_plan["keep_ranges"]
    ]

    # Independently recompute what the pacing guard should have produced,
    # using the exact same functions apply_smart_edit.py (STEP 5) itself
    # calls -- this is the actual convergence this fix guarantees. Use the
    # real aggression-interpolated profile (not the bare energy_profile()
    # base table) so this matches what both auto_cut.main() and STEP 5's
    # own load_and_merge_cuts() actually compute now.
    duration = auto_cut.get_video_duration(input_video)
    profile = apply_smart_edit.auto_cut_profile(75)
    raw_cuts = auto_cut.detect_pause_cuts(
        _words_with_frequent_gaps(),
        min_gap_to_edit=profile["auto_cut_min_gap"],
        keep_gap_seconds=profile["auto_cut_keep_gap"],
    )
    assert len(raw_cuts) >= 5, "test fixture should produce several raw pause cuts"

    guarded_pause_cuts, _, warning = apply_smart_edit.apply_automatic_cut_safety(
        apply_smart_edit.extract_pause_cuts({"cuts": raw_cuts}),
        [],
        duration,
        profile=profile,
        energy="MAXIMUM",
    )
    assert warning is not None, "test fixture should actually trigger the pacing guard"
    assert len(guarded_pause_cuts) < len(raw_cuts), (
        "the guard should have rejected at least one cut -- otherwise this "
        "test isn't exercising the fix"
    )

    expected_keep_ranges = auto_cut.cuts_to_keep_ranges(
        [
            cut
            for cut in raw_cuts
            if (round(cut["start"], 3), round(cut["end"], 3))
            in {(round(g["start"], 3), round(g["end"], 3)) for g in guarded_pause_cuts}
        ],
        duration,
    )

    assert written_keep_ranges == expected_keep_ranges
