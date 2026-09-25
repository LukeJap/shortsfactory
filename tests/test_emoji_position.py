from emoji_overlay import (
    CANVAS_HEIGHT,
    CANVAS_WIDTH,
    CAPTION_TEXT_HEIGHT_ESTIMATE_PX,
    EMOJI_BOTTOM_SAFE_Y,
    EMOJI_CAPTION_GAP_PX,
    EMOJI_SIZE,
    EMOJI_TOP_SAFE_Y,
    build_emoji_filter_complex,
    console_safe_text,
    coerce_emoji_fraction,
    default_position_slots,
    emoji_fraction_to_pixel,
    emoji_pixel_to_fraction,
    event_default_position_px,
)
import make_captions
from make_captions import (
    DEFAULT_EMOJI_BLOCKLIST,
    FALLBACK_EMOJI_ROTATION,
    apply_emoji_position_overrides,
    choose_emoji_events,
    find_emoji,
    find_local_reaction_asset,
    largest_emoji_gap_seconds,
    normalized_emoji_identity,
    resolve_emoji_blocklist,
)


def words_at(*starts_and_texts):
    words = []
    for start, text in starts_and_texts:
        words.append(
            {
                "word": text,
                "start": start,
                "end": start + 0.4,
            }
        )
    return words


def test_coerce_emoji_fraction_clamps():
    assert coerce_emoji_fraction(-0.5) == 0.0
    assert coerce_emoji_fraction(5.0) == 1.0
    assert coerce_emoji_fraction("garbage") == 0.0
    assert coerce_emoji_fraction(0.4) == 0.4


def test_pixel_fraction_round_trip_matches_default_position():
    x, y = event_default_position_px(0)
    fx, fy = emoji_pixel_to_fraction(x, y)
    px, py = emoji_fraction_to_pixel(fx, fy)
    assert round(px) == x
    assert round(py) == y


def test_default_position_slots_never_centered_and_alternates_sides():
    caption_anchor_y = 1320
    slots = default_position_slots(caption_anchor_y)
    center_x = (CANVAS_WIDTH - EMOJI_SIZE) / 2

    assert len(slots) == 4
    for x, y in slots:
        assert x != round(center_x)
        assert abs(x - center_x) > EMOJI_SIZE / 2
        assert EMOJI_TOP_SAFE_Y <= y <= EMOJI_BOTTOM_SAFE_Y - EMOJI_SIZE

    # Round-robin alternates left/right on consecutive indices.
    xs = [slot[0] for slot in slots]
    assert xs[0] != xs[1]
    assert xs[0] == xs[3]
    assert xs[1] == xs[2]

    assert event_default_position_px(0, caption_anchor_y) == slots[0]
    assert event_default_position_px(4, caption_anchor_y) == slots[0]


def test_default_position_slots_confined_to_content_band():
    content_band = (400.0, 900.0)
    slots = default_position_slots(None, content_band)
    for x, y in slots:
        assert 400.0 <= y <= 900.0 - EMOJI_SIZE


def test_default_position_slots_pulls_band_up_to_clear_caption():
    # A content band that would otherwise extend into the caption text zone
    # gets its bottom edge clamped above the caption instead.
    caption_anchor_y = 700.0
    content_band = (0.0, 1900.0)
    slots = default_position_slots(caption_anchor_y, content_band)
    caption_top = caption_anchor_y - CAPTION_TEXT_HEIGHT_ESTIMATE_PX - EMOJI_CAPTION_GAP_PX
    for _x, y in slots:
        assert y + EMOJI_SIZE <= caption_top + 1  # +1 for rounding


def test_largest_emoji_gap_seconds_head_and_tail():
    events = [
        {"start": 10.0, "end": 12.0},
        {"start": 20.0, "end": 21.0},
    ]
    # head: 0 -> 10 = 10; middle: 12 -> 20 = 8; tail: 21 -> 30 = 9.
    assert largest_emoji_gap_seconds(events, 0.0, 30.0) == 10.0


def test_largest_emoji_gap_seconds_ignores_persistent_events():
    events = [
        {"start": 0.0, "end": 60.0, "origin": "persistent"},
    ]
    # The persistent event spans the whole clip but doesn't count -- with no
    # countable events, the whole clip is one gap.
    assert largest_emoji_gap_seconds(events, 0.0, 60.0) == 60.0


