"""Round 7, item 3: motion / visual-FX beats for stretches with no words.

Repro: the "Feud for Food" clip had no motion event until 21.05s, and
frames at 2s/6s/10s showed nothing but the persistent title and emoji.
"""
import smart_motion
from silence_gaps import SILENCE_GAP_SECONDS, silence_gap_anchors
from smart_motion import silence_gap_motion_events


def _event(start, end=None):
    return {"start": start, "end": end if end is not None else start + 0.8}


def _largest_gap(events, duration):
    ordered = sorted((e["start"], e["end"]) for e in events)
    cursor, largest = 0.0, 0.0
    for begin, finish in ordered:
        largest = max(largest, begin - cursor)
        cursor = max(cursor, finish)
    return max(largest, duration - cursor)


def test_wordless_opening_gets_motion_that_bounds_the_gap():
    events = [_event(21.05, 22.2), _event(25.17, 26.3), _event(29.0), _event(31.46), _event(37.48)]

    fills = silence_gap_motion_events(events, 40.0, [], "PUNCHY")

    assert fills and all(f["start"] < 21.05 for f in fills)
    assert _largest_gap(events + fills, 40.0) <= SILENCE_GAP_SECONDS + 1.1


def test_fill_is_a_gentle_slow_push_within_the_video():
    fills = silence_gap_motion_events([_event(30.0)], 33.0, [], "MAXIMUM")

    assert fills
    for fill in fills:
        assert fill["movement"] == "slow_push"
        assert fill["source"] == "silence_gap"
        assert fill["zoom"] <= 1.06
        assert 0.0 <= fill["start"] < fill["end"] <= 33.0


def test_no_fill_when_motion_already_covers_the_video():
    events = [_event(t) for t in (1.0, 6.0, 11.0, 16.0, 21.0)]

    assert silence_gap_motion_events(events, 24.0, [], "PUNCHY") == []


def test_scene_cut_is_preferred_when_it_keeps_the_bound():
    fills = silence_gap_motion_events([_event(22.0)], 24.0, [5.6], "PUNCHY")

    assert any("scene change" in f["reason"] for f in fills)


def test_fills_are_accepted_by_the_zoompan_expression_builders():
    fills = silence_gap_motion_events([_event(30.0)], 33.0, [], "PUNCHY")
    events = sorted(fills + [_event(30.0, 30.8) | {"zoom": 1.1, "movement": "punch_in"}], key=lambda e: e["start"])

    for build in (smart_motion.zoom_expression, smart_motion.x_expression, smart_motion.y_expression):
        assert isinstance(build(events, 30.0), str)


def test_anchor_geometry_edge_cases():
    assert silence_gap_anchors([], 0.0, 5.0) == []  # shorter than the bound
    assert silence_gap_anchors([{"start": 0.0, "end": 30.0}], 0.0, 30.0) == []
    (anchor, scene_anchored), = silence_gap_anchors([], 0.0, 11.0)
    assert abs(anchor - 5.5) < 1e-9 and scene_anchored is False
