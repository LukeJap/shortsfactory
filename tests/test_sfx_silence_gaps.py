"""Round 7, item 3: SFX must not leave a long wordless stretch empty.

Repro: the "Feud for Food" clip had no SFX until 21.1s. Every SFX source is
anchored on a word or a planned visual event, so a wordless stretch produced no
candidate. silence_gap_candidates() adds fills, outside select_events()'s cap.
"""
import sfx_engine
from sfx_engine import SILENCE_GAP_SECONDS, silence_gap_candidates


def _event(start, length=0.4):
    return {"start": start, "end": start + length}


def _largest_gap(events, span_start, span_end):
    ordered = sorted(
        [(e["start"], e["end"]) for e in events], key=lambda pair: pair[0]
    )
    cursor, largest = span_start, 0.0
    for begin, finish in ordered:
        largest = max(largest, begin - cursor)
        cursor = max(cursor, finish)
    return max(largest, span_end - cursor)


def test_wordless_opening_gets_fills_that_bound_the_gap():
    events = [_event(21.1), _event(25.2), _event(29.0), _event(31.5), _event(37.5)]

    fills = silence_gap_candidates(events, 0.0, 40.0)

    assert fills, "the 21s opening must be covered"
    assert all(f["start"] < 21.1 for f in fills)
    assert _largest_gap(events + fills, 0.0, 40.0) <= SILENCE_GAP_SECONDS


def test_tail_and_middle_gaps_are_covered_too():
    events = [_event(1.0), _event(20.0)]

    fills = silence_gap_candidates(events, 0.0, 40.0)

    assert _largest_gap(events + fills, 0.0, 40.0) <= SILENCE_GAP_SECONDS
    assert any(1.4 < f["start"] < 20.0 for f in fills)
    assert any(f["start"] > 20.4 for f in fills)


def test_no_fill_when_events_already_cover_the_span():
    events = [_event(t) for t in (2.0, 7.0, 12.0, 17.0, 22.0)]

    assert silence_gap_candidates(events, 0.0, 24.0) == []


def test_empty_event_list_fills_the_whole_span():
    fills = silence_gap_candidates([], 0.0, 30.0)

    assert _largest_gap(fills, 0.0, 30.0) <= SILENCE_GAP_SECONDS


def test_fill_snaps_to_a_scene_cut_only_within_the_slack_that_keeps_the_bound():
    events = [_event(30.0)]
    # 30s opening -> 4 anchors at 6s steps; slack is 0 when step == max_gap, so
    # a cut near an anchor must NOT move it and break the bound.
    tight = silence_gap_candidates(events, 0.0, 34.0, scene_cuts=[5.5, 11.2, 17.9, 23.8])
    assert _largest_gap(events + tight, 0.0, 34.0) <= SILENCE_GAP_SECONDS

    # 22s opening -> 3 anchors at 5.5s steps; slack (6-5.5)/2 = 0.25s.
    events = [_event(22.0)]
    fills = silence_gap_candidates(events, 0.0, 26.0, scene_cuts=[5.6, 40.0])
    snapped = [f for f in fills if f["recipe"] == "silence_gap" and "scene change" in f["reason"]]
    assert [f["start"] for f in snapped] == [5.6]
    assert snapped[0]["category"] == "whoosh"
    assert _largest_gap(events + fills, 0.0, 26.0) <= SILENCE_GAP_SECONDS


def test_fixed_interval_fill_is_a_light_pop_and_carries_the_time_basis():
    fills = silence_gap_candidates([_event(20.0)], 0.0, 22.0, time_basis="final_output")

    assert fills and all(f["category"] == "pop" for f in fills)
    assert all(f["time_basis"] == "final_output" for f in fills)
    assert all("fixed interval" in f["reason"] for f in fills)


def test_fills_are_valid_candidates_for_prepare_events_shape():
    fill = silence_gap_candidates([], 0.0, 20.0)[0]

    for key in ("start", "end", "category", "label", "score", "source_event_type",
                "recipe", "trigger", "stack_id", "hero", "time_basis"):
        assert key in fill
    assert fill["end"] > fill["start"]


def test_scene_cuts_are_ignored_when_the_plan_describes_a_different_timeline(monkeypatch):
    monkeypatch.setattr(
        sfx_engine, "read_json", lambda _path: {"duration_seconds": 66.4, "cuts": [2.7, 4.1]}
    )
    assert sfx_engine.scene_cuts_for_span(40.0) == []
    assert sfx_engine.scene_cuts_for_span(66.0) == [2.7, 4.1]
    monkeypatch.setattr(sfx_engine, "read_json", lambda _path: {})
    assert sfx_engine.scene_cuts_for_span(40.0) == []
