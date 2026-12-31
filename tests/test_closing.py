"""Closing the app stops the video it was making, FFmpeg included."""

from __future__ import annotations

import sys
import time

import pytest
from PySide6.QtWidgets import QApplication

import batch_launcher
from test_post_words import folders, window  # noqa: F401

STARTS_ANOTHER = """
import subprocess, sys, time
child = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"])
print(child.pid, flush=True)
time.sleep(60)
"""


@pytest.mark.skipif(not sys.platform.startswith("win"), reason="uses Windows' own tools")
def test_nothing_is_left_running(window):  # noqa: F811
    job = window.render_process
    job.readyReadStandardOutput.disconnect()
    job.start(sys.executable, ["-c", STARTS_ANOTHER])
    said, until = b"", time.monotonic() + 15
    while not said.strip() and time.monotonic() < until:
        QApplication.processEvents()
        job.waitForReadyRead(50)
        said += bytes(job.readAllStandardOutput())
    child = int(said)
    try:
        assert _alive(child)
        window.close()
        assert not _alive(child)
        assert job.state() == job.ProcessState.NotRunning
    finally:
        batch_launcher.kill_process_tree(child)


def _alive(pid: int) -> bool:
    import subprocess

    found = subprocess.run(
        ["tasklist", "/FI", f"PID eq {pid}", "/NH"], capture_output=True, text=True
    )
    return str(pid) in found.stdout
