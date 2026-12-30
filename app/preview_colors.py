"""The export's color look, quick enough for every frame of the live preview.

The export grades with FFmpeg (base_video_polish.polish_filters: eq, then
colorbalance). This works out what those two filters do to 262,144 colors once,
then only looks colors up. tests/test_preview_colors.py checks it against the
real FFmpeg, so a change to the filters that isn't copied here fails there.
"""

from __future__ import annotations

from functools import lru_cache

import cv2
import numpy as np

from base_video_polish import PRODUCTION_POLISH_PRESET, polish_filter_values

_LUMA = np.array([0.2126, 0.7152, 0.0722], dtype=np.float32)  # BT.709, like HD video


def graded(colors: np.ndarray, intensity: float) -> np.ndarray:
    """RGB from 0 to 1 in, what the export makes of them out."""
    look = polish_filter_values(PRODUCTION_POLISH_PRESET, intensity)

    # eq: contrast, brightness and gamma change the light, saturation the color.
    # It works on video levels, where black is 16 and white is 235.
    light = colors @ _LUMA
    video = (16 + 219 * light) / 255
    video = np.clip((video - 0.5) * look["contrast"] + 0.5 + look["brightness"], 0, 1)
    video **= 1 / look["gamma"]
    new_light = (video * 255 - 16) / 219
    result = np.clip(
        new_light[..., None] + look["saturation"] * (colors - light[..., None]), 0, 1
    )

    # colorbalance: warmer, half as strong in the brightest parts.
    level = result.max(axis=-1) + result.min(axis=-1)

    def ramp(value):
        return np.clip(value * 4 + 0.5, 0, 1)

    warmer = look["warmth"] * 0.7 * (
        ramp(0.333 - level)
        + ramp(level - 0.333) * ramp(1 - level - 0.333)
        + 0.5 * ramp(level + 0.333 - 1)
    )
    result[..., 0] += warmer
    result[..., 2] -= warmer
    return np.clip(result, 0, 1)


@lru_cache(maxsize=4)
def _table(intensity: float) -> np.ndarray:
    steps = np.arange(0, 256, 4, dtype=np.float32) / 255
    blue, green, red = np.meshgrid(steps, steps, steps, indexing="ij")
    colors = graded(np.stack([red, green, blue], axis=-1), intensity)
    # Alpha 252, because grade() adds the last two bits of every channel back.
    table = np.full((64**3, 4), 252, dtype=np.uint8)
    table[:, :3] = np.round(colors.reshape(-1, 3) * 255)
    return table.view(np.uint32).ravel()


def grade(pixels: np.ndarray, intensity: float) -> np.ndarray:
    """Grade an RGBA picture (rows, columns, 4). Returns a new one."""
    whole = np.ascontiguousarray(pixels).view(np.uint32)[..., 0]
    place = ((whole >> 2) & 0x3F) | ((whole >> 4) & 0xFC0) | ((whole >> 6) & 0x3F000)
    looked_up = np.take(_table(round(intensity, 2)), place).view(np.uint8)
    # The table has every fourth shade; the leftover keeps soft gradients smooth.
    return cv2.add(looked_up.reshape(pixels.shape), pixels & 3)
