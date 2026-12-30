"""A video that is missing something says so, and only our own FFmpeg is stopped."""

from __future__ import annotations

import subprocess
import sys

import pytest

import batch_launcher as launcher
from render_problems import left_out


def test_a_failed_step_is_named_in_plain_words():
    said = "x\nWARNING: Motion + visual FX FFmpeg pass failed with exit code 1. Continuing\n"
    assert left_out(said) == "camera movement and effects"
    both = said + "Motion/FX pass returned exit code 1\nWARNING: Semantic AI is unavailable for this render."
    assert left_out(both) == "camera movement and effects or cuts to repeated words"
    assert left_out("Motion + visual FX applied.") == ""


def test_every_sign_is_really_printed_by_a_step():
    """If a step's wording changes, the window would go quiet again."""
    from pathlib import Path

    import render_problems

    app = Path(render_problems.__file__).parent
    code = " ".join(path.read_text(encoding="utf-8") for path in app.glob("*.py")
                    if path.name != "render_problems.py")
    code = code.replace('"\n                f"', "").replace('"\n                "', "")
    for sign, _words in render_problems._SIGNS:
        assert sign in code, sign


@pytest.mark.skipif(sys.platform != "win32", reason="Windows processes")
def test_stopping_a_batch_leaves_other_programs_alone(tmp_path):
    wait = "import time; time.sleep(60)"
    ours = subprocess.Popen([sys.executable, "-c", wait, str(tmp_path / "Ünser" / "clip.mp4")])
    theirs = subprocess.Popen([sys.executable, "-c", wait, "C:/recordings/game.mp4"])
    try:
        found = launcher.pids_mentioning({ours.pid, theirs.pid}, [tmp_path / "Ünser"])
        assert found == {ours.pid}
    finally:
        ours.kill()
        theirs.kill()


def test_the_window_says_what_the_video_is_missing():
    from PySide6.QtWidgets import QApplication

    from gui_app.main_window import ShortsFactoryWindow

    app = QApplication.instance() or QApplication([])
    window = ShortsFactoryWindow()
    try:
        window.start_render_progress(20, False, False)
        window.render_said += "WARNING: Motion + visual FX FFmpeg pass failed with exit code 1."
        window.finish_render_progress(True)
        assert "Made without camera movement" in window.render_progress_time_label.text()
        window.start_render_progress(20, False, False)
        window.finish_render_progress(True)
        assert "It took" in window.render_progress_time_label.text()
    finally:
        window.close()
        app.processEvents()
