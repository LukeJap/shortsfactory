"""How words are grouped into captions, shared by the render and the preview."""

from __future__ import annotations

from collections.abc import Iterator


def caption_groups(words: list[dict]) -> Iterator[list[dict]]:
    """Yield the words shown together: two, two, then three where they fall."""

    index = 0
    shown = 0
    while index < len(words):
        group = words[index : index + (2 if shown % 3 != 2 else 3)]
        yield group
        index += len(group)
        if any(str(word.get("word", "") or "").strip() for word in group):
            shown += len(group)


def caption_border(level: str) -> tuple[int, int]:
    """Outline and shadow, in final-video pixels, for a word's emphasis level."""

    return {"EXTREME": (12, 5), "IMPACT": (10, 4)}.get(level, (8, 4))
