"""
STEP 7 of the render pipeline: builds the karaoke-style ASS caption file
(word-by-word highlighting, semantic emphasis sizing/color/pop) and picks
the sparse set of emoji reaction events for the clip (choose_emoji_events()),
writing output/captions.ass and output/emoji_events.json. Also owns the
caption block position override (\\pos() tag, clamped to the safe drag
range shared with the GUI preview -- see caption_position_override_tag()
and render.py's clamp_caption_drag_position()) and the merge logic that
carries a manually-dragged emoji position/content forward across a
re-render (apply_emoji_position_overrides()). Note: a Dialogue line's own
MarginV always wins over render.py's force_style (a per-event override
beats the style it modifies) -- so the position actually burned comes from
this file's effective_caption_margin_v(), not force_style. See that
function's docstring for the round-3 history of getting this backwards.
"""

from __future__ import annotations

import json
import math
import re
import sys
import zlib
from pathlib import Path

try:
    from .visual_emphasis import (
        DEFAULT_ENERGY,
        VISUAL_EDIT_PLAN_PATH,
        build_visual_edit_plan,
        classify_word,
        energy_profile,
        load_render_settings,
        normalize_energy,
        write_visual_edit_plan,
    )
except ImportError:
    from visual_emphasis import (
        DEFAULT_ENERGY,
        VISUAL_EDIT_PLAN_PATH,
        build_visual_edit_plan,
        classify_word,
        energy_profile,
        load_render_settings,
        normalize_energy,
        write_visual_edit_plan,
    )

try:
    from .emoji_overlay import (
        coerce_emoji_fraction,
        coerce_emoji_scale,
        DEFAULT_EMOJI_BLOCKLIST,
        emoji_filename,
        emoji_pixel_to_fraction,
        event_default_position_px,
        normalize_emoji,
        normalized_emoji_identity,
    )
except ImportError:
    from emoji_overlay import (
        coerce_emoji_fraction,
        coerce_emoji_scale,
        DEFAULT_EMOJI_BLOCKLIST,
        emoji_filename,
        emoji_pixel_to_fraction,
        event_default_position_px,
        normalize_emoji,
        normalized_emoji_identity,
    )

try:
    from .caption_term_guard import CaptionGuardViolation, check_caption_text
except ImportError:
    from caption_term_guard import CaptionGuardViolation, check_caption_text

try:
    from .render import (
        CAPTION_SAFE_MARGIN_LEFT,
        CAPTION_SAFE_MARGIN_RIGHT,
        OUTPUT_HEIGHT,
        OUTPUT_WIDTH,
        caption_anchor_y_px,
        clamp_caption_drag_position,
        content_band_y_px,
    )
except ImportError:
    from render import (
        CAPTION_SAFE_MARGIN_LEFT,
        CAPTION_SAFE_MARGIN_RIGHT,
        OUTPUT_HEIGHT,
        OUTPUT_WIDTH,
        caption_anchor_y_px,
        clamp_caption_drag_position,
        content_band_y_px,
    )

try:
    from .timeline_mapping import (
        keep_segments,
        load_json,
        map_source_interval_to_tight,
        map_tight_interval_to_final,
    )
except ImportError:
    from timeline_mapping import (
        keep_segments,
        load_json,
        map_source_interval_to_tight,
        map_tight_interval_to_final,
    )

try:
    from .editor_asset_plan import (
        clips_of_kind,
        editor_plan_context_matches,
        load_editor_asset_plan,
    )
except ImportError:
    from editor_asset_plan import (
        clips_of_kind,
        editor_plan_context_matches,
        load_editor_asset_plan,
    )

try:
    from .pipeline_paths import (
        CAPTIONS_PATH as OUTPUT_PATH,
        COMBINED_EDIT_PLAN_PATH,
        EMOJI_EVENTS_PATH as EMOJI_OUTPUT_PATH,
        SUBTITLES_PATH as INPUT_PATH,
        TEMPORAL_EDIT_PLAN_PATH,
    )
except ImportError:
    from pipeline_paths import (
        CAPTIONS_PATH as OUTPUT_PATH,
        COMBINED_EDIT_PLAN_PATH,
        EMOJI_EVENTS_PATH as EMOJI_OUTPUT_PATH,
        SUBTITLES_PATH as INPUT_PATH,
        TEMPORAL_EDIT_PLAN_PATH,
    )


ROOT = Path(__file__).resolve().parent.parent

EMOJI_DIR = ROOT / "assets" / "emoji"


# ============================================================
# SETTINGS
# ============================================================

MIN_WORDS = 2
MAX_WORDS = 3

FONT_SIZE = 78

# CORRECTED (signature-style briefs, round 3): a comment used to sit here
# claiming render.py's force_style='...MarginV=...' "completely overrides"
# a Dialogue line's own per-line MarginV. That is backwards. In ASS/libass,
# a non-zero per-event MarginV always wins over the style -- and force_style
# only edits the *style*, so it can never touch a per-event override. This
# file hardcoded a Dialogue-line MarginV of 250 on every render, which was
# therefore the value actually used, silently ignoring both render.py's
# CAPTION_SAFE_MARGIN_BOTTOM default and any caption_position_y override.
# Measured effect: 250 gave a caption anchor at ~0.87 of the canvas, not the
# intended ~0.6875 default or a configured caption_position_y.
#
# Fixed by computing the per-line/style MarginV from render.py's own
# caption_anchor_y_px(render_settings) at write time (see main(), below) --
# the same function emoji placement already trusts as "where captions
# actually are". Style and Dialogue lines now agree with it by
# construction, not by coincidence. See default_caption_margin_v() and
# effective_caption_margin_v().

# Only two caption colors.
WHITE = "&H00FFFFFF"
YELLOW = "&H0000FFFF"

INLINE_WHITE = r"\c&HFFFFFF&"
INLINE_YELLOW = r"\c&H00FFFF&"

INLINE_ACCENTS = {
    "bone": r"\c&HD8E8F3&",
    "cold": r"\c&HFFD56D&",
    "danger": r"\c&H5050E8&",
    "green": r"\c&H63D978&",
    "magenta": r"\c&HD65CFF&",
    "warm": r"\c&H49B8FF&",
}

CAPTION_SIZES = {
    "LOW": {
        "NORMAL": FONT_SIZE,
        "EMPHASIS": 86,
        "IMPACT": 98,
        "EXTREME": 110,
    },
    "PUNCHY": {
        "NORMAL": FONT_SIZE,
        "EMPHASIS": 96,
        "IMPACT": 116,
        "EXTREME": 142,
    },
    "MAXIMUM": {
        "NORMAL": 82,
        "EMPHASIS": 112,
        "IMPACT": 146,
        "EXTREME": 178,
    },
}

CAPTION_POP_TAGS = {
    "NORMAL": "",
    "EMPHASIS": (
        r"\fscx92\fscy92"
        r"\t(0,110,\fscx108\fscy108)"
        r"\t(110,230,\fscx100\fscy100)"
    ),
    "IMPACT": (
        r"\fscx82\fscy82"
        r"\t(0,95,\fscx122\fscy122)"
        r"\t(95,260,\fscx100\fscy100)"
    ),
    "EXTREME": (
        r"\fscx70\fscy70"
        r"\frz-3"
        r"\t(0,85,\fscx142\fscy142\frz2)"
        r"\t(85,290,\fscx100\fscy100\frz0)"
    ),
}



# ============================================================
# EMOJI ASSOCIATIONS
# ============================================================
#
# These are Unicode codepoints written as Python escapes so
# Windows encoding cannot corrupt them.
#
# We intentionally keep this list relatively small.
# Emojis themselves are rendered separately as PNG images.
#

