from render import CAPTION_SAFE_MARGIN_BOTTOM, OUTPUT_HEIGHT, clamp_caption_drag_position
from make_captions import caption_position_override_tag, effective_caption_margin_v


def test_no_override_returns_empty_string():
    assert caption_position_override_tag({}) == ""
    assert caption_position_override_tag({"caption_position_x": 0.5}) == ""
    assert caption_position_override_tag({"caption_position_y": 0.5}) == ""


def test_override_builds_ass_pos_tag_scaled_to_canvas():
    tag = caption_position_override_tag(
        {"caption_position_x": 0.5, "caption_position_y": 0.5}
    )
    assert tag == r"{\pos(540.0,960.0)}"


def test_override_clamps_out_of_range_fractions_to_the_safe_drag_zone():
    # Clamps all the way to the safe-zone bounds (not just 0/1080 and
    # 0/1920) -- this is the defensive render-side clamp, independent of
    # the GUI's own drag clamp, so a stale or hand-edited render_settings
    # value can never burn a caption into the platform-UI zone.
    tag = caption_position_override_tag(
        {"caption_position_x": 2.0, "caption_position_y": -1.0}
    )
    assert tag == r"{\pos(930.0,140.0)}"


def test_override_clamps_values_inside_0_1_but_outside_the_safe_zone():
    # 0.99 is a perfectly valid fraction of the canvas, but still inside
    # the unsafe bottom strip -- must still be pulled back to the floor.
    tag = caption_position_override_tag(
        {"caption_position_x": 0.5, "caption_position_y": 0.99}
    )
    assert tag == r"{\pos(540.0,1660.0)}"


def test_override_ignores_garbage_values():
    tag = caption_position_override_tag(
        {"caption_position_x": "nope", "caption_position_y": 0.5}
    )
    assert tag == ""


def test_effective_caption_margin_v_matches_the_default_with_no_override():
    # Signature-style briefs, round 3: this is the value that actually
    # governs caption position (a Dialogue line's own MarginV always beats
    # render.py's force_style) -- the old hardcoded 250 gave a real render
    # an anchor at ~0.87 of the canvas regardless of any setting.
    assert effective_caption_margin_v({}) == CAPTION_SAFE_MARGIN_BOTTOM


def test_effective_caption_margin_v_reflects_a_configured_caption_position_y():
    _x, expected_fraction_y = clamp_caption_drag_position(0.5, 0.68)
    expected = round(OUTPUT_HEIGHT - expected_fraction_y * OUTPUT_HEIGHT)
    assert effective_caption_margin_v({"caption_position_y": 0.68}) == expected
