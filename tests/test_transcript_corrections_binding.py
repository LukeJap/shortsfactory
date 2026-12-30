"""Round 7, item 4: transcript corrections are bound to an episode.

Before: one global output/transcript_corrections.json, blanked on every source
load, and applied by apply_transcript_corrections.py to whatever render ran with
no check that the two belonged together.
"""
import json

import apply_transcript_corrections as apply_mod
import transcript_corrections_store as store
from transcript_corrections_store import (
    episode_key,
    load_episode_corrections,
    same_episode,
    save_episode_corrections,
    select_corrections_for_render,
)


def _episode(tmp_path, name, size=100, folder="a"):
    path = tmp_path / folder / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b"x" * size)
    return path


def _entry(start, end, text, original="orig"):
    return {"start": start, "end": end, "original_text": original, "corrected_text": text}


def test_episode_key_survives_a_move_and_separates_episodes(tmp_path):
    feud = _episode(tmp_path, "Farmers Market Feud.mp4", 100, "a")
    moved = _episode(tmp_path, "Farmers Market Feud.mp4", 100, "b")
    other = _episode(tmp_path, "Duct Tape Dystopia.mp4", 100, "a")
    resized = _episode(tmp_path, "Farmers Market Feud.mp4", 250, "c")

    assert episode_key(feud) == episode_key(moved)
    assert same_episode(feud, moved)
    assert episode_key(feud) != episode_key(other)
    assert episode_key(feud) != episode_key(resized)
    assert episode_key(None) == "" and not same_episode(None, None)


def test_corrections_survive_loading_another_episode_and_coming_back(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "CORRECTIONS_DIR", tmp_path / "store")
    feud = _episode(tmp_path, "feud.mp4")
    duct = _episode(tmp_path, "duct.mp4", 200)

    save_episode_corrections(feud, [_entry(10.0, 12.5, "Krusty Krab")])
    save_episode_corrections(duct, [_entry(3.0, 4.0, "something else")])

    assert [c["corrected_text"] for c in load_episode_corrections(feud)] == ["Krusty Krab"]
    assert [c["corrected_text"] for c in load_episode_corrections(duct)] == ["something else"]


def test_saving_an_empty_list_removes_the_file(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "CORRECTIONS_DIR", tmp_path / "store")
    feud = _episode(tmp_path, "feud.mp4")
    save_episode_corrections(feud, [_entry(1.0, 2.0, "x")])
    assert store.episode_path(feud).exists()

    save_episode_corrections(feud, [])

    assert not store.episode_path(feud).exists()
    assert load_episode_corrections(feud) == []


def test_malformed_entries_are_dropped_on_load(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "CORRECTIONS_DIR", tmp_path / "store")
    feud = _episode(tmp_path, "feud.mp4")
    path = store.episode_path(feud)
    path.parent.mkdir(parents=True)
    path.write_text(
        json.dumps({"corrections": [
            _entry(1.0, 2.0, "keep"), {"start": "x"}, _entry(5.0, 4.0, "backwards"),
            _entry(1.0, 2.0, "  "), "junk",
        ]}),
        encoding="utf-8",
    )
    assert [c["corrected_text"] for c in load_episode_corrections(feud)] == ["keep"]


# ---- select_corrections_for_render ------------------------------------------

def test_render_uses_its_own_episodes_store_and_its_own_selection_start(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "CORRECTIONS_DIR", tmp_path / "store")
    feud = _episode(tmp_path, "feud.mp4")
    save_episode_corrections(feud, [_entry(70.0, 72.0, "in"), _entry(300.0, 301.0, "out")])
    settings = {"source_video": str(feud), "selection_start": 60.0, "selection_end": 100.0}

    # The working copy carries a different selection (the GUI's last one).
    entries, selection_start, notes = select_corrections_for_render(
        settings, {"source_video": str(feud), "selection_start": 999.0, "corrections": []}
    )

    assert [e["corrected_text"] for e in entries] == ["in"]
    assert selection_start == 60.0
    assert any("outside this render's selection window" in n for n in notes)


def test_a_working_copy_for_another_episode_is_ignored_with_a_note(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "CORRECTIONS_DIR", tmp_path / "store")
    feud = _episode(tmp_path, "feud.mp4")
    duct = _episode(tmp_path, "duct.mp4", 200)
    stale = {"source_video": str(duct), "selection_start": 0.0,
             "corrections": [_entry(70.0, 72.0, "wrong episode")]}
    settings = {"source_video": str(feud), "selection_start": 60.0, "selection_end": 100.0}

    entries, _start, notes = select_corrections_for_render(settings, stale)

    assert entries == []
    assert any("different episode" in n for n in notes)


def test_a_matching_working_copy_is_used_when_the_store_is_empty(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "CORRECTIONS_DIR", tmp_path / "store")
    feud = _episode(tmp_path, "feud.mp4")
    working = {"source_video": str(feud), "corrections": [_entry(70.0, 72.0, "from working")]}

    entries, _start, _notes = select_corrections_for_render(
        {"source_video": str(feud), "selection_start": 60.0, "selection_end": 100.0}, working
    )

    assert [e["corrected_text"] for e in entries] == ["from working"]


def test_no_source_video_falls_back_to_the_working_copy_with_a_warning():
    working = {"selection_start": 5.0, "corrections": [_entry(6.0, 7.0, "legacy")]}

    entries, selection_start, notes = select_corrections_for_render({}, working)

    assert [e["corrected_text"] for e in entries] == ["legacy"]
    assert selection_start == 5.0
    assert any("cannot be validated" in n for n in notes)


