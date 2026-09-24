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

ROOT = Path(__file__).resolve().parent.parent
TERMS_PATH = ROOT / "app" / "caption_guard_terms.json"
INCIDENT_LOG_PATH = ROOT / "output" / "caption_guard_incident.txt"

_WORD_RE = re.compile(r"[^a-z0-9' ]+")


class CaptionGuardViolation(Exception):
    """Raised when a caption cue's plain text matches a guarded term.

    str(exc) never contains the matched term or the cue's text -- only the
    clip, the cue's timestamp, and a pointer to the local incident file --
    so every caller can safely print the exception as-is.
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


def _write_incident(
    clip_label: str, cue_start: float, cue_end: float, text: str, matched_term: str
) -> None:
    try:
        INCIDENT_LOG_PATH.parent.mkdir(parents=True, exist_ok=True)
        with INCIDENT_LOG_PATH.open("a", encoding="utf-8") as incident_file:
            incident_file.write(
                f"clip={clip_label!r} cue={cue_start:.2f}s-{cue_end:.2f}s "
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
    matched = find_guarded_term(text, terms)
    if matched is None:
        return
    _write_incident(clip_label, cue_start, cue_end, text, matched)
    raise CaptionGuardViolation(
        f"Caption guard: a blocked term was found in clip {clip_label!r}, "
        f"cue at {cue_start:.2f}s-{cue_end:.2f}s. Render stopped before "
        f"burn-in. Flagged text was written to {INCIDENT_LOG_PATH} "
        "(not printed here)."
    )
