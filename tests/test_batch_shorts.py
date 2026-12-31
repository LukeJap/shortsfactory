"""tools/batch_shorts.py lives outside app/ (tests' pythonpath), so it is
imported here by putting tools/ on sys.path directly, the same way the rest
of this suite imports app/*.py modules by name."""

import json
import time
import sys
from pathlib import Path

import pytest

TOOLS_DIR = Path(__file__).resolve().parent.parent / "tools"
if str(TOOLS_DIR) not in sys.path:
    sys.path.insert(0, str(TOOLS_DIR))

import batch_shorts


def _make_candidate(title="Peanut Butter and Jam Toast", score=88):
    return {
        "title": title,
        "hook": "You will not believe what happens next.",
        "score": score,
        "hook_strength": 20,
        "self_contained": 18,
        "payoff": 15,
        "peak": 17,
        "start_timestamp": "00:04:03.000",
        "end_timestamp": "00:04:40.500",
        "duration_seconds": 37.5,
    }


# ---------------------------------------------------------------------
# Slugs
# ---------------------------------------------------------------------

def test_slugify_strips_unsafe_characters():
    assert batch_shorts.slugify("Peanut Butter & Jam?! Toast") == "peanut-butter-jam-toast"


def test_slugify_falls_back_when_nothing_survives():
    assert batch_shorts.slugify("   !!! ") == "clip"


def test_unique_slug_dedupes_within_a_batch():
    used = {"toast"}
    assert batch_shorts.unique_slug("toast", used) == "toast-2"
    used.add("toast-2")
    assert batch_shorts.unique_slug("toast", used) == "toast-3"


# ---------------------------------------------------------------------
# CLI / argument handling
# ---------------------------------------------------------------------

def test_missing_transcript_fails_with_clear_message_not_traceback(capsys):
    with pytest.raises(SystemExit) as exc_info:
        batch_shorts.parse_args(["--source", "input/short1.mp4"])

    assert exc_info.value.code == 2
    stderr = capsys.readouterr().err
    assert "--transcript" in stderr
    assert "Traceback" not in stderr


def test_resolve_existing_path_fails_clearly_for_missing_file(tmp_path):
    with pytest.raises(SystemExit) as exc_info:
        batch_shorts.resolve_existing_path(str(tmp_path / "nope.mp4"), "--source")

    assert "--source" in str(exc_info.value)


# ---------------------------------------------------------------------
# The locked editing profile
# ---------------------------------------------------------------------

def test_render_settings_payload_matches_profile_and_skips_music_and_unset_caption_position():
    profile = {
        "fx_intensity": 100,
        "visual_fx_strength": 50,
        "auto_cut_aggression": 50,
        "sfx_mode": "auto",
        "emoji_enabled": True,
        "min_emoji_events": 3,
        "standard_video_speed": 1.0,
        "standard_audio_pitch_semitones": 0.0,
        "music": None,
        "caption_position_y": None,
    }

    payload = batch_shorts.render_settings_payload(profile)

    assert payload["fx_intensity"] == 100
    assert payload["sfx_mode"] == "auto"
    assert "music" not in payload
    assert "caption_position_y" not in payload


def test_profile_hash_is_stable_regardless_of_key_order():
    a = {"fx_intensity": 100, "sfx_mode": "auto"}
    b = {"sfx_mode": "auto", "fx_intensity": 100}
    assert batch_shorts.profile_hash(a) == batch_shorts.profile_hash(b)


def test_render_settings_payload_carries_clip_selection_for_transcript_reuse():
    # Without these three keys, render.py's source_transcript_selection()
    # returns None on an empty "source_video" and silently re-transcribes
    # every clip from scratch instead of slicing the episode transcript
    # clip discovery already produced.
    payload = batch_shorts.render_settings_payload(
        {},
        source=Path("input/episode.mp4"),
        selection_start=243.0,
        selection_end=280.5,
    )

    assert payload["source_video"] == str(Path("input/episode.mp4"))
    assert payload["selection_start"] == 243.0
    assert payload["selection_end"] == 280.5


def test_the_batch_asks_for_the_transcript_it_was_given(tmp_path):
    # Without this the export looked for another quality, found none and
    # listened to the whole episode again, about ten minutes a batch.
    transcript = tmp_path / "episode.json"
    transcript.write_text('{"quality": "ACCURATE", "words": []}', encoding="utf-8")

    quality = batch_shorts.transcript_quality(transcript)

    assert quality == "ACCURATE"
    payload = batch_shorts.render_settings_payload({}, transcript_quality=quality)
    assert payload["transcription_quality"] == "ACCURATE"
    transcript.write_text("not json", encoding="utf-8")
    assert batch_shorts.transcript_quality(transcript) == ""


