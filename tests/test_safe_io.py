from __future__ import annotations

import json

import pytest

import safe_io


def test_a_failed_save_leaves_the_old_file_whole(tmp_path, monkeypatch):
    path = tmp_path / "plan.json"
    safe_io.write_json_atomic(path, {"clips": [1]})

    def explode(*_args):
        raise OSError("disk full")

    monkeypatch.setattr(safe_io, "_replace", explode)
    with pytest.raises(OSError):
        safe_io.write_json_atomic(path, {"clips": [2]})
    assert json.loads(path.read_text(encoding="utf-8")) == {"clips": [1]}
    assert [item.name for item in tmp_path.iterdir()] == ["plan.json"]


def test_a_damaged_file_is_kept_and_the_backup_used(tmp_path):
    path = tmp_path / "plan.json"
    safe_io.write_json_atomic(path, {"version": 1}, keep_backup=True)
    safe_io.write_json_atomic(path, {"version": 2}, keep_backup=True)
    path.write_text('{"version": 3, "cli', encoding="utf-8")
    assert safe_io.read_json_recovering(path) == {"version": 1}
    damaged = [item for item in tmp_path.iterdir() if ".damaged-" in item.name]
    assert len(damaged) == 1
    assert damaged[0].read_text(encoding="utf-8").startswith('{"version": 3')


def test_a_missing_file_is_simply_empty(tmp_path):
    assert safe_io.read_json_recovering(tmp_path / "none.json") == {}