EMOJI_MAP = {
    "crazy": r"\U0001f92f",
    "insane": r"\U0001f92f",
    "insanity": r"\U0001f92f",

    "weird": r"\U0001f928",
    "strange": r"\U0001f928",
    "odd": r"\U0001f928",

    "shocking": r"\U0001f632",
    "shocked": r"\U0001f632",
    "surprising": r"\U0001f632",
    "surprise": r"\U0001f632",

    "wow": r"\U0001f62e",
    "omg": r"\U0001f62d",

    "funny": r"\U0001f602",
    "laugh": r"\U0001f602",
    "laughing": r"\U0001f602",

    "love": r"\u2764\ufe0f",
    "loved": r"\u2764\ufe0f",

    "fire": r"\U0001f525",
    "hot": r"\U0001f525",

    "dead": r"\U0001f480",
    "died": r"\U0001f480",
    "dying": r"\U0001f480",

    "money": r"\U0001f4b0",
    "rich": r"\U0001f4b0",

    "phone": r"\U0001f4f1",
    "computer": r"\U0001f4bb",
    "internet": r"\U0001f310",
    "online": r"\U0001f310",
    "video": r"\U0001f3a5",
    "music": r"\U0001f3b5",
    "game": r"\U0001f3ae",

    "danger": r"\u26a0\ufe0f",
    "dangerous": r"\u26a0\ufe0f",
    "warning": r"\u26a0\ufe0f",

    "problem": r"\U0001f6a8",
    "trouble": r"\U0001f6a8",

    "fight": r"\U0001f4a5",
    "attack": r"\U0001f4a5",
    "explode": r"\U0001f4a5",
    "explosion": r"\U0001f4a5",

    "secret": r"\U0001f92b",

    "think": r"\U0001f914",
    "thought": r"\U0001f4ad",

    "happy": r"\U0001f60a",
    "sad": r"\U0001f622",
    "angry": r"\U0001f621",
    "mad": r"\U0001f621",
    "scared": r"\U0001f628",
    "afraid": r"\U0001f628",

    "confused": r"\U0001f635",
    "confusing": r"\U0001f635",

    "awkward": r"\U0001f633",
    "embarrassed": r"\U0001f633",

    "look": r"\U0001f440",
    "looked": r"\U0001f440",
    "see": r"\U0001f440",
    "saw": r"\U0001f440",

    "listen": r"\U0001f442",
    "heard": r"\U0001f442",
    "hear": r"\U0001f442",

    "stop": r"\U0001f6d1",
    "wait": r"\u270b",

    "fast": r"\u26a1",
    "slow": r"\U0001f422",

    "true": r"\u2705",
    "right": r"\u2705",
    "wrong": r"\u274c",
    "never": r"\U0001f6ab",

    # Common story / reaction vocabulary.
    "old": r"\U0001f4fc",
    "older": r"\U0001f4fc",
    "ancient": r"\U0001f3db\ufe0f",
    "house": r"\U0001f3e0",
    "home": r"\U0001f3e0",
    "car": r"\U0001f697",
    "drive": r"\U0001f697",
    "door": r"\U0001f6aa",
    "run": r"\U0001f3c3",
    "running": r"\U0001f3c3",
    "big": r"\U0001f4a5",
    "huge": r"\U0001f4a5",
    "tiny": r"\U0001f90f",
    "small": r"\U0001f90f",
    "time": r"\u23f0",
    "night": r"\U0001f319",
    "dark": r"\U0001f311",
    "light": r"\U0001f4a1",
    "idea": r"\U0001f4a1",
    "remember": r"\U0001f9e0",
    "forgot": r"\U0001f9e0",
    "forget": r"\U0001f9e0",
    "yes": r"\u2705",
    "no": r"\u274c",
}


# Intentional sparse placement.
#
# We choose emoji moments after scanning the full transcript rather
# than randomly deciding caption-by-caption.
MIN_EMOJI_EVENTS = 1
MAX_EMOJI_EVENTS = 3
MIN_EMOJI_SPACING_SECONDS = 4.5
EMOJI_DURATION_SECONDS = 1.50

# Coverage-guarantee defaults (profiles/signature.json's emoji_max_gap_seconds
# / emoji_duration_seconds override these). Rather than a fixed event count,
# the real floor is "never more than this many seconds without an emoji on
# screen" -- see choose_emoji_events()'s `required` calculation.
DEFAULT_EMOJI_MAX_GAP_SECONDS = 6.0

# How soon the *same* emoji identity may reappear once choose_emoji_events()'s
# reuse pass (pass 2, see the "two-pass selection" comment there) is allowed
# to run. Overridable via render_settings' "emoji_reuse_spacing_seconds".
DEFAULT_EMOJI_REUSE_SPACING_SECONDS = 15.0

# There is deliberately no hard-coded fallback emoji list here. Round 7,
# item 2: the old four-glyph rotation was an implementation detail vetoing an
# editorial decision -- retiring one of its members (1f632 was the most-used
# glyph in the round 6 batch) was refused to avoid a `% len` divide-by-zero.
# The fallback is not an edge case, it is the common path, so it now draws
# from the local reaction assets (the meme-style images the reference video
# uses, curated by deleting files -- reliable since round 6's download
# refusal) minus the blocklist. See fallback_reaction_pool().

# DEFAULT_EMOJI_BLOCKLIST and normalized_emoji_identity() now live in
# emoji_overlay.py (round 6, item 2: download_emoji() needs them to make a
# deleted cached PNG stay deleted, and this module already imports from
# emoji_overlay.py, not the other way around) -- imported above, re-exported
# here under their original names so nothing else in this codebase or its
# tests has to change. Enforced at candidate build time in find_emoji()/
# find_local_reaction_asset() below, not at render time, so a blocked word
# simply produces no candidate and the selector moves on to the next word;
# see emoji_overlay.download_emoji() for the second enforcement point, at
# fetch/cache time.


def resolve_emoji_blocklist(render_settings: dict) -> frozenset[str]:
    """Merge the repo-level default retirement list with a profile's own
    additions (render_settings' "emoji_blocklist"). Entries are compared
    case-insensitively against either a normalized codepoint sequence or a
    local reaction asset's filename stem -- see find_emoji()."""

    entries = list(DEFAULT_EMOJI_BLOCKLIST)

    extra = render_settings.get("emoji_blocklist")
    if isinstance(extra, list):
        entries.extend(str(item) for item in extra)

    return frozenset(
        entry.strip().lower()
        for entry in entries
        if str(entry).strip()
    )

LOCAL_ASSET_EXTENSIONS = {
    ".gif",
    ".png",
}

CODEPOINT_ASSET_RE = re.compile(
    r"^[0-9a-f]+(?:-[0-9a-f]+)*$",
    re.IGNORECASE,
)

ASSET_DESCRIPTION_STOPWORDS = {
    "joe",
}

ASSET_TRIGGER_ALIASES = {
    "ai": {
        "ai",
        "bot",
        "computer",
        "internet",
        "online",
        "robot",
    },
    "baby": {
        "baby",
        "child",
        "kid",
    },
    "boo": {
        "afraid",
        "boo",
        "scare",
        "scared",
        "spooky",
    },
    "cathink": {
        "confused",
        "think",
        "thinking",
        "thought",
        "wonder",
    },
    "dead": {
        "dead",
        "died",
        "dying",
        "rough",
    },
    "discombobulater": {
        "confused",
        "confusing",
        "discombobulated",
        "weird",
    },
    "ermwhatthesigma": {
        "confused",
        "erm",
        "sigma",
        "what",
        "weird",
    },
    "hahah": {
        "funny",
        "haha",
        "laugh",
        "laughing",
        "lol",
    },
    "joesad": {
        "cry",
        "sad",
        "sorry",
        "upset",
    },
    "joewaiting": {
        "patience",
        "slow",
        "wait",
        "waiting",
    },
    "larp": {
        "fake",
        "larp",
        "pretend",
    },
    "lmfao": {
        "funny",
        "haha",
        "laugh",
        "laughing",
        "lmfao",
        "lol",
    },
    "mischievous": {
        "crazy",
        "mischievous",
        "scheme",
        "sneaky",
        "weird",
    },
    "sad": {
        "cry",
        "sad",
        "sorry",
        "upset",
    },
    "shhh": {
        "quiet",
        "secret",
        "shh",
        "silent",
    },
    "shrug": {
        "confused",
        "maybe",
        "perhaps",
        "shrug",
        "unsure",
    },
    "skull": {
        "dead",
        "died",
        "dying",
        "funny",
        "laugh",
        "lol",
        "rough",
    },
    "spam": {
        "spam",
        "steve",
    },
    "talktowall": {
        "ignore",
        "ignored",
        "listen",
        "nobody",
        "talk",
        "wall",
    },
    "thinking": {
        "confused",
        "think",
        "thinking",
        "thought",
        "wonder",
    },
    "thumbs": {
        "agree",
        "good",
        "ok",
        "okay",
        "right",
        "true",
        "yes",
    },
    "timeisticking": {
        "clock",
        "countdown",
        "hurry",
        "late",
        "time",
        "today",
    },
    "waiting": {
        "patience",
        "slow",
        "wait",
        "waiting",
    },
    "whoknows": {
        "confused",
        "know",
        "knows",
        "maybe",
        "perhaps",
        "unsure",
        "what",
        "who",
        "why",
    },
    "wow": {
        "omg",
        "shock",
        "shocked",
        "shocking",
        "surprise",
        "surprising",
        "wow",
    },
}

LOCAL_ASSET_CACHE: list[dict] | None = None


# ============================================================
# HELPERS
# ============================================================