def test_choose_emoji_events_gap_target_raises_event_count_for_long_clip():
    words = [
        {"word": f"w{i}", "start": float(i), "end": float(i) + 0.4}
        for i in range(60)
    ]
    events = choose_emoji_events(
        [],
        words,
        "PUNCHY",
        emoji_max_gap_seconds=6.0,
    )
    # A 60s clip at a 6s gap target requires at least 10 events, well above
    # the historical 1-3 event ceiling.
    assert len(events) >= 10
    assert largest_emoji_gap_seconds(events, 0.0, 60.0) <= 6.0 + 1e-6


def test_choose_emoji_events_persistent_emoji_is_exempt_from_gap_and_count():
    words = [
        {"word": f"w{i}", "start": float(i), "end": float(i) + 0.4}
        for i in range(10)
    ]
    events = choose_emoji_events(
        [],
        words,
        "PUNCHY",
        persistent_emoji={
            "enabled": True,
            "emoji": "\U0001f63f",
            "position_x": 0.769,
            "position_y": 0.217,
        },
    )
    persistent = [e for e in events if e.get("origin") == "persistent"]
    assert len(persistent) == 1
    assert persistent[0]["start"] == 0.0
    assert persistent[0]["position_x"] == 0.769
    # Not counted toward the normal 1-3 event target.
    assert len(events) - 1 <= 3


def test_choose_emoji_events_no_persistent_emoji_when_disabled():
    words = [{"word": "hi", "start": 1.0, "end": 1.4}]
    events = choose_emoji_events(
        [],
        words,
        "PUNCHY",
        persistent_emoji={"enabled": False, "emoji": "\U0001f63f"},
    )
    assert not any(e.get("origin") == "persistent" for e in events)


def test_emoji_filter_can_chain_after_caption_video_label():
    filters, current = build_emoji_filter_complex(
        [
            {
                "start": 1.0,
                "end": 2.5,
                "path": "assets/emoji/example.png",
            }
        ],
        "[captioned]",
    )

    assert ";[captioned][emoji0]overlay=" in filters
    assert current == "[ov0]"


def test_console_safe_text_escapes_emoji_for_windows_codepage():
    assert console_safe_text("Using cached emoji: 👀", "cp1252") == (
        "Using cached emoji: \\U0001f440"
    )


def test_choose_emoji_events_assigns_default_position_in_valid_range():
    words = words_at((1.0, "wow"), (5.0, "amazing"), (10.0, "incredible"))
    candidates = [
        {"start": 1.0, "emoji": "\U0001f631", "matched_word": "wow"},
        {"start": 5.0, "emoji": "\U0001f929", "matched_word": "amazing"},
    ]

    events = choose_emoji_events(candidates, words, "PUNCHY")

    assert events
    for event in events:
        assert 0.0 <= event["position_x"] <= 1.0
        assert 0.0 <= event["position_y"] <= 1.0


def test_apply_emoji_position_overrides_carries_forward_manual_drag():
    fresh_events = [
        {
            "start": 5.02,
            "end": 6.52,
            "emoji": "\U0001f929",
            "matched_word": "amazing",
            "position_x": 0.84,
            "position_y": 0.74,
        }
    ]
    previous_events = [
        {
            "start": 5.00,
            "end": 6.50,
            "emoji": "\U0001f929",
            "matched_word": "amazing",
            "position_x": 0.10,
            "position_y": 0.10,
            "manual_override": True,
        }
    ]

    merged = apply_emoji_position_overrides(fresh_events, previous_events)

    assert merged[0]["position_x"] == 0.10
    assert merged[0]["position_y"] == 0.10
    assert merged[0]["manual_override"] is True