def test_log_lines_become_plain_words_for_the_window():
    say = batch_shorts.step_line
    assert say("=== STEP 9: Rendering captions and full-color emoji overlays ===") == (
        "  step 68%: adding captions and emojis"
    )
    assert say("Checked scene 6 of 12") == "  step 30%: checking scene 6 of 12"
    assert say("Checked length 5 of 10") == "  step 75%: trying other lengths for the best ones"
    assert say("=== STEP 10.5: Sanitizing final media streams ===") is None
    assert say("frame=  881 fps=110") is None


def test_render_settings_payload_omits_selection_when_not_given():
    payload = batch_shorts.render_settings_payload({})
    assert "source_video" not in payload
    assert "selection_start" not in payload
    assert "selection_end" not in payload


# ---------------------------------------------------------------------
# Per-clip render
# ---------------------------------------------------------------------

def test_render_one_clip_writes_profile_before_rendering_and_claims_output(tmp_path, monkeypatch):
    call_order = []

    def fake_apply_profile(profile, **kwargs):
        call_order.append("profile")

    rendered_output = tmp_path / "short1_captioned.mp4"

    def fake_run_render(source, start, end, log_path):
        call_order.append("render")
        rendered_output.write_bytes(b"fake render")
        return 0

    monkeypatch.setattr(batch_shorts, "apply_profile", fake_apply_profile)
    monkeypatch.setattr(batch_shorts, "run_render", fake_run_render)
    monkeypatch.setattr(batch_shorts, "RENDERED_OUTPUT_PATH", rendered_output)

    out_dir = tmp_path / "out"
    out_dir.mkdir()

    entry = batch_shorts.render_one_clip(
        1, 1, _make_candidate(), Path("input/episode.mp4"), out_dir, out_dir / "_run", {}, "deadbeef", set(),
    )

    assert call_order == ["profile", "render"]
    assert entry["status"] == "success"
    assert entry["title"] == "Peanut Butter and Jam Toast"
    assert entry["hook"] == "You will not believe what happens next."
    assert entry["score"] == 88
    assert entry["sub_scores"] == {
        "hook_strength": 20,
        "self_contained": 18,
        "payoff": 15,
        "peak": 17,
    }
    assert entry["profile_hash"] == "deadbeef"
    assert entry["render_seconds"] is not None

    dest_video = out_dir / "01_peanut-butter-and-jam-toast.mp4"
    dest_meta = out_dir / "_run" / "01_peanut-butter-and-jam-toast.json"
    assert dest_video.read_bytes() == b"fake render"
    # Round 7, item 5: the batch folder holds only the finished MP4s; metadata
    # (and the per-clip log, and batch.json) live in _run/.
    assert sorted(p.name for p in out_dir.iterdir() if p.is_file()) == [
        "01_peanut-butter-and-jam-toast.mp4"
    ]
    # Claimed out of output/ -- the fixed path render.py always writes to
    # must be free again before the next clip's render can start.
    assert not rendered_output.exists()

    meta = json.loads(dest_meta.read_text(encoding="utf-8"))
    assert meta["title"] == "Peanut Butter and Jam Toast"
    assert meta["hook"] == "You will not believe what happens next."
    assert meta["score"] == 88
    assert meta["start_timestamp"] == "00:04:03.000"
    assert meta["end_timestamp"] == "00:04:40.500"
    assert meta["duration_seconds"] == 37.5
    assert meta["profile_hash"] == "deadbeef"