def ass_time(seconds: float) -> str:
    total_centiseconds = max(0, round(seconds * 100))

    hours = total_centiseconds // 360000
    minutes = (total_centiseconds % 360000) // 6000
    remaining = total_centiseconds % 6000

    seconds_part = remaining // 100
    centiseconds = remaining % 100

    return (
        f"{hours}:"
        f"{minutes:02d}:"
        f"{seconds_part:02d}."
        f"{centiseconds:02d}"
    )


def effective_caption_margin_v(render_settings: dict) -> int:
    """
    The ASS MarginV (pixels from the *bottom* edge) to write on the Style
    line and every Dialogue line of captions.ass, so this file's own output
    agrees with render.py's caption_anchor_y_px() -- the single source of
    truth for "where the caption anchor actually is" that emoji placement
    also reads. caption_anchor_y_px() returns distance from the *top*
    (matching \\pos()'s coordinate convention); ASS MarginV is measured from
    the bottom, so this just flips it: margin_v = OUTPUT_HEIGHT - anchor_y.

    Only meaningful when no full caption_position_x/y \\pos() override is
    also in effect (see caption_position_override_tag() below) -- \\pos()
    bypasses margin-based placement entirely once present, regardless of
    this value.
    """
    return round(OUTPUT_HEIGHT - caption_anchor_y_px(render_settings))


def caption_position_override_tag(render_settings: dict) -> str:
    """
    ASS \\pos(x,y) override tag for a manually-dragged caption block
    position, or "" to use the style's default MarginV-based placement.

    (x, y) is the anchor point the style's own Alignment value (2 =
    bottom-center, unchanged by this) is measured from, so this only needs
    to override position, not alignment.
    """

    position_x = render_settings.get("caption_position_x")
    position_y = render_settings.get("caption_position_y")

    if position_x is None or position_y is None:
        return ""

    try:
        raw_x = max(0.0, min(1.0, float(position_x)))
        raw_y = max(0.0, min(1.0, float(position_y)))
    except (TypeError, ValueError):
        return ""

    # Defensive clamp, independent of the GUI's own drag clamp -- a value
    # saved before the drag range was tightened, or edited directly in
    # render_settings.json, must not be able to burn a caption into the
    # zone a platform's own UI would cover.
    fraction_x, fraction_y = clamp_caption_drag_position(raw_x, raw_y)
    x = fraction_x * OUTPUT_WIDTH
    y = fraction_y * OUTPUT_HEIGHT

    return f"{{\\pos({x:.1f},{y:.1f})}}"


def escape_ass_text(text: str) -> str:
    return (
        text.replace("\\", r"\\")
        .replace("{", r"\{")
        .replace("}", r"\}")
    )


def clean_word(word: str) -> str:
    return re.sub(r"[^a-zA-Z']", "", word).lower()


def clean_asset_word(word: str) -> str:
    return re.sub(r"[^a-zA-Z0-9']", "", word).lower()


def is_codepoint_asset(path: Path) -> bool:
    return bool(
        CODEPOINT_ASSET_RE.fullmatch(
            path.stem
        )
    )


def asset_description(path: Path) -> str:
    description = re.sub(
        r"^\d+[-_\s]+",
        "",
        path.stem.lower(),
    )

    description = re.sub(
        r"[-_]+",
        " ",
        description,
    )

    return re.sub(
        r"\s+",
        " ",
        description,
    ).strip()


def asset_words_from_description(
    description: str,
) -> tuple[set[str], set[str]]:
    raw_words = {
        clean_asset_word(word)
        for word in re.split(
            r"[^a-zA-Z0-9']+",
            description,
        )
    }

    description_words = {
        word
        for word in raw_words
        if (
            word
            and not word.isdigit()
            and word not in ASSET_DESCRIPTION_STOPWORDS
        )
    }

    trigger_words = set(
        description_words
    )

    compact_description = re.sub(
        r"[^a-zA-Z0-9']+",
        "",
        description.lower(),
    )

    for needle, aliases in ASSET_TRIGGER_ALIASES.items():

        if (
            needle in description_words
            or needle in compact_description
        ):
            trigger_words.update(
                aliases
            )

    return (
        description_words,
        trigger_words,
    )


PNG_SIGNATURE = bytes([0x89]) + b"PNG" + bytes([0x0D, 0x0A, 0x1A, 0x0A])
PNG_IEND_TRAILER = b"IEND" + bytes([0xAE, 0x42, 0x60, 0x82])


def is_well_formed_reaction_asset(path: Path) -> bool:
    """Cheap structural check: a PNG must start with the PNG signature and end
    exactly at its IEND chunk. Round 7, item 2: 13 assets in assets/emoji
    carry four junk bytes (".png") after IEND. ffmpeg decodes them once, but
    under `-loop 1` (emoji_input_arguments) it re-reads the file forever
    ("Invalid PNG signature 0x2E706E6789504E47") and the render never
    finishes. They were reachable before only through rare keyword matches;
    the fallback pool put them on the common path. GIFs are not checked."""
    if path.suffix.lower() != ".png":
        return True
    try:
        with path.open("rb") as handle:
            head = handle.read(len(PNG_SIGNATURE))
            handle.seek(0, 2)
            size = handle.tell()
            handle.seek(max(0, size - len(PNG_IEND_TRAILER)))
            tail = handle.read()
    except OSError:
        return False
    return head == PNG_SIGNATURE and tail == PNG_IEND_TRAILER


def load_local_reaction_assets() -> list[dict]:
    global LOCAL_ASSET_CACHE

    if LOCAL_ASSET_CACHE is not None:
        return LOCAL_ASSET_CACHE

    assets: list[dict] = []

    if not EMOJI_DIR.exists():
        LOCAL_ASSET_CACHE = assets
        return assets

    for path in sorted(
        EMOJI_DIR.iterdir(),
        key=lambda item: item.name.lower(),
    ):

        if (
            not path.is_file()
            or path.suffix.lower()
            not in LOCAL_ASSET_EXTENSIONS
            or is_codepoint_asset(path)
        ):
            continue

        if not is_well_formed_reaction_asset(path):
            print(
                f"WARNING: skipping malformed reaction asset {path.name} "
                "(trailing bytes after PNG IEND would hang ffmpeg's looped input)."
            )
            continue

        description = asset_description(
            path
        )

        if not description:
            continue

        description_words, trigger_words = (
            asset_words_from_description(
                description
            )
        )

        if not trigger_words:
            continue

        assets.append(
            {
                "path": path,
                "description": description,
                "description_words": description_words,
                "trigger_words": trigger_words,
            }
        )

    LOCAL_ASSET_CACHE = assets
    return assets


def asset_match_score(
    asset: dict,
    word: str,
) -> tuple[int, int, int, str]:
    description_words = asset.get(
        "description_words",
        set(),
    )

    trigger_words = asset.get(
        "trigger_words",
        set(),
    )

    if word in description_words:
        strength = 3
    elif word in trigger_words:
        strength = 2
    elif word in str(
        asset.get(
            "description",
            "",
        )
    ):
        strength = 1
    else:
        strength = 0

    animated_bonus = (
        1
        if Path(
            asset["path"]
        ).suffix.lower()
        == ".gif"
        else 0
    )

    specificity = -len(
        trigger_words
    )

    return (
        strength,
        animated_bonus,
        specificity,
        str(
            asset["path"].name
        ).lower(),
    )


def find_local_reaction_asset(
    word: str,
    blocklist: frozenset[str] = frozenset(),
) -> dict | None:
    matches = [
        asset
        for asset in load_local_reaction_assets()
        if word in asset.get(
            "trigger_words",
            set(),
        )
        and asset["path"].stem.lower() not in blocklist
    ]

    if not matches:
        return None

    return max(
        matches,
        key=lambda asset: asset_match_score(
            asset,
            word,
        ),
    )


def relative_asset_path(path: Path) -> str:
    return str(
        path.relative_to(
            ROOT
        )
    ).replace(
        "\\",
        "/",
    )


def fallback_reaction_pool(
    blocklist: frozenset[str] | None = None,
) -> list[dict]:
    """The fallback emoji pool, built at call time: every available local
    reaction asset that is not on the blocklist, in stable filename order.
    Each entry has the shape find_emoji() returns for a local match, so it
    drops straight into an event. Empty when nothing is available -- callers
    must treat that as "no fallback emoji", never as a reason to reach for a
    fixed glyph or to index with `% len(pool)`."""
    if blocklist is None:
        blocklist = resolve_emoji_blocklist({})
    return [
        {
            "emoji": asset["description"],
            "asset_path": relative_asset_path(asset["path"]),
            "asset_description": asset["description"],
            "asset_type": "local",
        }
        for asset in load_local_reaction_assets()
        if asset["path"].stem.lower() not in blocklist
    ]