def test_apply_emoji_position_overrides_ignores_non_manual_and_far_matches():
    fresh_events = [
        {
            "start": 5.0,
            "matched_word": "amazing",
            "position_x": 0.84,
            "position_y": 0.74,
        }
    ]

    # Not manually overridden -- should not be applied.
    not_manual = [
        {
            "start": 5.0,
            "matched_word": "amazing",
            "position_x": 0.10,
            "position_y": 0.10,
        }
    ]
    assert apply_emoji_position_overrides(fresh_events, not_manual)[0]["position_x"] == 0.84

    # Manually overridden but far outside the merge tolerance -- should not
    # be applied.
    far_away = [
        {
            "start": 40.0,
            "matched_word": "amazing",
            "position_x": 0.10,
            "position_y": 0.10,
            "manual_override": True,
        }
    ]
    assert apply_emoji_position_overrides(fresh_events, far_away)[0]["position_x"] == 0.84


def test_apply_emoji_position_overrides_no_previous_events_is_a_no_op():
    fresh_events = [{"start": 1.0, "matched_word": "wow", "position_x": 0.5, "position_y": 0.5}]
    assert apply_emoji_position_overrides(fresh_events, []) == fresh_events


def test_apply_emoji_position_overrides_matches_by_time_even_if_identity_changed():
    # The whole point of dropping identity matching: a previously-picked
    # emoji (different matched_word/asset than what a fresh replan would
    # choose for the same moment) must still be found and carried forward.
    fresh_events = [
        {
            "start": 5.0,
            "matched_word": "amazing",
            "emoji": "\U0001f929",
            "position_x": 0.5,
            "position_y": 0.5,
        }
    ]
    previous_events = [
        {
            "start": 5.05,
            "matched_word": "different_word_entirely",
            "emoji": "\U0001f440",
            "position_x": 0.2,
            "position_y": 0.2,
            "manual_override": True,
        }
    ]

    merged = apply_emoji_position_overrides(fresh_events, previous_events)
    assert merged[0]["position_x"] == 0.2
    assert merged[0]["position_y"] == 0.2
    # No content_override on the previous event -- emoji content is left
    # as whatever the fresh replan chose, only position carries forward.
    assert merged[0]["emoji"] == "\U0001f929"


def test_apply_emoji_position_overrides_carries_forward_picked_emoji_content():
    fresh_events = [
        {
            "start": 5.0,
            "matched_word": "amazing",
            "emoji": "\U0001f929",
            "position_x": 0.5,
            "position_y": 0.5,
        }
    ]
    previous_events = [
        {
            "start": 5.0,
            "matched_word": "amazing",
            "emoji": "custom reaction",
            "asset_path": "assets/emoji/12345-custom.png",
            "asset_description": "custom reaction",
            "asset_type": "local",
            "position_x": 0.5,
            "position_y": 0.5,
            "manual_override": True,
            "content_override": True,
        }
    ]

    merged = apply_emoji_position_overrides(fresh_events, previous_events)
    assert merged[0]["emoji"] == "custom reaction"
    assert merged[0]["asset_path"] == "assets/emoji/12345-custom.png"
    assert merged[0]["content_override"] is True


def test_apply_emoji_position_overrides_clears_stale_asset_when_switched_to_plain_emoji():
    fresh_events = [
        {
            "start": 5.0,
            "matched_word": "amazing",
            "emoji": "\U0001f929",
            "asset_path": "assets/emoji/old-local-asset.png",
            "position_x": 0.5,
            "position_y": 0.5,
        }
    ]
    previous_events = [
        {
            "start": 5.0,
            "matched_word": "amazing",
            "emoji": "\U0001f440",
            "position_x": 0.5,
            "position_y": 0.5,
            "manual_override": True,
            "content_override": True,
        }
    ]

    merged = apply_emoji_position_overrides(fresh_events, previous_events)
    assert merged[0]["emoji"] == "\U0001f440"
    assert "asset_path" not in merged[0]


def test_apply_emoji_position_overrides_does_not_double_match_one_previous_event():
    fresh_events = [
        {"start": 5.0, "position_x": 0.1, "position_y": 0.1},
        {"start": 5.1, "position_x": 0.2, "position_y": 0.2},
    ]
    previous_events = [
        {
            "start": 5.0,
            "position_x": 0.9,
            "position_y": 0.9,
            "manual_override": True,
        }
    ]

    merged = apply_emoji_position_overrides(fresh_events, previous_events)
    # Only the closer fresh event should consume the single previous
    # manual override -- the other keeps its own freshly-chosen position.
    matched = [event for event in merged if event["position_x"] == 0.9]
    assert len(matched) == 1


