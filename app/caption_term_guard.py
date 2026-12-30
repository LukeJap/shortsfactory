"""
Round 5, item 4 (docs/briefs/brief-signature-style-round5.md) -- a caption
safety guard, not a style feature, and it doesn't wait behind one.

A cached transcript for s17e9b farmers market feud.mp4 contains a Whisper
mistranscription that produces a racial slur where the dialogue is almost
certainly "neighbor". In a pipeline that burns text onto video and is
headed toward automated publishing, this is the one defect class that
cannot be corrected after the fact -- so this checks every caption cue's
plain text against a small term list before any burn-in, and STOPS the
render on a match. Not a log warning: logs do not get read in a batch of
ten (CLAUDE.md's own "degrade, never abort" policy is deliberately
overridden here -- a blocked term is the one thing worth aborting a clip
over).

Round 6, item 1 (docs/briefs/brief-signature-style-round6.md): the same
cached transcript that captions read is also what analyze.py's ranking and
titling prompts read, and `transcript_corrections.json` only ever patches
`output/subtitles.json` -- never that cache. A generated title is a worse
surface than a caption: it becomes the persistent on-screen title, the
output filename, and (once Phase B exists) the uploaded video's own title
and description -- the thing YouTube indexes and a viewer sees before
pressing play. `check_generated_text()` and `record_guarded_term_incident()`
generalize this same guard to those fields, reusing the one term list and
one incident log rather than standing up a second checker. Titling gets
"reject and regenerate" instead of "stop": `record_guarded_term_incident()`
lets a caller discard a blocked title/hook and retry through machinery that
already exists (analyze.py's titling retry), so a blocked term costs one
candidate, not the run. A field with no retry path (the persistent title,
the output filename) still calls `check_generated_text()` and stops that
one clip, the same "cost the candidate, not the run" outcome by a different
mechanism.

The term list lives in its own file (caption_guard_terms.json, next to
this module), never in profiles/ or render_settings.json, so it is never
hashed into profile_hash or echoed into batch.json. Nothing in this module
prints a matched term to stdout/stderr -- a batch log is a shared
terminal. The full matched text goes to a local incident file instead
(output/caption_guard_incident.txt, gitignored along with the rest of
output/), for whoever is debugging the failure to open deliberately.
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from pipeline_paths import WORK_DIR

ROOT = Path(__file__).resolve().parent.parent
TERMS_PATH = ROOT / "app" / "caption_guard_terms.json"
INCIDENT_LOG_PATH = WORK_DIR / "caption_guard_incident.txt"

_WORD_RE = re.compile(r"[^a-z0-9' ]+")


class CaptionGuardViolation(Exception):
    """Raised when a piece of pipeline text matches a guarded term -- a
    caption cue originally, now any field routed through
    check_generated_text() (round 6, item 1).

    str(exc) never contains the matched term or the flagged text -- only the
    clip, the field/location, and a pointer to the local incident file -- so
    every caller can safely print the exception as-is.
    """


def load_guarded_terms() -> list[str]:
    try:
        data = json.loads(TERMS_PATH.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return []
    terms = data.get("terms", []) if isinstance(data, dict) else []
    return [str(term).strip().lower() for term in terms if str(term).strip()]


def find_guarded_term(text: str, terms: list[str] | None = None) -> str | None:
    """Whole-word, case-insensitive match against the guarded term list.
    Returns the matched term, or None -- callers other than
    check_caption_text() are responsible for not printing what this
    returns to a shared terminal."""
    if terms is None:
        terms = load_guarded_terms()
    if not terms:
        return None
    normalized = " " + _WORD_RE.sub(" ", text.lower()) + " "
    for term in terms:
        if f" {term} " in normalized:
            return term
    return None


def record_guarded_term_incident(
    *, clip_label: str, field: str, location: str, text: str, matched_term: str
) -> None:
    """Append the full matched text to the local incident file. Never
    raises, never prints -- the one place in this module allowed to hold
    the actual flagged text, so every other caller can log a bare "blocked
    term" message and point here instead of repeating the text itself.
    Exposed directly (not only via check_generated_text) for round 6's
    "reject and regenerate" callers -- analyze.py's titling retry -- which
    need the incident recorded but must not raise, since a blocked title
    should cost one candidate, not the run."""
    try:
        INCIDENT_LOG_PATH.parent.mkdir(parents=True, exist_ok=True)
        with INCIDENT_LOG_PATH.open("a", encoding="utf-8") as incident_file:
            incident_file.write(
                f"clip={clip_label!r} field={field!r} location={location} "
                f"term={matched_term!r} text={text!r}\n"
            )
    except OSError:
        pass  # The abort itself must not be lost over a logging failure.


def check_caption_text(
    text: str,
    *,
    clip_label: str,
    cue_start: float,
    cue_end: float,
    terms: list[str] | None = None,
) -> None:
    """Raises CaptionGuardViolation on a hit; returns normally otherwise."""
    check_generated_text(
        text,
        clip_label=clip_label,
        field="caption",
        location=f"{cue_start:.2f}s-{cue_end:.2f}s",
        terms=terms,
    )


def check_generated_text(
    text: str,
    *,
    clip_label: str,
    field: str,
    location: str = "",
    terms: list[str] | None = None,
) -> None:
    """Round 6, item 1: the same whole-word check as check_caption_text(),
    generalized past captions -- for a field with no retry path (the
    persistent title, the output filename), stopping this one clip is the
    only available "cost the candidate, not the run" move. A field that
    *can* retry (a title/hook still being generated) should call
    find_guarded_term() + record_guarded_term_incident() directly instead,
    the way analyze.py's titling acceptance does, since raising here would
    abort the whole run rather than just that candidate.

    Raises CaptionGuardViolation on a hit; returns normally otherwise."""
    matched = find_guarded_term(text, terms)
    if matched is None:
        return
    record_guarded_term_incident(
        clip_label=clip_label, field=field, location=location, text=text, matched_term=matched
    )
    where = f", {location}" if location else ""
    raise CaptionGuardViolation(
        f"Term guard: a blocked term was found in clip {clip_label!r}, "
        f"field {field!r}{where}. Stopped before use. Flagged text was "
        f"written to {INCIDENT_LOG_PATH} (not printed here)."
    )