def selection_clip_bounds(render_settings: dict) -> tuple[float, float] | None:
    """The clip's (0, duration) in clip-relative time, from the selection the
    render was started with; None when no selection is recorded. Words in
    subtitles.json are clip-relative on the real render pass."""
    try:
        start = float(render_settings.get("selection_start"))
        end = float(render_settings.get("selection_end"))
    except (TypeError, ValueError):
        return None
    if end <= start:
        return None
    return (0.0, end - start)


def _fallback_step(pool_size: int) -> int:
    """A stride coprime to pool_size, so consecutive keys land far apart in
    the (filename-sorted, hence thematically clustered) pool instead of on
    neighbours -- and still visit every entry before repeating."""
    step = max(1, round(pool_size * 0.382))
    while math.gcd(step, pool_size) != 1:
        step += 1
    return step


def pick_fallback_reaction(
    pool: list[dict],
    key: int,
    avoid: set[str] | None = None,
) -> dict | None:
    """Deterministically pick pool entry `key`, skipping asset paths in
    `avoid` where the pool allows it. None only when the pool is empty."""
    if not pool:
        return None
    step = _fallback_step(len(pool))
    for offset in range(len(pool)):
        entry = pool[((int(key) + offset) * step) % len(pool)]
        if not avoid or entry["asset_path"] not in avoid:
            return entry
    return pool[(int(key) * step) % len(pool)]


def find_emoji(
    words: list[dict],
    blocklist: frozenset[str] = frozenset(),
) -> dict:
    """
    Return emoji event fields. Empty dict means no semantic match.

    blocklist (see resolve_emoji_blocklist()) is enforced here, at candidate
    build time -- a blocked word simply produces no candidate for this word
    group, so the scan continues to the next word instead of leaving a hole
    the gap logic has already counted as filled.
    """
    for word in words:
        cleaned = clean_word(
            str(
                word.get(
                    "word",
                    "",
                )
            )
        )

        if not cleaned:
            continue

        local_asset = find_local_reaction_asset(
            cleaned,
            blocklist,
        )

        if local_asset:
            return {
                "emoji": local_asset["description"],
                "matched_word": cleaned,
                "asset_path": relative_asset_path(
                    local_asset["path"]
                ),
                "asset_description": local_asset["description"],
                "asset_type": "local",
            }

        if cleaned in EMOJI_MAP:
            glyph = EMOJI_MAP[cleaned]
            if normalized_emoji_identity(glyph) in blocklist:
                continue
            return {
                "emoji": glyph,
                "matched_word": cleaned,
            }

    return {}


def _largest_emoji_gap(
    events: list[dict],
    clip_start: float,
    clip_end: float,
) -> tuple[float, float] | None:
    """(length, begin) of the largest effect-free stretch, head and tail
    included, ignoring persistent events like largest_emoji_gap_seconds().
    None when the clip has no duration."""
    if clip_end <= clip_start:
        return None
    countable = sorted(
        (event for event in events if event.get("origin") != "persistent"),
        key=lambda event: float(event["start"]),
    )
    best = (0.0, clip_start)
    cursor = clip_start
    for event in countable:
        gap = float(event["start"]) - cursor
        if gap > best[0]:
            best = (gap, cursor)
        cursor = max(cursor, float(event.get("end", event["start"])))
    if clip_end - cursor > best[0]:
        best = (clip_end - cursor, cursor)
    return best


def largest_emoji_gap_seconds(
    events: list[dict],
    clip_start: float,
    clip_end: float,
) -> float:
    """
    Largest stretch (seconds) with no emoji on screen, including the head
    (clip start -> first event) and tail (last event -> clip end).

    Ignores persistent events (origin == "persistent") -- pinned for the
    whole clip, they don't count toward gap coverage (see
    choose_emoji_events()'s persistent_emoji handling).
    """

    countable = sorted(
        (event for event in events if event.get("origin") != "persistent"),
        key=lambda event: float(event["start"]),
    )

    if clip_end <= clip_start:
        return 0.0

    if not countable:
        return clip_end - clip_start

    largest = float(countable[0]["start"]) - clip_start
    previous_end = float(countable[0].get("end", countable[0]["start"]))

    for event in countable[1:]:
        largest = max(largest, float(event["start"]) - previous_end)
        previous_end = max(
            previous_end,
            float(event.get("end", event["start"])),
        )

    largest = max(largest, clip_end - previous_end)
    return max(0.0, largest)


def _emoji_event_from_candidate(
    candidate: dict,
    position_index: int,
    clip_end: float,
    emoji_duration: float,
    caption_anchor_y: float | None,
    content_band: tuple[float, float] | None,
) -> dict:
    """Build one selected-event dict from a candidate, shared by both
    choose_emoji_events() passes so a reused (pass 2) candidate gets exactly
    the same shape -- optional asset fields, default position -- as a
    fresh (pass 1) one."""

    start = float(candidate["start"])
    event = {
        "start": start,
        "end": min(clip_end, start + emoji_duration),
        "emoji": candidate["emoji"],
        "matched_word": candidate.get("matched_word", ""),
    }

    for optional_key in ("asset_path", "asset_description", "asset_type"):
        if candidate.get(optional_key):
            event[optional_key] = candidate[optional_key]

    default_x, default_y = event_default_position_px(
        position_index,
        caption_anchor_y,
        content_band,
    )
    event["position_x"], event["position_y"] = emoji_pixel_to_fraction(
        default_x,
        default_y,
    )
    return event


