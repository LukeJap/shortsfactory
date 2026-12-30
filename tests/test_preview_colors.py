"""The preview's colors must be the export's colors."""

import shutil
import subprocess

import numpy as np
import pytest

from base_video_polish import PRODUCTION_POLISH_PRESET, polish_filters
from preview_colors import grade


def _picture() -> np.ndarray:
    """Smooth patches of everyday colors, 128 by 128."""
    across, down = np.meshgrid(np.linspace(0, 1, 128), np.linspace(0, 1, 128))
    red = 40 + 175 * across
    green = 40 + 175 * down
    blue = 40 + 175 * (1 - across) * (0.4 + 0.6 * down)
    alpha = np.full_like(red, 255)
    return np.stack([red, green, blue, alpha], axis=-1).astype(np.uint8)


def _through_ffmpeg(picture: np.ndarray, intensity: float) -> np.ndarray:
    filters = [
        part for part in polish_filters(PRODUCTION_POLISH_PRESET, intensity)
        if not part.startswith("unsharp")
    ]
    chain = ",".join(
        ["scale=out_color_matrix=bt709:out_range=tv", "format=yuv444p",
         "setparams=colorspace=bt709:range=tv", *filters,
         "scale=in_color_matrix=bt709", "format=rgba"]
    )
    size = f"{picture.shape[1]}x{picture.shape[0]}"
    done = subprocess.run(
        ["ffmpeg", "-v", "error", "-f", "rawvideo", "-pix_fmt", "rgba", "-s", size, "-i", "-",
         "-vf", chain, "-f", "rawvideo", "-"],
        input=picture.tobytes(), capture_output=True, check=True,
    )
    return np.frombuffer(done.stdout, np.uint8).reshape(picture.shape)


@pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="needs FFmpeg")
@pytest.mark.parametrize("intensity", [0.5, 1.0, 1.8])
def test_the_preview_shows_the_colors_the_export_makes(intensity):
    picture = _picture()
    made = _through_ffmpeg(picture, intensity).astype(int)[..., :3]
    shown = grade(picture, intensity).astype(int)

    assert np.abs(shown[..., :3] - made).mean() < 3
    assert (shown[..., 3] == 255).all()
    # And the look really does something, so the check above means something.
    assert np.abs(picture.astype(int)[..., :3] - made).mean() > 5
