"""The picture is sped up while captions are added, the sound at the very end.
They have to come out the same length, at any speed."""

import subprocess
import sys

import pytest

import emoji_overlay
import render


def length(path, stream):
    answer = subprocess.run(
        ["ffprobe", "-v", "error", "-select_streams", stream, "-show_entries",
         "stream=duration", "-of", "csv=p=0", str(path)],
        check=True, capture_output=True, text=True,
    )
    return float(answer.stdout.strip())


@pytest.mark.parametrize("speed", [1.0, 1.65])
def test_picture_and_sound_end_together(tmp_path, monkeypatch, speed):
    tight, final, captions = (tmp_path / name for name in ("tight.mp4", "final.mp4", "captions.ass"))
    subprocess.run(
        ["ffmpeg", "-y", "-f", "lavfi", "-i", "color=c=blue:s=64x64:d=6:r=30",
         "-f", "lavfi", "-i", "sine=d=6", str(tight)],
        check=True, capture_output=True,
    )
    captions.write_text("[Script Info]\nScriptType: v4.00+\n", encoding="utf-8")
    monkeypatch.setattr(emoji_overlay, "load_render_settings", lambda: {"emoji_enabled": False})
    monkeypatch.setattr(
        sys, "argv",
        ["emoji_overlay.py", "--input", str(tight), "--output", str(final),
         "--captions", str(captions), "--speed", str(speed)],
    )
    monkeypatch.setattr(render, "CAPTION_OUTPUT_PATH", final)

    assert emoji_overlay.main() == 0
    assert length(final, "a:0") == pytest.approx(6.0, abs=0.1)  # sound effects go in here
    render.apply_standard_video_speed(speed)

    assert length(final, "v:0") == pytest.approx(6.0 / speed, abs=0.1)
    assert length(final, "a:0") == pytest.approx(6.0 / speed, abs=0.1)