def choose_emoji_events(
    candidates: list[dict],
    words: list[dict],
    energy: str = DEFAULT_ENERGY,
    min_events: int | None = None,
    caption_anchor_y: float | None = None,
    content_band: tuple[float, float] | None = None,
    emoji_max_gap_seconds: float | None = None,
    emoji_duration_seconds: float | None = None,
    persistent_emoji: dict | None = None,
    emoji_reuse_spacing_seconds: float | None = None,
    blocklist: frozenset[str] | None = None,
    clip_bounds: tuple[float, float] | None = None,
) -> list[dict]:
    """
    Pick a sparse, deterministic set of emoji moments.

    Priorities:
    - semantic keyword matches
    - avoid repeated emoji
    - spread moments across the Short
    - never leave a gap wider than emoji_max_gap_seconds on screen

    min_events is a user-configured floor (from render_settings.json's
    min_emoji_events, 0 = no override / today's behavior) that can raise
    the effective ceiling above the energy tier's normal max if needed --
    a stronger, explicit request takes priority over the tier default.
    emoji_max_gap_seconds (render_settings' key of the same name, default
    DEFAULT_EMOJI_MAX_GAP_SECONDS) raises that same floor further when a
    clip is long enough that even effective_min events would leave a gap
    wider than the target -- the real requirement is coverage, not a count.
    emoji_duration_seconds overrides how long each event stays on screen
    (default EMOJI_DURATION_SECONDS).

    caption_anchor_y (see render.py's caption_anchor_y_px()) and
    content_band (see render.py's content_band_y_px()) keep each event's
    default position clear of the caption and confined to the sharp source
    picture; pass None for either only when no render_settings is
    available (falls back to the historical fixed position table).

    persistent_emoji (render_settings' "persistent_emoji" dict) adds one
    extra event pinned for the clip's entire duration -- a title-bar
    element, not a reaction, so it is exempt from the gap floor above,
    from used-emoji de-dup, and from effective_max, and is appended after
    every other selection/trim step. It is also exempt from the blocklist
    candidates are already filtered by before they reach this function
    (find_emoji()/find_local_reaction_asset()) -- an explicit profile choice
    outranks a retirement list.

    Selection is two-pass (docs/briefs/brief-signature-style-followups.md
    item 1):
    1. Pass 1 -- distinct only (unchanged historical behaviour). Prefers
       variety; stops at target_count.
    2. Pass 2 -- reuse allowed, but only runs if pass 1 still leaves a gap
       wider than emoji_max_gap_seconds. The pool of *distinct* semantic
       matches in one clip's transcript is often smaller than a long clip's
       gap target requires -- under the old fixed 1-3 event ceiling that
       never bound, but it does now. Reusing a real match at its own later
       occurrence (subject to emoji_reuse_spacing_seconds between reuses of
       the same identity) beats leaving the gap open; variety stays the
       pass-1 preference, not a hard veto. The generic filler loop below is
       the last resort, only for whatever gap/count neither pass closed.

    clip_bounds (round 7, item 3) is the clip's real (start, end) in the same
    time base as `words`. Without it the clip is taken to run from the first
    word to the last, so a wordless opening -- a clip may start on silence --
    is invisible to the gap check: the round 7 "Feud for Food" clip had 22s
    with no effect and the log still reported a 3.7s largest gap. After the
    word-anchored passes, any stretch still longer than emoji_max_gap_seconds
    (opening and tail included) gets a time-anchored fallback emoji at its
    midpoint. Word-anchored placement stays the preference.
    """

    if not words:
        return []

    clip_start = float(
        words[0].get(
            "start",
            0.0,
        )
        or 0.0
    )

    clip_end = float(
        words[-1].get(
            "end",
            clip_start,
        )
        or clip_start
    )

    if clip_bounds is not None:
        bounds_start, bounds_end = float(clip_bounds[0]), float(clip_bounds[1])
        if bounds_end > bounds_start:
            clip_start = min(clip_start, bounds_start)
            clip_end = max(clip_end, bounds_end)

    clip_duration = max(
        0.0,
        clip_end - clip_start,
    )

    max_emoji_events = int(
        energy_profile(
            energy
        ).get(
            "emoji_max_events",
            MAX_EMOJI_EVENTS,
        )
    )

    if clip_duration < 8:
        target_count = 1
    elif clip_duration < 22:
        target_count = 2
    else:
        target_count = max_emoji_events

    emoji_duration = (
        float(emoji_duration_seconds)
        if emoji_duration_seconds
        else EMOJI_DURATION_SECONDS
    )
    gap_target = (
        float(emoji_max_gap_seconds)
        if emoji_max_gap_seconds
        else None
    )
    # MIN_EMOJI_SPACING_SECONDS must not exceed the gap target, or a tight
    # gap requirement starves the filler loop below (it can never place two
    # events closer together than the spacing floor, however small the gap
    # target asks for).
    spacing_seconds = (
        min(MIN_EMOJI_SPACING_SECONDS, gap_target * 0.6)
        if gap_target
        else MIN_EMOJI_SPACING_SECONDS
    )
    # A count-based floor understates what a long clip needs -- "at least 3
    # events" is not "never more than 6s without one" once the clip runs
    # past ~18s. required is the number of evenly-spaced events that
    # actually guarantees the gap target across the whole clip.
    required = (
        math.ceil(clip_duration / gap_target)
        if gap_target and clip_duration > 0
        else 0
    )

    effective_min = max(
        MIN_EMOJI_EVENTS,
        int(min_events) if min_events else 0,
        required,
    )
    effective_max = max(
        max_emoji_events,
        effective_min,
    )

    target_count = max(
        effective_min,
        min(
            effective_max,
            target_count,
        ),
    )

    selected: list[dict] = []
    used_emojis: set[str] = set()

    # Pass 1 -- distinct only. Candidates are already chronological. Give a
    # slight advantage to unique emoji types and then enforce visual spacing.
    for candidate in candidates:

        emoji_identity = str(
            candidate.get(
                "asset_path",
                candidate["emoji"],
            )
        )
        start = float(candidate["start"])

        if emoji_identity in used_emojis:
            continue

        if any(
            abs(start - float(event["start"])) < spacing_seconds
            for event in selected
        ):
            continue

        selected.append(
            _emoji_event_from_candidate(
                candidate,
                len(selected),
                clip_end,
                emoji_duration,
                caption_anchor_y,
                content_band,
            )
        )
        used_emojis.add(emoji_identity)

        if len(selected) >= target_count:
            break

    # Pass 2 -- reuse allowed, only when pass 1 still leaves a gap wider
    # than the target (see the two-pass docstring above). Re-scans the same
    # candidate list, chronologically, without the used_emojis restriction --
    # a real match reused at its own later occurrence, not a generic filler.
    if gap_target and largest_emoji_gap_seconds(selected, clip_start, clip_end) > gap_target:

        reuse_spacing = (
            float(emoji_reuse_spacing_seconds)
            if emoji_reuse_spacing_seconds
            else DEFAULT_EMOJI_REUSE_SPACING_SECONDS
        )

        last_used_at: dict[str, float] = {}
        for event in selected:
            identity = str(event.get("asset_path") or event.get("emoji", ""))
            last_used_at[identity] = max(
                last_used_at.get(identity, float("-inf")),
                float(event["start"]),
            )

        for candidate in candidates:

            if len(selected) >= effective_max:
                break
            if largest_emoji_gap_seconds(selected, clip_start, clip_end) <= gap_target:
                break

            identity = str(
                candidate.get("asset_path", candidate["emoji"])
            )
            start = float(candidate["start"])

            if start - last_used_at.get(identity, float("-inf")) < reuse_spacing:
                continue

            if any(
                abs(start - float(event["start"])) < spacing_seconds
                for event in selected
            ):
                continue

            selected.append(
                _emoji_event_from_candidate(
                    candidate,
                    len(selected),
                    clip_end,
                    emoji_duration,
                    caption_anchor_y,
                    content_band,
                )
            )
            last_used_at[identity] = start

    # A Short should not silently fall short of the target -- whether
    # that's the usual "at least one reaction" floor, or a user-raised
    # minimum that real keyword matches couldn't fill on their own -- so
    # top up with evenly-spaced, tone-neutral filler reactions.
    fallback_pool = (
        fallback_reaction_pool(blocklist)
        if len(selected) < effective_min and clip_duration > 0
        else []
    )
    if len(selected) < effective_min and clip_duration > 0 and not fallback_pool:
        # Round 7, item 2: an empty pool disables the filler for this clip
        # rather than dividing by zero or reaching for a fixed glyph.
        print(
            "WARNING: no reaction assets available for fallback emoji "
            "(none in assets/emoji, or all blocklisted) -- skipping filler."
        )
    # The pool is indexed from a per-clip seed so different clips start at
    # different assets; without it every clip's first filler was the same
    # rotation entry (1f632, 3 uses across 3 clips in the round 6 batch).
    # Derived from the clip's opening words because the preview planner
    # (absolute time) and the render pass (clip-relative time) both see them.
    fallback_seed = zlib.crc32(
        " ".join(str(word.get("word", "")) for word in words[:12]).lower().encode("utf-8")
    )

    if len(selected) < effective_min and clip_duration > 0 and fallback_pool:

        fill_count = effective_min - len(selected)
        rotation_index = 0

        for slot in range(fill_count):

            # Evenly spaced target times across the *whole* clip,
            # independent of where real matches landed, so fillers
            # spread out rather than bunching at one end.
            target_time = clip_start + clip_duration * (
                (slot + 1) / (fill_count + 1)
            )

            # Scan every word ordered by proximity to that ideal target,
            # taking the first one that doesn't violate spacing against
            # anything already selected (real matches or earlier
            # fillers). This is more robust than nudging by a few fixed
            # offsets around one nearest word -- a crowded slot doesn't
            # cost the whole fill, since the next candidate word is
            # tried immediately, and a later slot's wider berth further
            # along the clip still gets its own independent chance.
            candidates_by_proximity = sorted(
                words,
                key=lambda word: abs(
                    float(
                        word.get(
                            "start",
                            target_time,
                        )
                        or target_time
                    )
                    - target_time
                ),
            )

            for word in candidates_by_proximity:

                candidate_start = max(
                    clip_start,
                    min(
                        clip_end,
                        float(
                            word.get(
                                "start",
                                target_time,
                            )
                            or target_time
                        ),
                    ),
                )

                if any(
                    abs(
                        candidate_start
                        - float(event["start"])
                    )
                    < spacing_seconds
                    for event in selected
                ):
                    continue

                fallback_x, fallback_y = event_default_position_px(
                    len(selected),
                    caption_anchor_y,
                    content_band,
                )
                fallback_position_x, fallback_position_y = emoji_pixel_to_fraction(
                    fallback_x,
                    fallback_y,
                )

                fallback = pick_fallback_reaction(
                    fallback_pool,
                    fallback_seed + rotation_index,
                    {str(event.get("asset_path", "")) for event in selected},
                )
                selected.append(
                    {
                        "start": candidate_start,
                        "end": min(
                            clip_end,
                            candidate_start
                            + emoji_duration,
                        ),
                        "emoji": fallback["emoji"],
                        "asset_path": fallback["asset_path"],
                        "asset_description": fallback["asset_description"],
                        "asset_type": fallback["asset_type"],
                        "matched_word": "fallback_reaction",
                        "position_x": fallback_position_x,
                        "position_y": fallback_position_y,
                    }
                )
                rotation_index += 1
                break

            # If this particular slot's search exhausts every word
            # without finding room, this loop iteration just falls
            # through with nothing appended -- the next slot's target,
            # farther along the clip, still gets its own independent
            # chance rather than abandoning the whole fill.

    # The energy/min-events cap applies to the word-anchored selection only.
    # Gap fills below are coverage, not extra reactions: applied after this
    # truncation they can never be cut by it (round 7 live run: 6 tail fills
    # were placed and then dropped by selected[:effective_max], leaving a
    # 13.4s gap the log still warned about).
    selected.sort(
        key=lambda event: event["start"]
    )
    selected = selected[:effective_max]

    # Time-anchored last resort (round 7, item 3): the passes above are all
    # word-anchored, so a stretch with no words -- a wordless opening, a long
    # silent beat -- can never be closed by them. Split the largest remaining
    # gap at its midpoint until none exceeds the target.
    if gap_target and clip_duration > 0:
        gap_pool = fallback_pool or fallback_reaction_pool(blocklist)
        gap_seed = fallback_seed + 1000
        placed = 0
        for _ in range(64):
            gap = _largest_emoji_gap(selected, clip_start, clip_end)
            if gap is None or gap[0] <= gap_target:
                break
            if not gap_pool:
                print(
                    "WARNING: no reaction assets available to close an emoji "
                    f"gap of {gap[0]:.1f}s -- leaving it open."
                )
                break
            gap_length, gap_begin = gap
            # Centre an event of emoji_duration in the gap so both halves
            # come out equal; a gap shorter than that is filled edge to edge.
            gap_event_start = gap_begin + max(0.0, (gap_length - emoji_duration) / 2)
            fallback = pick_fallback_reaction(
                gap_pool,
                gap_seed + placed,
                {str(event.get("asset_path", "")) for event in selected},
            )
            fallback_x, fallback_y = event_default_position_px(
                len(selected), caption_anchor_y, content_band
            )
            fallback_position_x, fallback_position_y = emoji_pixel_to_fraction(
                fallback_x, fallback_y
            )
            selected.append(
                {
                    "start": gap_event_start,
                    "end": min(clip_end, gap_event_start + emoji_duration),
                    "emoji": fallback["emoji"],
                    "asset_path": fallback["asset_path"],
                    "asset_description": fallback["asset_description"],
                    "asset_type": fallback["asset_type"],
                    "matched_word": "gap_fill",
                    "position_x": fallback_position_x,
                    "position_y": fallback_position_y,
                }
            )
            placed += 1
        if placed:
            print(f"Time-anchored gap fill: placed {placed} emoji event(s).")

    selected.sort(
        key=lambda event: event["start"]
    )

    final_events = selected

    # Verify the gap, don't assume it -- the filler loop above can fail to
    # close a gap (every nearby word already spoken for by the spacing
    # floor), and that should be visible in the clip log rather than
    # silently shipping a Short with a long emoji-free stretch.
    if gap_target:
        largest_gap = largest_emoji_gap_seconds(
            final_events,
            clip_start,
            clip_end,
        )
        if largest_gap > gap_target:
            # distinct_identities vs required tells a human reading the log
            # whether this warning is the pool-exhaustion bug pass 2 exists
            # to fix (distinct < required -- reuse couldn't help because
            # there was nothing distinct to reuse either) or a genuine gap
            # in the transcript (distinct >= required -- pass 2 had enough
            # material and still couldn't close it).
            distinct_identities = len(
                {
                    str(candidate.get("asset_path", candidate["emoji"]))
                    for candidate in candidates
                }
            )
            print(
                f"WARNING: emoji coverage gap {largest_gap:.1f}s exceeds "
                f"target {gap_target:.1f}s "
                f"(clip duration {clip_duration:.1f}s, "
                f"{len(final_events)} event(s), "
                f"{distinct_identities} distinct candidate(s), "
                f"{required} required)."
            )
        else:
            print(
                f"Emoji coverage: largest gap {largest_gap:.1f}s "
                f"(target <= {gap_target:.1f}s)."
            )

    # A persistent emoji is a title-bar element pinned for the clip's whole
    # duration, not a reaction -- appended after every count/gap/dedup rule
    # above, so it is never counted against effective_max, the gap floor, or
    # used_emojis (a roaming emoji of the same glyph is still allowed).
    if persistent_emoji and persistent_emoji.get("enabled"):
        persistent_asset_path = str(persistent_emoji.get("asset_path", "")).strip()
        persistent_glyph = str(persistent_emoji.get("emoji", "")).strip()
        if persistent_asset_path or persistent_glyph:
            persistent_event = {
                "start": 0.0,
                "end": clip_duration,
                # A local reaction asset's "emoji" is its description (e.g.
                # "talktowall"), matching what find_emoji() already puts
                # here for a roaming local-asset match -- prepare_emoji_
                # events()/resolve_event_asset() resolve the actual image
                # from asset_path, not this field.
                "emoji": persistent_glyph or persistent_emoji.get(
                    "asset_description", ""
                ),
                "matched_word": "persistent",
                "origin": "persistent",
                "position_x": coerce_emoji_fraction(
                    persistent_emoji.get("position_x", 0.5)
                ),
                "position_y": coerce_emoji_fraction(
                    persistent_emoji.get("position_y", 0.1)
                ),
                "scale": coerce_emoji_scale(
                    persistent_emoji.get("scale", 1.0)
                ),
                # Round 6, item 1 backstop's sibling bug (found by the
                # advisor while reviewing this round, not in the brief):
                # download_emoji() now refuses a blocked codepoint
                # unconditionally, which would silently drop this event via
                # prepare_emoji_events()'s "if not path: continue" the same
                # way the round-3 comment below describes -- for exactly
                # the one case round 5, item 2 deliberately exempted:
                # persistent_emoji.mode "fixed" is a per-run instruction to
                # honor a specific glyph even if it's retired (with the
                # NOTE log a few lines above this dict's caller). "auto"
                # mode's choice is already blocklist-safe by construction
                # (choose_persistent_emoji_for_clip / neutral_persistent_
                # emoji_fallback both filter it), so only a non-auto mode
                # sets this.
                "allow_blocked": (
                    str(persistent_emoji.get("mode", "fixed")).strip().lower() != "auto"
                ),
            }
            # Round 3, item 6: a per-clip choice can be a local reaction
            # asset, not just a Twemoji glyph. Without carrying these
            # through, resolve_event_asset() finds nothing, download_emoji()
            # is asked to fetch a description string as if it were a
            # codepoint, and the event silently disappears from
            # prepare_emoji_events() -- no crash, no warning, just a clip
            # with no persistent emoji.
            if persistent_asset_path:
                persistent_event["asset_path"] = persistent_asset_path
                if persistent_emoji.get("asset_description"):
                    persistent_event["asset_description"] = persistent_emoji[
                        "asset_description"
                    ]
                persistent_event["asset_type"] = "local"
            final_events.append(persistent_event)

    return final_events