def test_failed_render_marks_clip_failed_and_batch_continues(tmp_path, monkeypatch):
    monkeypatch.setattr(batch_shorts, "apply_profile", lambda profile, **kwargs: None)
    rendered_output = tmp_path / "short1_captioned.mp4"
    monkeypatch.setattr(batch_shorts, "RENDERED_OUTPUT_PATH", rendered_output)

    calls = []

    def fake_run_render(source, start, end, log_path):
        calls.append(start)
        if start == "00:00:00.000":
            return 1  # first clip's render fails
        rendered_output.write_bytes(b"ok")
        return 0

    monkeypatch.setattr(batch_shorts, "run_render", fake_run_render)

    out_dir = tmp_path / "out"
    out_dir.mkdir()

    broken = _make_candidate(title="Broken Clip", score=10)
    broken["start_timestamp"] = "00:00:00.000"
    broken["end_timestamp"] = "00:00:30.000"
    good = _make_candidate(title="Good Clip", score=90)

    used_slugs: set = set()
    results = [
        batch_shorts.render_one_clip(i, 2, c, Path("input/episode.mp4"), out_dir, out_dir / "_run", {}, "h", used_slugs)
        for i, c in enumerate((broken, good), start=1)
    ]

    # Both clips were attempted -- one failure did not stop the batch.
    assert calls == ["00:00:00.000", "00:04:03.000"]
    assert results[0]["status"] == "failed"
    assert results[0]["error"]
    assert results[1]["status"] == "success"


def test_render_one_clip_fails_loudly_when_output_missing_instead_of_mislabelling(tmp_path, monkeypatch):
    monkeypatch.setattr(batch_shorts, "apply_profile", lambda profile, **kwargs: None)
    monkeypatch.setattr(batch_shorts, "RENDERED_OUTPUT_PATH", tmp_path / "short1_captioned.mp4")
    monkeypatch.setattr(batch_shorts, "run_render", lambda source, start, end, log_path: 0)

    out_dir = tmp_path / "out"
    out_dir.mkdir()

    entry = batch_shorts.render_one_clip(
        1, 1, _make_candidate(), Path("input/episode.mp4"), out_dir, out_dir / "_run", {}, "h", set(),
    )

    assert entry["status"] == "failed"
    assert "no output" in entry["error"]
    assert not (out_dir / "01_peanut-butter-and-jam-toast.mp4").exists()


def test_a_blocked_title_fails_the_clip_before_it_reaches_the_filename(tmp_path, monkeypatch, capsys):
    # Round 6, item 1 backstop (brief-signature-style-round6.md): analyze.py
    # already guards a title before it's ever accepted, but this is the
    # actual point the filename and persistent title are built from -- a
    # candidate reaching render_one_clip some other way must still be
    # caught here, before slugify() ever sees the text.
    import caption_term_guard

    monkeypatch.setattr(caption_term_guard, "load_guarded_terms", lambda: ["xyzterm"])
    calls = []
    monkeypatch.setattr(batch_shorts, "apply_profile", lambda profile, **kwargs: calls.append("profile"))
    monkeypatch.setattr(batch_shorts, "run_render", lambda source, start, end, log_path: calls.append("render"))

    out_dir = tmp_path / "out"
    out_dir.mkdir()

    entry = batch_shorts.render_one_clip(
        1, 1, _make_candidate(title="The Xyzterm Scandal"), Path("input/episode.mp4"), out_dir, out_dir / "_run", {}, "h", set(),
    )

    assert entry["status"] == "failed"
    assert entry["slug"] == ""
    assert entry["title"] == ""  # the blocked text itself is never echoed into batch.json
    assert not any(out_dir.iterdir())  # no filename was ever derived from it
    assert calls == []  # never reached apply_profile/run_render
    captured = capsys.readouterr()
    assert "xyzterm" not in captured.out.lower()
    assert "xyzterm" not in captured.err.lower()


def test_a_clean_title_is_unaffected_by_the_term_guard(tmp_path, monkeypatch):
    import caption_term_guard

    monkeypatch.setattr(caption_term_guard, "load_guarded_terms", lambda: ["xyzterm"])
    monkeypatch.setattr(batch_shorts, "apply_profile", lambda profile, **kwargs: None)
    rendered_output = tmp_path / "short1_captioned.mp4"
    monkeypatch.setattr(batch_shorts, "RENDERED_OUTPUT_PATH", rendered_output)

    def fake_run_render(source, start, end, log_path):
        rendered_output.write_bytes(b"ok")
        return 0

    monkeypatch.setattr(batch_shorts, "run_render", fake_run_render)

    out_dir = tmp_path / "out"
    out_dir.mkdir()

    entry = batch_shorts.render_one_clip(
        1, 1, _make_candidate(), Path("input/episode.mp4"), out_dir, out_dir / "_run", {}, "h", set(),
    )

    assert entry["status"] == "success"


