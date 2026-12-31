"""The text file beside each finished video, holding the words to post it with.

``short3.mp4`` gets ``short3.txt``. That file is the only copy: the "Ready to
post" window reads and writes it, and it can be opened in Notepad too. It also
keeps what is said in the video, so new words can be written later without
listening again.
"""

from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass, field
from pathlib import Path

import episode_transcript
import post_words
from pipeline_paths import ROOT, WORK_DIR
from post_words import ClipFacts, PostWords
from recap_intelligence.identity import parse_source_filename
from safe_io import write_json_atomic, write_text_atomic

BATCHES = ROOT / "batches"
# Which show each episode file is from. In a folder of its own because a batch
# puts every file directly in output/ back as it was.
SHOWS = WORK_DIR / "posts" / "shows.json"
HEADINGS = (
    ("title", "TITLE"),
    ("description", "DESCRIPTION"),
    ("comment", "COMMENT TO PIN"),
    ("other_titles", "OTHER TITLES"),
    ("about", "ABOUT THIS VIDEO"),
    ("lines", "WHAT IS SAID"),
)
RECAP, SHORT = "Recap", "Short"
SURE = 0.6  # misheard words mostly score 0.2 to 0.55, right ones above 0.8


@dataclass
class PostFile:
    path: Path
    words: PostWords = field(default_factory=PostWords)
    show: str = ""
    episode: str = ""
    source: str = ""  # the episode's file name
    start: str = ""
    end: str = ""
    kind: str = SHORT
    changed_by_hand: bool = False
    lines: list[str] = field(default_factory=list)
    unsure: list[str] = field(default_factory=list)  # see unsure_words

    @property
    def same_clip(self) -> tuple:
        # A Recap has no start and end, and one episode can have several, so
        # it goes by its script.
        script = hashlib.sha1("\n".join(self.lines).encode()).hexdigest()
        return (
            self.kind, self.source.lower(), self.start, self.end,
            script if self.kind == RECAP else "",
        )

    @property
    def facts(self) -> ClipFacts:
        names = post_words.people_named(" ".join(self.lines))
        return facts_of(self, self.show, self.episode, names)

    def save(self) -> None:
        about = [
            f"Show: {self.show}", f"Episode: {self.episode}", f"File: {self.source}",
            f"Start: {self.start}", f"End: {self.end}", f"Kind: {self.kind}",
            f"Changed by hand: {'yes' if self.changed_by_hand else 'no'}",
            f"May be misheard: {', '.join(self.unsure)}",
        ]
        parts = {
            "title": self.words.title,
            "description": self.words.description,
            "comment": self.words.comment,
            "other_titles": "\n".join(self.words.other_titles),
            "about": "\n".join(about),
            "lines": "\n".join(self.lines),
        }
        text = "\n\n".join(f"{heading}\n{parts[key].strip()}" for key, heading in HEADINGS)
        write_text_atomic(self.path, text + "\n")


def beside(video: Path) -> Path:
    return Path(video).with_suffix(".txt")


def load(path: Path) -> PostFile | None:
    """None when there is no file, or it isn't one of these."""
    try:
        text = Path(path).read_text(encoding="utf-8-sig")
    except (OSError, UnicodeDecodeError):
        return None
    parts = _split(text)
    if "title" not in parts:
        return None
    about = dict(
        (key.strip().lower(), value.strip())
        for key, _, value in (line.partition(":") for line in parts.get("about", "").splitlines())
    )
    return PostFile(
        Path(path),
        PostWords(
            " ".join(parts["title"].split()), parts.get("description", ""),
            parts.get("comment", ""), _lines(parts.get("other_titles", "")),
        ),
        show=about.get("show", ""), episode=about.get("episode", ""),
        source=about.get("file", ""), start=about.get("start", ""), end=about.get("end", ""),
        kind=about.get("kind", SHORT) or SHORT,
        changed_by_hand=about.get("changed by hand", "") == "yes",
        lines=_lines(parts.get("lines", "")),
        unsure=[word for word in about.get("may be misheard", "").split(", ") if word],
    )


def _lines(text: str) -> list[str]:
    return [line.strip() for line in text.splitlines() if line.strip()]


def _split(text: str) -> dict[str, str]:
    names = {heading: key for key, heading in HEADINGS}
    parts: dict[str, list[str]] = {}
    current: list[str] | None = None
    waiting = [heading for _, heading in HEADINGS]
    for line in text.splitlines():
        # In order, each once, so a description can't be mistaken for a heading.
        if line.strip() in waiting:
            heading = line.strip()
            waiting = waiting[waiting.index(heading) + 1 :]
            current = parts.setdefault(names[heading], [])
        elif current is not None:
            current.append(line)
    return {key: "\n".join(value).strip() for key, value in parts.items()}