EMOJI_POSITION_MERGE_TOLERANCE_SECONDS = 1.2


def apply_emoji_position_overrides(
    events: list[dict],
    previous_events: list[dict],
) -> list[dict]:
    """
    Carry forward a manual edit (dragged position and/or a picked emoji/
    asset) from a previous emoji_events.json onto the freshly-chosen
    events, matched purely by close start time -- not by matched_word/asset
    identity, since changing which emoji represents a moment deliberately
    changes that identity. Events are compared/stored using the same
    clip-relative time convention on both sides (subtitles.json is always
    clip-relative to whichever video was most recently transcribed, so no
    rebasing is needed here -- the caller is responsible for feeding in two
    lists on the same time base).
    """

    manual_previous = [
        previous
        for previous in previous_events
        if isinstance(previous, dict)
        and previous.get("manual_override")
    ]

    if not manual_previous:
        return events

    used_previous_ids = set()
    updated = []

    for event in events:
        event = dict(event)
        try:
            event_start = float(event.get("start", 0.0))
        except (TypeError, ValueError):
            event_start = 0.0

        best_match = None
        best_match_id = None
        best_distance = EMOJI_POSITION_MERGE_TOLERANCE_SECONDS

        for previous_id, previous in enumerate(manual_previous):
            if previous_id in used_previous_ids:
                continue
            try:
                previous_start = float(previous.get("start", 0.0))
            except (TypeError, ValueError):
                continue
            distance = abs(previous_start - event_start)
            if distance <= best_distance:
                best_distance = distance
                best_match = previous
                best_match_id = previous_id

        if best_match is not None:
            used_previous_ids.add(best_match_id)
            event["position_x"] = best_match.get("position_x", event.get("position_x"))
            event["position_y"] = best_match.get("position_y", event.get("position_y"))
            event["manual_override"] = True

            if best_match.get("content_override"):
                event["emoji"] = best_match.get("emoji", event.get("emoji"))
                event["content_override"] = True
                for asset_key in ("asset_path", "asset_description", "asset_type"):
                    if best_match.get(asset_key):
                        event[asset_key] = best_match[asset_key]
                    else:
                        event.pop(asset_key, None)

        updated.append(event)

    return updated


# ============================================================
# KARAOKE CAPTION
# ============================================================

def coerce_caption_scale(value) -> float:
    """
    Clamp for the manual font-size scale a corner-resize drag on the
    placement editor's caption preview writes into render_settings.json
    (gui_app/mixins/caption_preview.py). Bounds mirror that mixin's own
    CAPTION_SCALE_MIN/MAX -- kept as a plain constant pair here rather
    than imported, since make_captions.py must not depend on the GUI.
    """

    try:
        number = float(value)
    except (TypeError, ValueError):
        return 1.0

    return max(0.7, min(1.6, number))


