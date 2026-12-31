"""STEP 5 makes the tightened video, with real FFmpeg on a tiny clip."""

import json
import subprocess

import pytest

import apply_smart_edit as step


@pytest.fixture
def clip(tmp_path, monkeypatch):
    base = tmp_path / "short1_base.mp4"
    subprocess.run(
        ["ffmpeg", "-y", "-f", "lavfi", "-i", "color=c=blue:s=64x64:d=10",
         "-f", "lavfi", "-i", "anullsrc=r=8000:cl=mono", "-t", "10", str(base)],
        check=True, capture_output=True,
    )
    for name in ("COMBINED_PLAN", "PAUSE_PLAN", "MANUAL_PLAN", "SEMANTIC_PLAN"):
        monkeypatch.setattr(step, name, tmp_path / f"{name}.json")
    monkeypatch.setattr(step, "BASE_VIDEO", base)
    monkeypatch.setattr(step, "TIGHT_VIDEO", tmp_path / "short1_tight.mp4")
    monkeypatch.setattr(
        step, "load_render_settings", lambda: {"edit_energy": "MAXIMUM", "auto_cut_aggression": 75}
    )
    return tmp_path


def test_pauses_are_cut_out_of_the_video(clip):
    step.PAUSE_PLAN.write_text(
        json.dumps({"cuts": [{"start": 4.0, "end": 6.0, "duration": 2.0}]}), encoding="utf-8"
    )

    assert step.main() == 0

    assert step.ffprobe_duration(step.TIGHT_VIDEO) == pytest.approx(8.0, abs=0.2)


def test_with_nothing_to_cut_last_time_s_video_is_replaced(clip):
    step.TIGHT_VIDEO.write_bytes(b"another clip")

    assert step.main() == 0

    assert step.TIGHT_VIDEO.read_bytes() == step.BASE_VIDEO.read_bytes()
