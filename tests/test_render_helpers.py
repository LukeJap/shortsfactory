import sys

import render


def test_resolve_source_video_defaults_when_no_value_given():
    assert render.resolve_source_video(None) == render.DEFAULT_SOURCE_VIDEO
    assert render.resolve_source_video("") == render.DEFAULT_SOURCE_VIDEO


def test_resolve_source_video_resolves_relative_path_against_root():
    result = render.resolve_source_video("videos/foo.mp4")
    assert result == render.ROOT / "videos" / "foo.mp4"


def test_only_the_last_short_s_in_between_videos_are_kept(tmp_path, monkeypatch):
    monkeypatch.setattr(render, "OUTPUT_DIR", tmp_path)
    monkeypatch.setattr(render, "COMPONENTS_DIR", tmp_path / "_components")
    monkeypatch.setattr(render, "CAPTION_OUTPUT_PATH", tmp_path / "short1_captioned.mp4")

    for short in (b"first", b"second"):
        (tmp_path / "short1_base.mp4").write_bytes(short)
        (tmp_path / "short1_captioned.mp4").write_bytes(short)
        render.organize_rendered_output()

    assert [path.name for path in (tmp_path / "_components").iterdir()] == ["short1_base.mp4"]
    assert (tmp_path / "_components" / "short1_base.mp4").read_bytes() == b"second"
    assert (tmp_path / "short1_captioned.mp4").read_bytes() == b"second"


def test_python_executable_returns_current_interpreter_when_it_exists(monkeypatch):
    # sys.executable already points at a real file in this environment --
    # exercises the deterministic "prefer the current interpreter" branch.
    monkeypatch.setattr(sys, "executable", sys.executable)

    assert render.python_executable() == sys.executable