def caption_size(
    level: str,
    energy: str,
    scale: float = 1.0,
) -> int:

    base = int(
        CAPTION_SIZES.get(
            energy,
            CAPTION_SIZES[DEFAULT_ENERGY],
        ).get(
            level,
            FONT_SIZE,
        )
    )

    return max(
        1,
        round(base * coerce_caption_scale(scale)),
    )


def caption_color_tag(
    classification: dict,
    highlighted: bool,
) -> str:

    if highlighted:
        return INLINE_YELLOW

    accent = str(
        classification.get(
            "accent",
            "none",
        )
    )

    return INLINE_ACCENTS.get(
        accent,
        INLINE_WHITE,
    )


def caption_word_text(
    raw_word: str,
    classification: dict,
    highlighted: bool,
    energy: str,
    scale: float = 1.0,
) -> str:

    safe_word = escape_ass_text(
        raw_word
    )

    level = str(
        classification.get(
            "level",
            "NORMAL",
        )
    )

    size = caption_size(
        level,
        energy,
        scale,
    )

    color = caption_color_tag(
        classification,
        highlighted,
    )

    pop = (
        CAPTION_POP_TAGS.get(
            level,
            "",
        )
        if highlighted
        else ""
    )

    if level == "EXTREME":
        border = r"\bord12\shad5"
    elif level == "IMPACT":
        border = r"\bord10\shad4"
    else:
        border = r"\bord8\shad4"

    tags = (
        f"\\fs{size}"
        f"{color}"
        f"{border}"
        f"{pop}"
    )

    return (
        "{"
        + tags
        + "}"
        + safe_word
        + r"{\rShorts}"
    )


def collect_caption_emphasis_event(
    word: dict,
    classification: dict,
    energy: str,
) -> dict | None:

    level = str(
        classification.get(
            "level",
            "NORMAL",
        )
    )

    if level == "NORMAL":
        return None

    try:
        start = float(
            word.get(
                "start",
                0.0,
            )
            or 0.0
        )
        end = float(
            word.get(
                "end",
                start,
            )
            or start
        )
    except (
        TypeError,
        ValueError,
    ):
        return None

    text = str(
        word.get(
            "word",
            "",
        )
        or ""
    ).strip()

    return {
        "type": "caption_emphasis",
        "start": round(
            start,
            3,
        ),
        "end": round(
            max(
                end,
                start + 0.08,
            ),
            3,
        ),
        "treatment": level.lower(),
        "text": text,
        "trigger": text,
        "energy": energy,
        "score": classification.get(
            "score",
            0.0,
        ),
        "category": classification.get(
            "category",
            "speech",
        ),
        "accent": classification.get(
            "accent",
            "none",
        ),
        "reason": classification.get(
            "reason",
            "",
        ),
    }


def build_caption(
    words: list[dict],
    highlight_index: int,
    energy: str,
    scale: float = 1.0,
) -> str:
    """
    Render one 2-3 word caption chunk while highlighting exactly
    one currently-spoken word in yellow.

    The main loop creates several ASS Dialogue events for the same
    chunk, advancing highlight_index as Whisper reaches each word.
    """
    raw_words = []

    for word in words:
        raw_word = str(
            word.get(
                "word",
                "",
            )
            or ""
        ).strip()

        if not raw_word:
            continue

        raw_words.append(
            (
                raw_word,
                classify_word(
                    word,
                    energy,
                ),
            )
        )

    if not raw_words:
        return ""

    pieces = []

    for i, (
        raw_word,
        classification,
    ) in enumerate(raw_words):

        pieces.append(
            caption_word_text(
                raw_word,
                classification,
                i == highlight_index,
                energy,
                scale,
            )
        )

    return " ".join(pieces)


def as_float(
    value,
    default: float = 0.0,
) -> float:

    try:
        return float(
            value
        )
    except (
        TypeError,
        ValueError,
    ):
        return default


def emoji_events_from_editor_plan(
    render_settings: dict,
) -> list[dict] | None:
    """
    If a pre-generated emoji plan exists ("Generate Emoji", stored as
    EMOJI clips in output/editor_asset_plan.json) and its stored source
    video/selection still matches this render, map each clip's absolute
    source-video timing through any applied cuts and return the result as
    the final, authoritative emoji events -- skipping
    choose_emoji_events()'s automatic re-selection (and the position/
    content override merge, since this plan already reflects whatever the
    user last edited) entirely. Returns None when there is no matching
    editor plan, so the caller falls back to today's automatic selection.
    """

    plan = load_editor_asset_plan()

    clips = clips_of_kind(
        plan,
        "EMOJI",
        active_only=True,
    )
    if not clips:
        return None

    source_video = str(
        render_settings.get(
            "source_video",
            "",
        )
        or ""
    )
    selection_start = as_float(
        render_settings.get(
            "selection_start",
            0.0,
        )
    )
    selection_end = as_float(
        render_settings.get(
            "selection_end",
            selection_start,
        ),
        selection_start,
    )

    if not editor_plan_context_matches(
        plan,
        source_video,
        selection_start,
        selection_end,
    ):
        return None

    selection_duration = max(
        0.0,
        selection_end - selection_start,
    )
    combined_plan = load_json(
        COMBINED_EDIT_PLAN_PATH
    )
    keeps = keep_segments(
        combined_plan,
        selection_duration,
    )
    temporal_plan = load_json(
        TEMPORAL_EDIT_PLAN_PATH
    )

    mapped_events: list[dict] = []

    for clip in clips:

        start = as_float(
            clip.get("start", 0.0)
        )
        end = as_float(
            clip.get("end", start),
            start,
        )

        mapped = map_source_interval_to_tight(
            start,
            end,
            selection_start,
            keeps,
        )
        if mapped is None:
            continue

        tight_start, tight_end = mapped
        final_start, final_end = map_tight_interval_to_final(
            tight_start,
            tight_end,
            temporal_plan,
        )
        if final_end <= final_start:
            continue

        event = {
            "start": final_start,
            "end": final_end,
            "emoji": clip.get(
                "emoji",
                "",
            ),
            "matched_word": clip.get(
                "label",
                "",
            ),
            "position_x": clip.get("position_x"),
            "position_y": clip.get("position_y"),
            "manual_override": True,
            "content_override": True,
        }

        for asset_key in (
            "asset_path",
            "asset_description",
            "asset_type",
        ):
            if clip.get(asset_key):
                event[asset_key] = clip[asset_key]

        mapped_events.append(
            event
        )

    return mapped_events


# ============================================================
# MAIN
# ============================================================

