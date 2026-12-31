from __future__ import annotations

import pytest

from editor_asset_plan import load_editor_asset_plan, save_editor_asset_plan
from editor_asset_plan import set_editor_plan_context
from persistent_title import (
    fit_title_on_one_line,
    persistent_title_ass,
    persistent_title_from_plan,
    persistent_title_state_from_plan,
    set_persistent_title_on_plan,
    set_persistent_title_transform_on_plan,
    title_width_pixels,
    write_persistent_title_ass,
)


def test_persistent_title_round_trips_through_the_existing_editor_plan(tmp_path):
    path = tmp_path / "editor_asset_plan.json"
    plan = {"version": 1, "clips": []}

    set_persistent_title_on_plan(plan, "  A   persistent\nvideo title  ")
    save_editor_asset_plan(plan, path)

    loaded = load_editor_asset_plan(path)
    assert persistent_title_from_plan(loaded) == "A persistent video title"
    assert loaded["persistent_title"] == {"text": "A persistent video title"}


def test_persistent_title_ass_is_full_duration_and_uses_a_title_style(tmp_path):
    path = tmp_path / "persistent_title.ass"
    result = write_persistent_title_ass("Gary chooses Patrick", 87.25, path)

    assert result == path
    content = path.read_text(encoding="utf-8")
    assert "Style: PersistentTitle,Arial,72" in content
    assert "Dialogue: 0,0:00:00.00,0:01:27.25,PersistentTitle" in content
    assert "Gary chooses Patrick" in content
    assert "background-color" not in content


def test_empty_persistent_title_removes_stale_export_layer(tmp_path):
    path = tmp_path / "persistent_title.ass"
    path.write_text(persistent_title_ass("Old title", 5.0), encoding="utf-8")

    assert write_persistent_title_ass("   ", 5.0, path) is None
    assert not path.exists()


def test_title_transform_is_normalized_and_shared_with_the_export_layer(tmp_path):
    plan = {"version": 1, "clips": []}
    set_persistent_title_on_plan(plan, "Gary chooses Patrick")
    set_persistent_title_transform_on_plan(
        plan,
        x=0.31,
        y=0.14,
        scale=1.35,
        width=0.68,
    )

    state = persistent_title_state_from_plan(plan)
    assert state == {
        "text": "Gary chooses Patrick",
        "x": 0.31,
        "y": 0.14,
        "scale": 1.35,
        "width": 0.68,
        "active": True,
    }

    path = tmp_path / "persistent_title.ass"
    write_persistent_title_ass(plan["persistent_title"], 10.0, path)
    content = path.read_text(encoding="utf-8")
    assert "{\\pos(335,269)\\fscx135\\fscy135}" in content


def test_standard_export_passes_title_layer_without_any_preview_ui(monkeypatch):
    import render

    commands = []
    monkeypatch.setattr(render, "run_command", commands.append)

    render.add_emoji_overlay(render.PERSISTENT_TITLE_ASS_PATH, 1.65)

    command = commands[0]
    assert "--title" in command
    assert command[command.index("--speed") + 1] == "1.650000"
    assert render.path_for_command(render.PERSISTENT_TITLE_ASS_PATH) in command
    assert "YouTubeShortsMockOverlay" not in " ".join(command)


def test_a_new_clip_starts_without_the_last_clip_s_title_but_in_the_same_place():
    plan = {"version": 1, "clips": []}
    set_editor_plan_context(plan, "episode.mp4", 10, 40)
    set_persistent_title_on_plan(plan, "Gary chooses Patrick")
    set_persistent_title_transform_on_plan(plan, y=0.3)

    set_editor_plan_context(plan, "episode.mp4", 12, 40, clear_clips_on_change=False)
    assert persistent_title_from_plan(plan) == "Gary chooses Patrick"  # only trimmed

    set_editor_plan_context(plan, "episode.mp4", 90, 130, clear_clips_on_change=True)
    assert persistent_title_from_plan(plan) == ""
    set_persistent_title_on_plan(plan, "Another clip")
    assert persistent_title_state_from_plan(plan)["y"] == 0.3


@pytest.mark.parametrize(
    "title", ["Lie", "Krabby Secret Exposed", "Fighting for the Buns", "WWWWW MMMMM WWWWW"]
)
def test_a_title_fits_on_one_line_between_the_edge_and_the_emoji(title):
    fitted = fit_title_on_one_line(title, x=0.3, scale=1.0, right_edge=0.67)

    half = title_width_pixels(title) * fitted["scale"] / 1080 / 2
    assert fitted["x"] - half >= 0.029
    assert fitted["x"] + half <= 0.671
    assert fitted["scale"] <= 1.0


def test_a_title_only_moves_when_shrinking_is_not_enough():
    assert fit_title_on_one_line("Lie", 0.3, 1.0, 0.67)["scale"] == 1.0
    assert fit_title_on_one_line("Krabby Secret Exposed", 0.3, 1.0, 0.67)["x"] == 0.3
    assert fit_title_on_one_line("WWWWW MMMMM WWWWW", 0.3, 1.0, 0.67)["x"] > 0.3