# ---- apply_transcript_corrections.main() end to end -------------------------

def _words(*texts, start=0.0, step=1.0):
    return [
        {"word": text, "start": start + i * step, "end": start + i * step + 0.8, "probability": 0.9}
        for i, text in enumerate(texts)
    ]


def _run_apply(monkeypatch, tmp_path, *, settings, working_copy, words):
    subtitles = tmp_path / "subtitles.json"
    subtitles.write_text(json.dumps({"words": words}), encoding="utf-8")
    corrections = tmp_path / "transcript_corrections.json"
    corrections.write_text(json.dumps(working_copy), encoding="utf-8")
    monkeypatch.setattr(apply_mod, "SUBTITLES_PATH", subtitles)
    monkeypatch.setattr(apply_mod, "CORRECTIONS_PATH", corrections)
    monkeypatch.setattr(apply_mod, "COMBINED_PLAN_PATH", tmp_path / "no_plan.json")
    monkeypatch.setattr(apply_mod, "load_render_settings", lambda: settings)
    assert apply_mod.main() == 0
    return json.loads(subtitles.read_text(encoding="utf-8"))


def test_apply_maps_a_correction_using_the_renders_selection_not_the_files(
    tmp_path, monkeypatch, capsys
):
    monkeypatch.setattr(store, "CORRECTIONS_DIR", tmp_path / "store")
    feud = _episode(tmp_path, "feud.mp4")
    # Source-time correction at 64-65s; this render's clip starts at 60s, so the
    # word sits at clip-relative 4s. The working copy claims selection 0.
    save_episode_corrections(feud, [_entry(64.0, 64.8, "Krab")])
    words = _words("a", "b", "c", "d", "crab", "f")  # "crab" at clip time 4.0

    result = _run_apply(
        monkeypatch, tmp_path,
        settings={"source_video": str(feud), "selection_start": 60.0, "selection_end": 90.0},
        working_copy={"source_video": str(feud), "selection_start": 0.0, "corrections": []},
        words=words,
    )

    assert [w["word"] for w in result["words"]] == ["a", "b", "c", "d", "Krab", "f"]
    assert result["user_corrections_applied"] == 1


def test_apply_does_not_touch_the_transcript_for_a_stale_other_episode_file(
    tmp_path, monkeypatch, capsys
):
    monkeypatch.setattr(store, "CORRECTIONS_DIR", tmp_path / "store")
    feud = _episode(tmp_path, "feud.mp4")
    duct = _episode(tmp_path, "duct.mp4", 200)
    stale = {"source_video": str(duct), "selection_start": 0.0,
             "corrections": [_entry(0.0, 0.8, "WRONG")]}
    words = _words("a", "b", "c")

    result = _run_apply(
        monkeypatch, tmp_path,
        settings={"source_video": str(feud), "selection_start": 0.0, "selection_end": 30.0},
        working_copy=stale,
        words=words,
    )

    assert [w["word"] for w in result["words"]] == ["a", "b", "c"]
    assert "WRONG" not in json.dumps(result)
    out = capsys.readouterr().out
    assert "different episode" in out and "No user transcript corrections to apply" in out


# ---- GUI mixin -------------------------------------------------------------

def test_gui_mixin_loads_saves_and_keeps_original_text_across_a_source_load(tmp_path, monkeypatch):
    from gui_app.mixins import transcript as transcript_module
    from gui_app.mixins.transcript import TranscriptMixin

    monkeypatch.setattr(store, "CORRECTIONS_DIR", tmp_path / "store")
    monkeypatch.setattr(transcript_module, "WORK_DIR", tmp_path / "output")
    feud = _episode(tmp_path, "feud.mp4")
    duct = _episode(tmp_path, "duct.mp4", 200)

    class Panel(TranscriptMixin):
        def __init__(self, video):
            self.video_path = video
            self.start_ms = 0
            self.end_ms = 0
            self.transcript_corrections = {}
            self.source_transcript_segments = []

    # Episode A: transcript loaded, a line corrected.
    panel = Panel(feud)
    panel.source_transcript_segments = [
        {"start_ms": 10000, "end_ms": 12500, "text": "crusty crab"}
    ]
    panel.transcript_corrections[(10000, 12500)] = "Krusty Krab"
    panel.save_transcript_corrections()

    # Open episode B: nothing corrected there, and A's file is untouched.
    other = Panel(duct)
    other.transcript_corrections = other.load_transcript_corrections_for_episode(duct)
    other.save_transcript_corrections()
    assert other.transcript_corrections == {}
    assert [c["corrected_text"] for c in load_episode_corrections(feud)] == ["Krusty Krab"]

    # Come back to A: corrections load, and re-saving before the transcript is
    # loaded must not blank the recorded original text.
    again = Panel(feud)
    again.transcript_corrections = again.load_transcript_corrections_for_episode(feud)
    assert again.transcript_corrections == {(10000, 12500): "Krusty Krab"}
    again.save_transcript_corrections()
    assert load_episode_corrections(feud)[0]["original_text"] == "crusty crab"

    # The global working copy names the episode currently loaded.
    working = json.loads((tmp_path / "output" / "transcript_corrections.json").read_text(encoding="utf-8"))
    assert working["source_video"] == str(feud)
    assert working["corrections"][0]["corrected_text"] == "Krusty Krab"
