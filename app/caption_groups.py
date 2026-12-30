"""How words are grouped into captions, shared by the render and the preview."""

from __future__ import annotations

from collections.abc import Iterator, Sequence


LONGEST_PAUSE_IN_A_CAPTION = 1.0  # seconds


def _silence(before: dict, after: dict, removed: Sequence[tuple[float, float]]) -> float:
    """Seconds between two words, not counting footage that is cut out."""

    start = float(before.get("end", before.get("start", 0)))
    end = float(after.get("start", 0))
    return end - start - sum(
        max(0.0, min(end, cut_end) - max(start, cut_start)) for cut_start, cut_end in removed
    )


def caption_groups(
    words: list[dict], removed: Sequence[tuple[float, float]] = ()
) -> Iterator[list[dict]]:
    """Yield the words shown together: two, two, then three where they fall.

    A pause ends the caption early, or it would sit there through the silence
    showing a word nobody has said yet. `removed` is for words still timed in
    the original episode (the preview); the export's words already skip cuts.
    """

    index = 0
    shown = 0
    while index < len(words):
        group = words[index : index + (2 if shown % 3 != 2 else 3)]
        for i in range(1, len(group)):
            if _silence(group[i - 1], group[i], removed) > LONGEST_PAUSE_IN_A_CAPTION:
                group = group[:i]
                break
        yield group
        index += len(group)
        if any(str(word.get("word", "") or "").strip() for word in group):
            shown += len(group)


def caption_border(level: str) -> tuple[int, int]:
    """Outline and shadow, in final-video pixels, for a word's emphasis level."""

    return {"EXTREME": (12, 5), "IMPACT": (10, 4)}.get(level, (8, 4))