# ---------------------------------------------------------------------
# Signature style follow-ups (docs/briefs/brief-signature-style-followups.md)
# ---------------------------------------------------------------------

def test_fallback_emoji_rotation_avoids_default_blocklist():
    # The original rotation (eyes/fire/open-mouth/tears) was entirely
    # replaced because all four of its glyphs turned out to be on the
    # default retirement list -- filtering the old rotation at call time
    # would have silently emptied it. This is the guard against
    # reintroducing that collision.
    rotation_identities = {normalized_emoji_identity(e) for e in FALLBACK_EMOJI_ROTATION}
    assert rotation_identities.isdisjoint(DEFAULT_EMOJI_BLOCKLIST)


def test_normalized_emoji_identity_strips_variation_selector_and_lowercases():
    assert normalized_emoji_identity(r"\U0001f602") == "1f602"
    assert normalized_emoji_identity(r"❤️") == normalized_emoji_identity(r"❤")


def test_resolve_emoji_blocklist_merges_default_and_profile_extension():
    merged = resolve_emoji_blocklist({"emoji_blocklist": ["TalkToWall", " 1F600 "]})
    assert "talktowall" in merged
    assert "1f600" in merged
    assert "1f602" in merged  # a default-list entry, still present
    assert len(merged) == len(DEFAULT_EMOJI_BLOCKLIST) + 2


def test_resolve_emoji_blocklist_with_no_profile_extension_is_just_the_default():
    assert resolve_emoji_blocklist({}) == frozenset(DEFAULT_EMOJI_BLOCKLIST)


def test_find_emoji_blocks_a_glyph_by_normalized_codepoint():
    # "money" -> EMOJI_MAP's r"\U0001f4b0" -> "1f4b0", one of the twenty.
    words = words_at((1.0, "money"))
    assert find_emoji(words, frozenset(DEFAULT_EMOJI_BLOCKLIST)) == {}
    assert find_emoji(words, frozenset()) != {}


def test_find_local_reaction_asset_and_find_emoji_reject_the_same_identity(monkeypatch):
    # Two-path parity guard (item 2): find_emoji() delegates to
    # find_local_reaction_asset(), so both must reject on the same
    # normalized identity (a local asset's lowercased filename stem) or the
    # two call sites (make_captions.py, emoji_planner.py) could drift.
    fake_asset = {
        "path": make_captions.ROOT / "assets" / "emoji" / "talktowall.png",
        "description": "talktowall",
        "description_words": {"talktowall"},
        "trigger_words": {"wall"},
    }
    monkeypatch.setattr(make_captions, "LOCAL_ASSET_CACHE", [fake_asset])

    assert find_local_reaction_asset("wall") is fake_asset
    assert find_local_reaction_asset("wall", frozenset({"talktowall"})) is None

    words = words_at((1.0, "wall"))
    assert find_emoji(words, frozenset({"talktowall"})) == {}
    assert find_emoji(words, frozenset()) != {}


def test_choose_emoji_events_pass_two_not_entered_when_pass_one_closes_gap():
    words = [
        {"word": f"w{i}", "start": float(i), "end": float(i) + 0.4}
        for i in range(20)
    ]
    candidates = [
        {"start": 1.0, "emoji": "\U0001f631", "matched_word": "wow"},
        {"start": 6.0, "emoji": "\U0001f929", "matched_word": "amazing"},
        {"start": 11.0, "emoji": "\U0001f632", "matched_word": "shocked"},
        {"start": 16.0, "emoji": "\U0001f635", "matched_word": "dizzy"},
    ]

    events = choose_emoji_events(
        candidates,
        words,
        "PUNCHY",
        emoji_max_gap_seconds=6.0,
    )

    # Four distinct candidates every 5s comfortably satisfy a 6s gap target
    # on a ~19s clip -- pass 1 alone closes it. Neither pass 2 (which would
    # show up as a repeated glyph) nor the filler loop (which would show up
    # as a "fallback_reaction" entry) should have fired.
    non_persistent = [e for e in events if e.get("origin") != "persistent"]
    assert len(non_persistent) == 4
    assert all(e["matched_word"] != "fallback_reaction" for e in non_persistent)
    identities = [e["emoji"] for e in non_persistent]
    assert len(identities) == len(set(identities))


