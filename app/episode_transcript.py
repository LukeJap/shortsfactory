"""An episode's transcript, pasted in once, so the AI knows who says what.

Fan pages such as Fandom have the words of many episodes with the speaker's
name before each line and what is seen in [brackets]. The app only hears words,
not who says them. Each clip is found in the pasted text by the words the two
have in common, so the text needs no times in it.
"""

from __future__ import annotations

import hashlib
import re
from difflib import SequenceMatcher
from pathlib import Path

from pipeline_paths import WORK_DIR
from safe_io import write_text_atomic

FOLDER = WORK_DIR / "posts" / "transcripts"
FEWEST_LINES = 8  # fewer than this isn't an episode with names in it
SAME_WORDS = 0.35  # the right episode shares over 0.5, a wrong one under 0.15
SCENE_MAX_CHARS = 3600
_SAYS = re.compile(r"^([A-Z][^:\[\]]{0,40}?)\s*:\s+(\S.*)$")
_ACTION = re.compile(r"^[\[(].*[\])]$")
_SEEN = re.compile(r"\[[^\]]*\]")
# Fan pages number the background characters: "Incidental 41", "Fish #2".
_NUMBERED = re.compile(r"\b(?:Incidental|Fish|Citizen|Customer|Rest Home Citizen) ?#?\d+\b")
_FACTS = re.compile(r"(?i)airdate|episode|season|u\.s\. viewers|writer|director|previous|next|running time")


def _file(source: str) -> Path:
    name = re.sub(r"[^a-z0-9]+", "-", Path(source).stem.lower()).strip("-")[:60]
    return FOLDER / f"{name}-{hashlib.sha1(source.lower().encode()).hexdigest()[:6]}.txt"


def load(source: str) -> str:
    try:
        return _file(source).read_text(encoding="utf-8-sig") if source else ""
    except (OSError, UnicodeDecodeError):
        return ""


def save(source: str, text: str) -> None:
    """An empty text takes the transcript away again."""
    if text.strip():
        FOLDER.mkdir(parents=True, exist_ok=True)
        write_text_atomic(_file(source), text.strip() + "\n")
    else:
        _file(source).unlink(missing_ok=True)


def lines_of(text: str) -> list[tuple[str, str]]:
    """Who, and what they say. Actions on a line of their own have no name.
    The rest of a copied web page, such as its menus, is left out."""
    found = []
    for line in text.splitlines():
        line = _NUMBERED.sub("a fish" if "fish" in text.lower() else "a passer-by", line.strip())
        says = _SAYS.match(line[:1].upper() + line[1:])
        if says and not _FACTS.match(says[1]):
            found.append((says[1], says[2]))
        elif _ACTION.match(line) and len(line) > 12:
            found.append(("", line))
    return found


def problem_with(text: str) -> str:
    """Why a pasted text can't help, in words for the window."""
    if sum(1 for who, _ in lines_of(text) if who) >= FEWEST_LINES:
        return ""
    return "I can't find any names in this. It needs lines like \"Patrick: I can't count that high.\""


def _words(text: str) -> list[str]:
    return re.findall(r"[a-z0-9']+", _SEEN.sub(" ", text.lower().replace("’", "'")))


def scene(transcript: str, heard: list[str]) -> list[str]:
    """The part of an episode's transcript a clip is from, or nothing."""
    script = lines_of(transcript)
    said = _words(" ".join(heard))
    where = [(word, number) for number, (_, text) in enumerate(script) for word in _words(text)]
    if not where or not said:
        return []
    everything = [word for word, _ in where]
    best = (0, 0, 0)
    for start in range(0, len(everything), 20):
        stretch = everything[start : start + int(len(said) * 1.3) + 10]
        # One word in common means nothing. Two in a row does.
        same = [
            block for block in SequenceMatcher(None, stretch, said, autojunk=False).get_matching_blocks()
            if block.size >= 2
        ]
        shared = sum(block.size for block in same)
        if shared > best[0]:
            best = (shared, start + same[0].a, start + same[-1].a + same[-1].size - 1)
    shared, first, last = best
    if shared < SAME_WORDS * len(said):
        return []
    found, used = [], 0
    for who, text in script[where[first][1] : where[last][1] + 1]:
        used += len(text)
        if used > SCENE_MAX_CHARS:
            break
        found.append(f"{who}: {text}" if who else text)
    return found
