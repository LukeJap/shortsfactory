"""tools/emoji_contact_sheet.py (round 6, item 3) and the JSON-backed
emoji blocklist it appends to."""

import json
import sys
from pathlib import Path

import pytest

TOOLS_DIR = Path(__file__).resolve().parent.parent / "tools"
if str(TOOLS_DIR) not in sys.path:
    sys.path.insert(0, str(TOOLS_DIR))

import emoji_contact_sheet as sheet
import emoji_overlay
import make_captions


def test_parse_used_lines_handles_new_and_old_formats():
    text = "\n".join(
        [
            "Using cached emoji: \\U0001f632 [1f632.png]",
            "Using cached emoji: \\U0001f92f",
            "Using local emoji asset: same think [720199-same-think.gif]",
            "Using local emoji asset: talktowall",
            "Skipping blocked emoji (retired): \\U0001f602",
            "unrelated line",
        ]
    )
    assert sheet.parse_used_lines(text) == [
        ("Using cached emoji", "\\U0001f632", "1f632.png"),
        ("Using cached emoji", "\\U0001f92f", None),
        ("Using local emoji asset", "same think", "720199-same-think.gif"),
        ("Using local emoji asset", "talktowall", None),
    ]


def test_old_format_twemoji_label_resolves_via_codepoint():
    assert sheet.resolve_usage_entry("Using cached emoji", "\\U0001f632", None) == "1f632.png"


def test_old_format_local_label_matches_on_disk_stem(tmp_path):
    (tmp_path / "29067-talktowall.png").write_bytes(b"x")
    (tmp_path / "720199-same-think.gif").write_bytes(b"x")
    resolve = lambda label: sheet.resolve_usage_entry(
        "Using local emoji asset", label, None, tmp_path
    )
    assert resolve("talktowall") == "29067-talktowall.png"
    assert resolve("same think") == "720199-same-think.gif"
    assert resolve("nothing here") is None


def test_ambiguous_local_label_is_not_guessed(tmp_path):
    (tmp_path / "1-kingpepe.png").write_bytes(b"x")
    (tmp_path / "2-kingpepe.png").write_bytes(b"x")
    assert sheet.resolve_usage_entry("Using local emoji asset", "kingpepe", None, tmp_path) is None


def test_collect_usage_counts_across_clips(tmp_path):
    (tmp_path / "01.log").write_text(
        "Using cached emoji: \\U0001f632 [1f632.png]\nUsing cached emoji: \\U0001f632 [1f632.png]\n",
        encoding="utf-8",
    )
    (tmp_path / "02.log").write_text("Using cached emoji: \\U0001f632\n", encoding="utf-8")
    usage, unresolved = sheet.collect_usage(tmp_path, tmp_path)
    assert unresolved == 0
    assert usage["1f632.png"]["count"] == 3
    assert usage["1f632.png"]["clips"] == {"01.log", "02.log"}


def test_sheet_html_marks_retired_and_rotation_members(tmp_path):
    usage = {"1f632.png": {"count": 4, "clips": {"a.log"}}, "1f602.png": {"count": 1, "clips": {"a.log"}}}
    page = sheet.render_sheet_html(usage, 0, "batch", ("1f602",), tmp_path)
    assert "fallback rotation" in page
    assert "already retired" in page
    assert "4&times; in 1 clip(s)" in page


def test_retire_appends_to_blocklist_file(tmp_path):
    path = tmp_path / "list.json"
    path.write_text(json.dumps({"_comment": "keep", "entries": ["1f602"]}), encoding="utf-8")
    added, already, refused = sheet.retire_identities(
        ["1F610.png", "1f602", "29067-talktowall"], path
    )
    assert added == ["1f610", "29067-talktowall"]
    assert already == ["1f602"]
    assert refused == []
    data = json.loads(path.read_text(encoding="utf-8"))
    assert data["entries"] == ["1f602", "1f610", "29067-talktowall"]
    assert data["_comment"] == "keep"


def test_retire_refuses_a_fallback_rotation_member(tmp_path):
    # 1f632 is FALLBACK_EMOJI; retiring it bare would break the disjointness
    # invariant test_fallback_emoji_rotation_avoids_default_blocklist asserts.
    path = tmp_path / "list.json"
    path.write_text(json.dumps({"entries": []}), encoding="utf-8")
    added, _already, refused = sheet.retire_identities(["1f632"], path)
    assert added == []
    assert refused == ["1f632"]
    assert json.loads(path.read_text(encoding="utf-8"))["entries"] == []


def test_shipped_blocklist_loads_and_stays_disjoint_from_the_rotation():
    blocklist = emoji_overlay.load_emoji_blocklist()
    assert len(blocklist) >= 20
    assert emoji_overlay.DEFAULT_EMOJI_BLOCKLIST == blocklist
    assert sheet.rotation_identities().isdisjoint(blocklist)


def test_missing_blocklist_file_fails_loudly(tmp_path):
    with pytest.raises(RuntimeError):
        emoji_overlay.load_emoji_blocklist(tmp_path / "nope.json")