def test_choose_emoji_events_pass_two_reuses_with_spacing_floor():
    words = [
        {"word": f"w{i}", "start": float(i), "end": float(i) + 0.4}
        for i in range(60)
    ]
    # One distinct identity, recurring naturally through the transcript --
    # too sparse for pass 1 alone (dedup keeps only the first) to satisfy a
    # 6s gap target on a 60s clip.
    candidates = [
        {"start": float(t), "emoji": "\U0001f929", "matched_word": "amazing"}
        for t in (2.0, 20.0, 40.0)
    ]

    events = choose_emoji_events(
        candidates,
        words,
        "PUNCHY",
        emoji_max_gap_seconds=6.0,
        emoji_reuse_spacing_seconds=15.0,
    )

    reused = [e for e in events if e.get("matched_word") == "amazing"]
    starts = sorted(e["start"] for e in reused)
    # All three occurrences are >=15s apart from each other, so all three
    # clear the reuse-spacing floor and pass 2 places every one of them.
    assert starts == [2.0, 20.0, 40.0]


def test_choose_emoji_events_pass_two_honours_reuse_spacing_floor():
    words = [
        {"word": f"w{i}", "start": float(i), "end": float(i) + 0.4}
        for i in range(60)
    ]
    # Same identity every 8s -- inside the default 15s reuse-spacing floor,
    # so pass 2 must skip most of these even though pass 1 alone leaves a
    # wide-open gap.
    candidates = [
        {"start": float(t), "emoji": "\U0001f929", "matched_word": "amazing"}
        for t in (2.0, 10.0, 18.0, 26.0, 34.0, 42.0, 50.0)
    ]

    events = choose_emoji_events(
        candidates,
        words,
        "PUNCHY",
        emoji_max_gap_seconds=6.0,
        emoji_reuse_spacing_seconds=15.0,
    )

    reused_starts = sorted(
        e["start"] for e in events if e.get("matched_word") == "amazing"
    )
    for earlier, later in zip(reused_starts, reused_starts[1:]):
        assert later - earlier >= 15.0


def test_choose_emoji_events_persistent_emoji_survives_being_blocklisted():
    # The persistent emoji is exempt from the blocklist (an explicit
    # profile choice outranks the retirement list) -- it never passes
    # through find_emoji()/the blocklist at all, since it's injected
    # directly from render_settings, not matched from the transcript.
    words = [{"word": "hi", "start": 1.0, "end": 1.4}]
    blocked_glyph = f"\\U000{DEFAULT_EMOJI_BLOCKLIST[0]}"

    events = choose_emoji_events(
        [],
        words,
        "PUNCHY",
        persistent_emoji={"enabled": True, "emoji": blocked_glyph},
    )

    persistent = [e for e in events if e.get("origin") == "persistent"]
    assert len(persistent) == 1
    assert persistent[0]["emoji"] == blocked_glyph
    # Round 6, item 2's advisor review: this survives find_emoji()'s
    # blocklist here, but emoji_overlay.download_emoji() now enforces the
    # same retirement list unconditionally -- without this flag reaching
    # that call, the event would still be built here and then silently
    # dropped one stage later. mode defaults to "fixed" when omitted, same
    # as add_persistent_emoji_to_selected_clips()'s own default.
    assert persistent[0]["allow_blocked"] is True


def test_choose_emoji_events_auto_mode_persistent_emoji_is_not_allow_blocked():
    # An "auto"-mode choice is already blocklist-safe by construction
    # (analyze.py's choose_persistent_emoji_for_clip /
    # neutral_persistent_emoji_fallback both filter against it) -- it must
    # not also carry the "fixed" override's bypass, or a future bug in that
    # selection logic would go uncaught by download_emoji()'s own check.
    words = [{"word": "hi", "start": 1.0, "end": 1.4}]

    events = choose_emoji_events(
        [],
        words,
        "PUNCHY",
        persistent_emoji={"enabled": True, "emoji": r"\U0001f600", "mode": "auto"},
    )

    persistent = [e for e in events if e.get("origin") == "persistent"]
    assert len(persistent) == 1
    assert persistent[0]["allow_blocked"] is False