def main() -> int:
    print("ShortsFactory karaoke caption generator starting...")

    render_settings = load_render_settings()
    emoji_blocklist = resolve_emoji_blocklist(render_settings)
    edit_energy = normalize_energy(
        render_settings.get(
            "edit_energy",
            DEFAULT_ENERGY,
        )
    )

    print(f"Edit energy: {edit_energy}")

    caption_scale = coerce_caption_scale(
        render_settings.get(
            "caption_scale",
            1.0,
        )
    )

    caption_position_tag = caption_position_override_tag(render_settings)
    if caption_position_tag:
        print(f"Caption position override: {caption_position_tag}")

    if not INPUT_PATH.exists():
        print(f"ERROR: Missing {INPUT_PATH}")
        return 1

    with INPUT_PATH.open("r", encoding="utf-8") as f:
        data = json.load(f)

    words = data.get("words", [])

    if not isinstance(words, list):
        words = []

    if not words:
        print(
            "No word timestamps found; writing an empty caption and "
            "emoji plan for this clip."
        )

    # Round 5, item 4: identifies the clip in a caption-guard abort message
    # without needing this headless, per-process script to be told its own
    # clip's slug/title -- source_video + the selection window (both
    # already in render_settings.json for every render path) is unique
    # enough, and safe to print (it's a timestamp range, not caption text).
    clip_label = (
        f"{render_settings.get('source_video', '?')} "
        f"[{render_settings.get('selection_start', '?')}"
        f"-{render_settings.get('selection_end', '?')}]"
    )

    events = []
    emoji_candidates = []
    caption_emphasis_events = []
    caption_emphasis_keys = set()

    index = 0

    while index < len(words):

        # Alternate naturally between 2 and 3 words.
        group_size = 2 if len(events) % 3 != 2 else 3

        group = words[index:index + group_size]

        if not group:
            break

        start = float(group[0]["start"])
        end = float(group[-1]["end"])

        # Round 5, item 4: checked against the plain transcript text for
        # this cue, before any ASS/karaoke markup is built around it and
        # before anything is written to captions.ass -- the earliest point
        # in this file with the cue's actual on-screen words.
        try:
            check_caption_text(
                " ".join(str(word.get("word", "")) for word in group),
                clip_label=clip_label,
                cue_start=start,
                cue_end=end,
            )
        except CaptionGuardViolation as exc:
            print(f"FATAL: {exc}")
            return 1

        # --------------------------------------------------------
        # TRUE KARAOKE HIGHLIGHTING
        #
        # Keep the same 2-3 word chunk on screen, but create a new
        # ASS event whenever the spoken word changes.
        #
        # Example:
        #
        #   THIS is wild
        #   this IS wild
        #   this is WILD
        #
        # The words themselves do not move; only the yellow
        # highlight advances with Whisper's word timestamps.
        # --------------------------------------------------------

        for highlight_index, word in enumerate(group):

            event_start = float(word["start"])

            if highlight_index + 1 < len(group):
                event_end = float(
                    group[highlight_index + 1]["start"]
                )
            else:
                event_end = end

            # Whisper timestamps can occasionally touch or overlap.
            # Ensure every highlight has a tiny valid duration.
            if event_end <= event_start:
                event_end = max(
                    float(word.get("end", event_start)),
                    event_start + 0.01,
                )

            text = build_caption(
                group,
                highlight_index,
                edit_energy,
                caption_scale,
            )

            if text:
                events.append(
                    (
                        ass_time(event_start),
                        ass_time(event_end),
                        caption_position_tag + text,
                    )
                )

        for word in group:
            classification = classify_word(
                word,
                edit_energy,
            )
            emphasis_event = collect_caption_emphasis_event(
                word,
                classification,
                edit_energy,
            )

            if not emphasis_event:
                continue

            emphasis_key = (
                emphasis_event["start"],
                emphasis_event["end"],
                emphasis_event["text"],
            )

            if emphasis_key in caption_emphasis_keys:
                continue

            caption_emphasis_keys.add(
                emphasis_key
            )
            caption_emphasis_events.append(
                emphasis_event
            )

        # Collect semantic emoji opportunities now; choose a sparse
        # set only after the whole Short has been scanned.
        emoji_match = find_emoji(
            group,
            emoji_blocklist,
        )

        if emoji_match:

            emoji_event = {
                "start": start,
                "end": end,
            }

            emoji_event.update(
                emoji_match
            )

            emoji_candidates.append(
                emoji_event
            )

        index += len(group)

    emoji_events = emoji_events_from_editor_plan(
        render_settings
    )

    if emoji_events is None:

        try:
            min_emoji_events = int(
                render_settings.get(
                    "min_emoji_events",
                    0,
                )
                or 0
            )
        except (TypeError, ValueError):
            min_emoji_events = 0

        try:
            emoji_max_gap_seconds = float(
                render_settings.get(
                    "emoji_max_gap_seconds",
                    0,
                )
                or 0
            ) or None
        except (TypeError, ValueError):
            emoji_max_gap_seconds = None

        try:
            emoji_duration_seconds = float(
                render_settings.get(
                    "emoji_duration_seconds",
                    0,
                )
                or 0
            ) or None
        except (TypeError, ValueError):
            emoji_duration_seconds = None

        persistent_emoji = render_settings.get("persistent_emoji")
        if not isinstance(persistent_emoji, dict):
            persistent_emoji = None

        try:
            emoji_reuse_spacing_seconds = float(
                render_settings.get(
                    "emoji_reuse_spacing_seconds",
                    0,
                )
                or 0
            ) or None
        except (TypeError, ValueError):
            emoji_reuse_spacing_seconds = None

        emoji_events = choose_emoji_events(
            emoji_candidates,
            words,
            edit_energy,
            min_emoji_events,
            caption_anchor_y_px(render_settings),
            content_band_y_px(render_settings),
            emoji_max_gap_seconds,
            emoji_duration_seconds,
            persistent_emoji,
            emoji_reuse_spacing_seconds,
            resolve_emoji_blocklist(render_settings),
            selection_clip_bounds(render_settings),
        )

        previous_emoji_events = []
        if EMOJI_OUTPUT_PATH.exists():
            try:
                previous_emoji_data = json.loads(
                    EMOJI_OUTPUT_PATH.read_text(encoding="utf-8")
                )
                previous_emoji_events = previous_emoji_data.get("events", [])
                if not isinstance(previous_emoji_events, list):
                    previous_emoji_events = []

                # The preview-only planner (emoji_planner.py) writes events in
                # absolute source-video time, since it runs before the clip is
                # ever cropped. This real pass always works in clip-relative
                # time (this file's own `words` come from the already-cropped
                # clip's transcript) -- rebase before comparing so a manual drag
                # made in the pre-render preview still matches up correctly.
                if previous_emoji_data.get("time_base") == "absolute":
                    previous_selection_start = float(
                        previous_emoji_data.get("selection_start", 0.0) or 0.0
                    )
                    rebased = []
                    for previous_event in previous_emoji_events:
                        if not isinstance(previous_event, dict):
                            continue
                        previous_event = dict(previous_event)
                        try:
                            previous_event["start"] = (
                                float(previous_event.get("start", 0.0))
                                - previous_selection_start
                            )
                        except (TypeError, ValueError):
                            continue
                        rebased.append(previous_event)
                    previous_emoji_events = rebased
            except (OSError, json.JSONDecodeError):
                previous_emoji_events = []

        emoji_events = apply_emoji_position_overrides(
            emoji_events,
            previous_emoji_events,
        )
    else:
        print(
            f"Reusing pre-generated emoji plan: {len(emoji_events)} event(s)."
        )

    visual_plan = build_visual_edit_plan(
        render_settings,
        caption_emphasis_events,
        emoji_events,
    )

    # ========================================================
    # ASS HEADER
    # ========================================================

    # See effective_caption_margin_v()'s docstring and the comment above
    # MIN_WORDS/MAX_WORDS: this is the value that actually governs caption
    # position on render (a non-zero per-event MarginV always beats the
    # style, so it beats render.py's force_style too). Written into both
    # the Style line and every Dialogue line so a direct (non-burn-step)
    # preview of captions.ass matches the real render as well.
    margin_v = effective_caption_margin_v(render_settings)

    header = f"""[Script Info]
ScriptType: v4.00+
PlayResX: {OUTPUT_WIDTH}
PlayResY: {OUTPUT_HEIGHT}
ScaledBorderAndShadow: yes

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: Shorts,Arial,{max(1, round(FONT_SIZE * caption_scale))},&H00FFFFFF,&H00FFFFFF,&H00000000,&H00000000,1,0,0,0,100,100,0,0,1,8,4,2,{CAPTION_SAFE_MARGIN_LEFT},{CAPTION_SAFE_MARGIN_RIGHT},{margin_v},1

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
"""

    OUTPUT_PATH.parent.mkdir(parents=True, exist_ok=True)

    with OUTPUT_PATH.open("w", encoding="utf-8") as f:

        f.write(header)

        for start, end, text in events:

            f.write(
                f"Dialogue: 0,{start},{end},Shorts,,0,0,{margin_v},,{text}\n"
            )

    with EMOJI_OUTPUT_PATH.open("w", encoding="utf-8") as f:
        json.dump(
            {
                "version": 1,
                "time_base": "clip_relative",
                "selection_start": render_settings.get("selection_start", 0.0),
                "selection_end": render_settings.get("selection_end", 0.0),
                "events": emoji_events,
            },
            f,
            indent=2,
            ensure_ascii=False,
        )

    write_visual_edit_plan(
        visual_plan
    )

    print(f"Created: {OUTPUT_PATH}")
    print(f"Created: {EMOJI_OUTPUT_PATH}")
    print(f"Created: {VISUAL_EDIT_PLAN_PATH}")
    print(f"Caption events: {len(events)}")
    print(f"Caption emphasis events: {len(caption_emphasis_events)}")
    print(f"Visual edit plan events: {visual_plan.get('event_count', 0)}")
    print(f"Emoji candidates found: {len(emoji_candidates)}")
    print(f"Emoji events selected: {len(emoji_events)}")

    for emoji_index, emoji_event in enumerate(
        emoji_events,
        start=1,
    ):
        print(
            "Emoji "
            f"{emoji_index}: "
            f"{emoji_event.get('matched_word', '')} "
            f"at {emoji_event['start']:.2f}s"
        )
    print("Words per caption: 2–3")
    print("Karaoke highlighting: word-by-word enabled")
    print("Caption emphasis: semantic size/color/pop enabled")
    print(f"Edit energy: {edit_energy}")
    print("Emoji images: enabled")
    print("Done.")

    return 0


if __name__ == "__main__":
    sys.exit(main())
