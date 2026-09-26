"""Round 7, item 5: BatchClipsRunner against a fake batch process.

Real QProcess, real child/grandchild processes, real taskkill. The fake stands
in for tools/batch_shorts.py: it prints the runner's log lines, clobbers the
pinned plan files the way a render does, and spawns a grandchild (the "ffmpeg").
"""
import json
import os
import sys
import textwrap
import time
from pathlib import Path

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QEventLoop, QTimer  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

import batch_launcher as launcher  # noqa: E402
from gui_app.mixins.batch_clips import BatchClipsRunner  # noqa: E402

FAKE_BATCH = textwrap.dedent(
    """
    import subprocess, sys, time, pathlib, os
    mode, plan_dir, pid_file = sys.argv[1], pathlib.Path(sys.argv[2]), pathlib.Path(sys.argv[3])
    print("Running clip discovery...", flush=True)
    print("2 candidate clip(s) ranked; rendering sequentially, one at a time.", flush=True)
    print('[1/2] rendering 00:00:01.000 -> 00:00:31.000 "First Clip"', flush=True)
    # A render rewrites the pinned plan files and starts a child.
    (plan_dir / "editor_asset_plan.json").write_text('{"batch": "half-writ', encoding="utf-8")
    (plan_dir / "sfx_plan.json").write_text("{}", encoding="utf-8")
    child = subprocess.Popen([sys.executable, "-c",
        "import os,time,pathlib,sys; pathlib.Path(sys.argv[1]).write_text(str(os.getpid())); time.sleep(120)",
        str(pid_file)])
    if mode == "quick":
        deadline = time.time() + 20
        while not pid_file.exists() and time.time() < deadline:
            time.sleep(0.05)
        child.kill()
        print("  OK (1s) -> 01_first-clip.mp4", flush=True)
        print('[2/2] rendering 00:01:00.000 -> 00:01:30.000 "Second Clip"', flush=True)
        print("  OK (1s) -> 02_second-clip.mp4", flush=True)
        print("Batch complete: 2/2 clip(s) rendered in 0.1 min.", flush=True)
        sys.exit(0)
    time.sleep(120)   # mode == "hang": wait to be cancelled mid-render
    """
)


@pytest.fixture(scope="module")
def qapp():
    return QApplication.instance() or QApplication([])


def _wait(qapp, condition, timeout=30.0):
    loop = QEventLoop()
    deadline = time.monotonic() + timeout
    poll = QTimer()
    poll.setInterval(50)

    def check():
        if condition() or time.monotonic() > deadline:
            loop.quit()

    poll.timeout.connect(check)
    poll.start()
    loop.exec()
    poll.stop()
    return condition()


class Harness:
    def __init__(self, tmp_path, mode):
        self.output = tmp_path / "output"
        self.output.mkdir(exist_ok=True)
        (self.output / "editor_asset_plan.json").write_text(
            '{"user": "moved emoji"}', encoding="utf-8"
        )
        (self.output / "render_settings.json").write_text('{"mine": 1}', encoding="utf-8")
        self.pid_file = tmp_path / f"grandchild_{mode}.pid"
        self.script = tmp_path / "fake_batch.py"
        self.script.write_text(FAKE_BATCH, encoding="utf-8")
        self.out_dir = tmp_path / f"batch_{mode}"
        self.lines: list[str] = []
        self.results: list[dict] = []
        self.mode = mode

    def build(self, *_args):
        return [sys.executable, str(self.script), self.mode, str(self.output), str(self.pid_file)]

    def runner(self, qapp):
        runner = BatchClipsRunner(None, None, self.output, self.build)
        runner.output.connect(self.lines.append)
        runner.finished_run.connect(self.results.append)
        return runner

    def plan(self):
        return (self.output / "editor_asset_plan.json").read_text(encoding="utf-8")


def test_completed_run_streams_progress_and_restores_the_editor_state(qapp, tmp_path):
    harness = Harness(tmp_path, "quick")
    runner = harness.runner(qapp)
    progress = []
    runner.progress.connect(progress.append)

    assert runner.start(Path("ep.mp4"), Path("t.json"), 2, harness.out_dir)
    assert _wait(qapp, lambda: bool(harness.results))

    result = harness.results[0]
    assert result["status"] == "completed"
    assert (result["ok"], result["failed"], result["total"]) == (2, 0, 2)
    assert any("Second Clip" in p.label for p in progress)
    assert "Batch complete" in harness.lines[-1]
    # The batch clobbered the plan and added a file; both undone.
    assert json.loads(harness.plan()) == {"user": "moved emoji"}
    assert not (harness.output / "sfx_plan.json").exists()
    assert not (harness.out_dir / "_run" / "state_backup").exists()


def test_cancel_mid_render_kills_the_tree_restores_state_and_a_second_run_works(qapp, tmp_path):
    harness = Harness(tmp_path, "hang")
    runner = harness.runner(qapp)

    assert runner.start(Path("ep.mp4"), Path("t.json"), 2, harness.out_dir)
    assert _wait(qapp, lambda: harness.pid_file.exists() and any("[1/2]" in l for l in harness.lines))
    grandchild = int(harness.pid_file.read_text())
    assert grandchild in launcher.running_pids("python.exe")
    # Mid-render: the plan really is half-written right now.
    assert "half-writ" in harness.plan()

    runner.cancel()
    assert _wait(qapp, lambda: bool(harness.results))

    result = harness.results[0]
    assert result["status"] == "cancelled"
    assert not runner.is_running()
    time.sleep(0.5)
    assert grandchild not in launcher.running_pids("python.exe")  # no orphan
    assert json.loads(harness.plan()) == {"user": "moved emoji"}  # no partial plan
    assert (harness.output / "render_settings.json").read_text(encoding="utf-8") == '{"mine": 1}'
    assert not (harness.output / "sfx_plan.json").exists()
    assert not (harness.out_dir / "_run" / "state_backup").exists()

    # An immediately-following batch behaves like a first one.
    second = Harness(tmp_path, "quick")
    second.output = harness.output
    second.out_dir = tmp_path / "batch_second"
    second.pid_file = tmp_path / "grandchild_second.pid"
    runner2 = second.runner(qapp)
    assert runner2.start(Path("ep.mp4"), Path("t.json"), 2, second.out_dir)
    assert _wait(qapp, lambda: bool(second.results))
    assert second.results[0]["status"] == "completed"
    assert json.loads(second.plan()) == {"user": "moved emoji"}


def test_a_second_start_while_running_is_refused(qapp, tmp_path):
    harness = Harness(tmp_path, "hang")
    runner = harness.runner(qapp)
    assert runner.start(Path("ep.mp4"), Path("t.json"), 2, harness.out_dir)
    try:
        assert _wait(qapp, lambda: runner.is_running() and bool(harness.lines))
        assert runner.start(Path("ep.mp4"), Path("t.json"), 2, tmp_path / "other") is False
    finally:
        runner.cancel()
        _wait(qapp, lambda: bool(harness.results))