# ------------------------------------------------- show and episode


def _saved_shows() -> dict:
    try:
        saved = json.loads(SHOWS.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return saved if isinstance(saved, dict) else {}


def remember_show(source: str, show: str) -> None:
    write_json_atomic(SHOWS, {**_saved_shows(), source.lower(): show})


def episode_name(source: str) -> str:
    """"s17e9b farmers market feud.mp4" is "Farmers Market Feud"."""
    name = parse_source_filename(source)["container_title"] or Path(source).stem
    name = re.sub(r"^[a-z](?=[ _-])", "", name)  # the b of s17e9b
    name = " ".join(re.sub(r"[_.]+", " ", name).split()).strip(" -")
    name = re.split(r"(?i)\b(?:1080p|720p|2160p|480p|web-?dl|web-?rip|bluray)\b", name)[0].strip()
    if not name or re.search(r"(?i)\brecording\b|\d{4}-\d{2}-\d{2}", name):
        return ""
    small = {"a", "an", "and", "at", "in", "of", "on", "the", "to"}
    return " ".join(
        word if not word.islower() else word if number and word in small else word.capitalize()
        for number, word in enumerate(name.split())
    )


def show_of(source: str, names: frozenset[str], heard: str) -> str:
    """The show an episode is from: what was typed before, or the AI's guess."""
    saved = _saved_shows()
    if source.lower() in saved:
        return str(saved[source.lower()])
    guess = post_words.guess_show(source, names, heard)
    if guess:
        remember_show(source, guess)
    return guess


# --------------------------------------------------- making the words


@dataclass
class Clip:
    """What the words are written from."""

    source: str
    start: str
    end: str
    lines: list[str]
    heard: str = ""  # the whole episode
    kind: str = SHORT
    show: str = ""
    episode: str = ""
    unsure: list[str] = field(default_factory=list)


def facts_of(clip: Clip | PostFile, show: str, episode: str, names: frozenset[str]) -> ClipFacts:
    told = clip.kind == RECAP
    scene = [] if told else episode_transcript.scene(
        episode_transcript.load(clip.source), clip.lines
    )
    if scene:
        names |= post_words.speakers(scene)
    return ClipFacts(
        clip.lines, show, episode, names,
        told=told, unsure=frozenset(clip.unsure), scene=tuple(scene),
    )


def make(clip: Clip, say=lambda _text: None, ai: bool = True) -> PostFile:
    """Writes the words. Nothing is saved until the video exists (attach).
    Without the AI they are ready at once, from the clip's own lines."""
    names = post_words.people_named(clip.heard or " ".join(clip.lines))
    episode = clip.episode or episode_name(clip.source)
    show = clip.show or (
        show_of(clip.source, names, clip.heard or " ".join(clip.lines)) if ai
        else str(_saved_shows().get(clip.source.lower(), ""))
    )
    if episode.lower() == show.lower():
        episode = ""
    facts = facts_of(clip, show, episode, names)
    words = post_words.write(facts, say=say) if ai else post_words.without_ai(facts)
    return PostFile(
        Path(), words, show, episode, clip.source, clip.start, clip.end, clip.kind,
        lines=clip.lines, unsure=clip.unsure,
    )


def attach(post: PostFile, video: Path) -> PostFile:
    """Saves the words beside ``video``. Words changed by hand for this same
    clip are used again instead, so exporting twice never loses them."""
    post.path = beside(video)
    for earlier in finished_posts():
        if earlier.changed_by_hand and earlier.same_clip == post.same_clip:
            post.words, post.changed_by_hand = earlier.words, True
            post.show, post.episode = earlier.show, earlier.episode
            break
    post.save()
    return post


def between(segments: list[dict], start: float, end: float) -> list[dict]:
    """The lines of an episode's transcript inside one clip."""
    return [
        line for line in segments
        if line["end"] > start + 0.2 and line["start"] < end - 0.2 and str(line["text"]).strip()
    ]


def unsure_words(segments: list[dict]) -> list[str]:
    """Words the listening step wasn't sure of, each with the word before it, so
    the same word heard clearly in another line isn't doubted. A line's first
    word often scores low even when it's right, and short ones don't spoil a title."""
    found = set()
    for line in segments:
        said = line.get("words") or []
        for before, doubtful in zip(said, said[1:]):
            word = post_words.bare(str(doubtful.get("word") or ""))
            if float(doubtful.get("probability", 1)) < SURE and len(word) >= 4:
                found.add(f"{post_words.bare(str(before.get('word') or ''))} {word}")
    return sorted(found)


def seconds(stamp: str) -> float:
    hours, minutes, rest = str(stamp).split(":")
    return int(hours) * 3600 + int(minutes) * 60 + float(rest)


def clip_from_transcript(source: str, start: str, end: str, transcript: Path) -> Clip:
    said = json.loads(Path(transcript).read_text(encoding="utf-8"))
    segments = said.get("segments") or []
    inside = between(segments, seconds(start), seconds(end))
    return Clip(
        source, start, end, [str(line["text"]).strip() for line in inside],
        unsure=unsure_words(inside),
        heard=" ".join(str(line.get("text") or "").strip() for line in segments),
    )


def recap_clip(folder: Path) -> Clip:
    """A Recap's words come from its script: the narrator, then what is heard."""
    script = json.loads((folder / "recap_script.json").read_text(encoding="utf-8"))
    about = json.loads((folder / "episode_identity.json").read_text(encoding="utf-8"))
    lines = [post_words.tidy(part.get("text")) for part in script["segments"]]
    return Clip(
        str((about.get("query") or {}).get("source_filename") or folder.name), "", "",
        [line for line in lines if line], kind=RECAP,
        show=str(about.get("title") or ""), episode=str(about.get("episode_title") or ""),
    )


def clip_of(video: Path) -> Clip | None:
    """What is known about a video finished before these files existed. A batch
    and a Recap wrote down where they came from; a single export didn't."""
    try:
        if video.name == "final_recap.mp4":
            return recap_clip(video.parent)
        batch = json.loads((video.parent / "_run" / "batch.json").read_text(encoding="utf-8"))
        for made in batch["clips"]:
            if made.get("video") and Path(made["video"]).name == video.name:
                return clip_from_transcript(
                    made["source_video"], made["start_timestamp"], made["end_timestamp"],
                    Path(batch["transcript"]),
                )
    except (OSError, ValueError, KeyError, TypeError):
        pass
    return None


def write_again(post: PostFile, say=lambda _text: None) -> PostWords:
    """New words for a video that already has some."""
    return post_words.write(post.facts, say=say, fresh=True)


def change_show(post: PostFile, show: str) -> None:
    """Puts another show name in the titles, the description and its hashtags."""
    old, new = (f" | {name.strip()}" if name.strip() else "" for name in (post.show, show))

    def renamed(title: str) -> str:
        if not old or not title.endswith(old):
            return title
        plain = title[: -len(old)]
        return plain + new if len(plain + new) <= post_words.TITLE_MAX_CHARS else plain

    post.words.title = renamed(post.words.title)
    post.words.other_titles = [renamed(title) for title in post.words.other_titles]
    # Only the show's own line and hashtag. The rest may have been typed by hand.
    text = post.words.description
    for part in (post_words.source_line, post_words.show_tag):
        was, now = part(post.show, post.episode), part(show, post.episode)
        if was and was in text:
            text = text.replace(was, now)
        elif now and part is post_words.source_line and "#shorts" in text:
            text = text.replace("#shorts", f"{now}\n\n#shorts", 1)
        elif now and "#shorts" in text:
            text = text.replace("#shorts", f"#shorts {now}", 1)
    post.words.description = text.strip()
    post.show = show.strip()
    if post.source:
        remember_show(post.source, post.show)


def change_show_everywhere(post: PostFile, show: str) -> None:
    """A wrong guess is wrong for every video of that episode, so fix them all.
    Ones already given another show by hand are left alone."""
    was = post.show
    others = [
        other for other in finished_posts()
        if post.source and other.source.lower() == post.source.lower()
        and other.show == was and other.path != post.path
    ]
    for each in (post, *others):
        change_show(each, show)
        each.save()


# --------------------------------------------------- finished videos


def finished_videos() -> list[Path]:
    """Every finished Short and Recap still in the app's folders, newest first."""
    found = [
        *BATCHES.glob("*/*.mp4"),
        *(WORK_DIR / "rendered").glob("short*.mp4"),
        *WORK_DIR.glob("*/final_recap.mp4"),
    ]
    found = [path for path in found if path.name != "short1_captioned.mp4"]
    return sorted(found, key=lambda path: path.stat().st_mtime, reverse=True)


def finished_posts() -> list[PostFile]:
    posts = (load(beside(video)) for video in finished_videos())
    return [post for post in posts if post is not None]
