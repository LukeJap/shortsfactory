"""Round 7, item 5: the pure helpers behind the Make Clips button, plus the Qt
runner driven by a fake batch process (real process tree, real kill)."""
import json
import os
import subprocess
import sys
import textwrap
import time
from datetime import datetime
from pathlib import Path

import pytest

import batch_launcher as launcher


# ---- command / folders ------------------------------------------------------

def test_command_wraps_the_existing_runner_with_the_signature_profile():
    command = launcher.build_command(
        "python", Path("in/ep.mp4"), Path("cache/t.json"), 10, Path("batches/x")
    )

    assert command[:2] == ["python", str(launcher.BATCH_SCRIPT)]
    assert command[command.index("--profile") + 1] == str(launcher.BATCH_PROFILE)
    assert launcher.BATCH_PROFILE.name == "signature.json"
    assert command[command.index("--max-clips") + 1] == "10"
    assert command[command.index("--out-dir") + 1] == str(Path("batches/x"))
    assert launcher.BATCH_SCRIPT.exists() and launcher.BATCH_PROFILE.exists()


def test_clip_count_is_clamped_to_1_10_and_defaults_to_10():
    assert [launcher.clamp_clip_count(v) for v in (0, 1, 5, 10, 99, -3)] == [1, 1, 5, 10, 10, 1]
    assert launcher.clamp_clip_count("abc") == 10
    assert launcher.clamp_clip_count(None) == 10


def test_batch_folder_is_unique_per_run(tmp_path):
    source = Path("input/S17E9B Farmers Market Feud!.mp4")
    now = datetime(2026, 9, 26, 14, 5, 9)

    first = launcher.new_batch_dir(source, root=tmp_path, now=now)
    first.mkdir(parents=True)
    second = launcher.new_batch_dir(source, root=tmp_path, now=now)

    assert first.name == "s17e9b-farmers-market-feud_20260926_140509"
    assert second != first and second.parent == tmp_path / "batches"


def test_runner_run_subdir_matches_the_batch_runner():
    tools = str(Path(__file__).resolve().parent.parent / "tools")
    if tools not in sys.path:
        sys.path.insert(0, tools)
    import batch_shorts

    assert launcher.RUN_SUBDIR_NAME == batch_shorts.RUN_SUBDIR


# ---- progress ---------------------------------------------------------------

def test_progress_parser_follows_the_runners_own_log_lines():
    parser = launcher.ProgressParser()
    lines = [
        "=== ShortsFactory Phase A batch ===",
        "Running clip discovery...",
        "3 candidate clip(s) ranked; rendering sequentially, one at a time.",
        '[1/3] rendering 00:00:51.100 -> 00:01:39.060 "BBQ Donut Scandal"',
        "  OK (97s) -> 01_bbq.mp4",
        '[2/3] rendering 00:09:55.360 -> 00:10:29.400 "Lost at Sea"',
        "  FAILED: render.py exited with code 1",
        '[3/3] rendering 00:03:29.440 -> 00:04:54.000 "Feud for Food"',
        "  OK (150s) -> 03_feud.mp4",
        "Batch complete: 2/3 clip(s) rendered in 5.4 min.",
    ]
    seen = [parser.feed(line).label for line in lines]

    assert seen[1] == "Finding the best clips..."
    assert seen[3] == 'Making Short 1 of 3: BBQ Donut Scandal'
    final = parser.progress
    assert (final.ok, final.failed, final.total, final.stage) == (2, 1, 3, "done")


def test_progress_says_which_step_it_is_on_and_only_moves_forward():
    parser = launcher.ProgressParser()
    labels, shares = [], []
    for line in [
        "Running clip discovery...",
        "  step 30%: checking scene 12 of 24",
        "  step 90%: trying other lengths for the best ones",
        "3 candidate clip(s) ranked; rendering sequentially, one at a time.",
        '[1/3] rendering 00:00:51.100 -> 00:01:39.060 "BBQ Donut Scandal"',
        "  step 0%: cutting out the clip",
        "  step 68%: adding captions and emojis",
        "  OK (97s) -> 01_bbq.mp4",
        '[2/3] rendering 00:09:55.360 -> 00:10:29.400 "Lost at Sea"',
        "  step 26%: looking for pauses and repeats",
        "  FAILED: render.py exited with code 1",
        "Batch complete: 1/3 clip(s) rendered in 5.4 min.",
    ]:
        progress = parser.feed(line)
        labels.append(progress.label)
        shares.append(progress.share_done(3))

    assert labels[1] == "Finding the best clips\nChecking scene 12 of 24..."
    assert labels[6] == "Making Short 1 of 3: BBQ Donut Scandal\nAdding captions and emojis..."
    assert shares == sorted(shares)
    assert shares[-1] == 1.0