def test_clip_slugs_are_unique_within_a_batch(tmp_path, monkeypatch):
    monkeypatch.setattr(batch_shorts, "apply_profile", lambda profile, **kwargs: None)
    rendered_output = tmp_path / "short1_captioned.mp4"
    monkeypatch.setattr(batch_shorts, "RENDERED_OUTPUT_PATH", rendered_output)

    def fake_run_render(source, start, end, log_path):
        rendered_output.write_bytes(b"ok")
        return 0

    monkeypatch.setattr(batch_shorts, "run_render", fake_run_render)

    out_dir = tmp_path / "out"
    out_dir.mkdir()
    used_slugs: set = set()

    entries = [
        batch_shorts.render_one_clip(
            i, 2, _make_candidate(title="Same Title"), Path("input/e.mp4"), out_dir, out_dir / "_run", {}, "h", used_slugs,
        )
        for i in (1, 2)
    ]

    assert entries[0]["slug"] != entries[1]["slug"]
    assert (out_dir / "01_same-title.mp4").exists()
    assert (out_dir / "02_same-title-2.mp4").exists()


def test_batch_summary_and_contact_sheet_go_to_the_run_dir(tmp_path):
    # Round 7, item 5: only MP4s in the batch folder; everything else in _run/.
    out_dir = tmp_path / "batch"
    run_dir = out_dir / batch_shorts.RUN_SUBDIR
    run_dir.mkdir(parents=True)
    (run_dir / "01_clip.log").write_text(
        "Using cached emoji: \U0001f632 [1f632.png]\n", encoding="utf-8"
    )
    args = batch_shorts.parse_args(["--source", "s.mp4", "--transcript", "t.json"])

    summary = batch_shorts.write_batch_summary(
        out_dir, run_dir, args, Path("s.mp4"), Path("t.json"), Path("p.json"), {}, "h", [], 1.0
    )
    sheet = batch_shorts.write_contact_sheet(run_dir)

    assert summary == run_dir / "batch.json"
    assert sheet == run_dir / "emoji_contact_sheet.html" and sheet.exists()
    assert list(p.name for p in out_dir.iterdir()) == ["_run"]  # nothing else at the top level


def _words_for(tmp_path, monkeypatch, make):
    import post_file

    transcript = tmp_path / "said.json"
    transcript.write_text(json.dumps({"segments": [
        {"start": 1.0, "end": 5.0, "text": "I never said the jam was free!"},
    ]}), encoding="utf-8")
    real = post_file.make
    monkeypatch.setattr(
        post_file, "make",
        lambda clip, say=print, ai=True: make(real, clip) if ai else real(clip, ai=False),
    )
    monkeypatch.setattr(post_file, "BATCHES", tmp_path / "batches")
    monkeypatch.setattr(post_file, "show_of", lambda *_a: "")
    candidates = [{"start_timestamp": "00:00:00.000", "end_timestamp": "00:00:09.000"}] * 2
    return batch_shorts.start_post_words(
        candidates, tmp_path / "jam.mp4", transcript, tmp_path
    )


def test_a_slow_ai_never_holds_up_the_batch(tmp_path, monkeypatch):
    import threading

    let_go = threading.Event()
    waiting = _words_for(tmp_path, monkeypatch, lambda *_a: let_go.wait(30))
    monkeypatch.setattr(batch_shorts, "POST_WORDS_WAIT_SECONDS", 0.2)
    started = time.monotonic()
    for number, words in enumerate(waiting):
        assert not words.save(tmp_path / f"{number}.mp4")
    batch_shorts.finish_post_words(waiting)
    assert time.monotonic() - started < 3
    let_go.set()
    for number in range(2):
        assert "jam was free" in (tmp_path / f"{number}.txt").read_text(encoding="utf-8")


def test_the_better_words_replace_the_first_ones(tmp_path, monkeypatch):
    def better(real, clip):
        post = real(clip, ai=False)
        post.words.title = "Better"
        return post

    waiting = _words_for(tmp_path, monkeypatch, better)
    waiting[0].video = waiting[1].video = None
    waiting[1].save(tmp_path / "1.mp4", 5)
    batch_shorts.finish_post_words(waiting)
    assert "Better" in (tmp_path / "1.txt").read_text(encoding="utf-8")
    assert not (tmp_path / "0.txt").exists()  # its video failed


def test_an_ai_that_fails_still_leaves_words(tmp_path, monkeypatch):
    def broken(*_a):
        raise OSError("no AI")

    waiting = _words_for(tmp_path, monkeypatch, broken)
    waiting[0].save(tmp_path / "0.mp4", 5)
    batch_shorts.finish_post_words(waiting)
    assert "jam was free" in (tmp_path / "0.txt").read_text(encoding="utf-8")
