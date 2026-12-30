"""Spots the steps an export had to leave out, so the window can say so.

An effect that fails doesn't stop the video from being made. Without this, the
only sign was a line in the log.
"""

from __future__ import annotations

_SIGNS = (
    ("Motion + visual FX FFmpeg pass failed", "camera movement and effects"),
    ("Motion/FX pass returned exit code", "camera movement and effects"),
    ("Temporal edit FFmpeg pass failed", "freezes and speed changes"),
    ("Continuing without temporal editing", "freezes and speed changes"),
    ("Semantic AI is unavailable", "cuts to repeated words"),
)


def left_out(log_text: str) -> str:
    """What is missing from the video, in plain words, or an empty string."""
    missing = dict.fromkeys(words for sign, words in _SIGNS if sign in log_text)
    return " or ".join(missing)