# ---- snapshot / restore -----------------------------------------------------

def test_restore_puts_state_back_and_removes_files_the_run_created(tmp_path):
    output, backup = tmp_path / "output", tmp_path / "backup"
    (output / "rendered").mkdir(parents=True)
    (output / "editor_asset_plan.json").write_text('{"user": "moved emoji"}', encoding="utf-8")
    (output / "render_settings.json").write_text('{"mine": 1}', encoding="utf-8")
    (output / "captions.ass").write_text("mine", encoding="utf-8")
    (output / "rendered" / "video.mp4").write_bytes(b"big")

    names = launcher.snapshot_state(backup, output)
    assert sorted(names) == ["captions.ass", "editor_asset_plan.json", "render_settings.json"]

    # The batch clobbers, half-writes and adds files.
    (output / "editor_asset_plan.json").write_text('{"user": "batch persistent title"', encoding="utf-8")
    (output / "render_settings.json").unlink()
    (output / "sfx_plan.json").write_text("{}", encoding="utf-8")
    (output / "smart_motion_plan.json").write_text("{}", encoding="utf-8")

    result = launcher.restore_state(backup, names, output)

    assert json.loads((output / "editor_asset_plan.json").read_text(encoding="utf-8")) == {
        "user": "moved emoji"
    }
    assert (output / "render_settings.json").read_text(encoding="utf-8") == '{"mine": 1}'
    assert sorted(result["removed"]) == ["sfx_plan.json", "smart_motion_plan.json"]
    assert not (output / "sfx_plan.json").exists()
    assert (output / "rendered" / "video.mp4").exists()  # never touches subfolders/media


def test_remove_backup_leaves_no_trace(tmp_path):
    backup = tmp_path / "run" / "state_backup"
    backup.mkdir(parents=True)
    (backup / "x.json").write_text("{}", encoding="utf-8")

    launcher.remove_backup(backup)

    assert not backup.exists()


# ---- process hygiene --------------------------------------------------------

def test_tasklist_parsing_and_orphan_diff():
    csv = (
        '"ffmpeg.exe","12332","Console","1","806,260 K"\n'
        '"ffmpeg.exe","4040","Console","1","1,024 K"\n'
        "INFO: No tasks are running which match the specified criteria.\n"
    )
    assert launcher.parse_tasklist_pids(csv) == {12332, 4040}
    assert launcher.new_pids({4040}, {4040, 12332}) == {12332}
    assert launcher.new_pids({1, 2}, {1}) == set()


@pytest.mark.skipif(not sys.platform.startswith("win"), reason="taskkill tree kill is Windows")
def test_kill_process_tree_kills_grandchildren_not_just_the_root(tmp_path):
    marker = tmp_path / "grandchild.pid"
    script = tmp_path / "tree.py"
    script.write_text(
        textwrap.dedent(
            f"""
            import subprocess, sys, time
            child = subprocess.Popen([sys.executable, "-c",
                "import os,time,pathlib; pathlib.Path('{marker.as_posix()}').write_text(str(os.getpid())); time.sleep(60)"])
            time.sleep(60)
            """
        ),
        encoding="utf-8",
    )
    root = subprocess.Popen([sys.executable, str(script)])
    try:
        deadline = time.monotonic() + 15
        while not marker.exists() and time.monotonic() < deadline:
            time.sleep(0.1)
        grandchild = int(marker.read_text())

        assert launcher.kill_process_tree(root.pid)
        root.wait(timeout=10)
        time.sleep(0.5)

        alive = launcher.running_pids("python.exe")
        assert grandchild not in alive  # QProcess.kill() alone would leave this running
    finally:
        if root.poll() is None:
            root.kill()


# ---- transcript resolution --------------------------------------------------

def test_transcript_resolution_uses_the_cache_and_misses_cleanly(tmp_path, monkeypatch):
    import subtitles

    video = tmp_path / "ep.mp4"
    video.write_bytes(b"episode bytes")
    monkeypatch.setattr(subtitles, "CACHE_DIR", tmp_path / "cache")

    assert launcher.resolve_transcript_cache(video, "AUTO") is None

    model = subtitles.model_candidates_for_quality("AUTO")[0]
    cache_path, identity = subtitles.cache_path_for_video(video, "AUTO", model)
    cache_path.parent.mkdir(parents=True)
    cache_path.write_text(
        json.dumps({"cache_identity": identity, "segments": [], "words": []}), encoding="utf-8"
    )

    assert launcher.resolve_transcript_cache(video, "AUTO") == cache_path
    # A different quality tier is a different cache.
    assert launcher.resolve_transcript_cache(video, "ACCURATE") is None
    # Changing the video's bytes invalidates it (content hash identity).
    video.write_bytes(b"different episode bytes")
    assert launcher.resolve_transcript_cache(video, "AUTO") is None
