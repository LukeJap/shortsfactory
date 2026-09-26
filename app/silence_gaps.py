"""Shared silence-coverage geometry for the SFX and motion planners.

Round 7, item 3: a clip may start on silence, but it must still carry effects.
Every planner's normal sources are anchored on a word or a planned event, so a
stretch with none produces no candidate. This module only answers "where do
fills go"; each planner builds its own event shape around the answer.
"""
from __future__ import annotations

import math

SILENCE_GAP_SECONDS = 6.0


def _as_float(value: object, default: float = 0.0) -> float:
    try:
        return float(value)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return default


def silence_gap_anchors(
    events: list[dict],
    span_start: float,
    span_end: float,
    *,
    scene_cuts: list[float] | None = None,
    max_gap: float = SILENCE_GAP_SECONDS,
) -> list[tuple[float, bool]]:
    """(time, scene_anchored) for every fill needed so that no stretch of
    [span_start, span_end] longer than max_gap is left without an event.
    Opening and tail count as stretches. Each long stretch gets evenly spaced
    anchors; an anchor snaps to the nearest scene cut within the slack that
    keeps the max_gap bound (zero slack when the step already equals max_gap),
    otherwise it stays at its fixed interval."""
    ordered = sorted(
        (
            _as_float(event.get("start", 0.0)),
            _as_float(event.get("end", event.get("start", 0.0))),
        )
        for event in events
    )
    stretches: list[tuple[float, float]] = []
    cursor = span_start
    for begin, finish in ordered:
        if begin - cursor > max_gap:
            stretches.append((cursor, begin))
        cursor = max(cursor, finish)
    if span_end - cursor > max_gap:
        stretches.append((cursor, span_end))

    cuts = sorted(scene_cuts or [])
    anchors_out: list[tuple[float, bool]] = []
    for begin, finish in stretches:
        length = finish - begin
        count = math.ceil(length / max_gap) - 1
        step = length / (count + 1)
        slack = max(0.0, (max_gap - step) / 2.0)
        for number in range(1, count + 1):
            anchor = begin + step * number
            nearby = [
                cut
                for cut in cuts
                if abs(cut - anchor) <= slack and begin + 0.3 < cut < finish - 0.3
            ]
            if nearby:
                anchors_out.append((min(nearby, key=lambda cut: abs(cut - anchor)), True))
            else:
                anchors_out.append((anchor, False))
    return anchors_out
