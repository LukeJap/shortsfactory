"""
STEP 8/9 of the render pipeline: burns captions and composites emoji
reaction overlays (output/emoji_events.json, written by make_captions.py's
choose_emoji_events() during the real render, or previewed early by
emoji_planner.py) onto the captioned video via an ffmpeg overlay filter.
Reads each event's stored position_x/position_y fraction if present
(set via drag or the double-click picker in gui_app/mixins/
emoji_preview.py), falling back to a fixed 4-slot round-robin table for
events that predate that feature. New events get their default slot from
a caption-aware version of that table (see default_position_slots()) so
auto-placed emoji land above or below the caption's current text zone
instead of on top of it. Captions are applied before the emoji overlays
in the same final encode. Downloads/caches Twemoji PNGs for plain-unicode
emoji; local "reaction" image assets (assets/emoji/) are used directly.
"""

from __future__ import annotations

import json
import argparse
import subprocess
import sys
import urllib.request
from pathlib import Path
from typing import Any
from encode_settings import FINAL
from pipeline_paths import WORK_DIR

try:
    from .canvas_config import OUTPUT_HEIGHT as CANVAS_HEIGHT, OUTPUT_WIDTH as CANVAS_WIDTH
except ImportError:
    from canvas_config import OUTPUT_HEIGHT as CANVAS_HEIGHT, OUTPUT_WIDTH as CANVAS_WIDTH

try:
    from .render import CAPTION_SAFE_MARGIN_BOTTOM, caption_filter_fragment
except ImportError:
    from render import CAPTION_SAFE_MARGIN_BOTTOM, caption_filter_fragment

try:
    from .pipeline_paths import EMOJI_EVENTS_PATH as EVENTS_PATH
except ImportError:
    from pipeline_paths import EMOJI_EVENTS_PATH as EVENTS_PATH

try:
    from .visual_emphasis import load_render_settings
except ImportError:
    from visual_emphasis import load_render_settings

ROOT = Path(__file__).resolve().parent.parent

EMOJI_DIR = ROOT / "assets" / "emoji"

INPUT_PATH = (
    WORK_DIR
    / "rendered"
    / "short1_captioned.mp4"
)

OUTPUT_PATH = (
    WORK_DIR
    / "rendered"
    / "short1_final.mp4"
)

TWEMOJI_BASE = (
    "https://cdn.jsdelivr.net/gh/"
    "jdecked/twemoji@17.0.3/"
    "assets/72x72/"
)


def subtitle_filter_path(path: Path) -> str:
    """Return the project-relative ASS path used by the subtitles filter."""

    try:
        path = path.resolve().relative_to(ROOT.resolve())
    except (OSError, ValueError):
        pass
    # A drive letter's colon has to survive two rounds of ffmpeg unescaping.
    return str(path).replace("\\", "/").replace(":", r"\\:")


# Simple emoji style.
EMOJI_DURATION = 1.50
EMOJI_SIZE = 175

# How tall a stretch of caption text is assumed to be when keeping default
# emoji placement clear of it. Generous enough for a wrapped multi-line
# caption -- Alignment=2 (bottom-center) grows text upward from its anchor,
# so this is measured upward from caption_anchor_y, not downward.
CAPTION_TEXT_HEIGHT_ESTIMATE_PX = 260
EMOJI_CAPTION_GAP_PX = 30

# How close to the very top/bottom of the canvas (platform status bar /
# like-comment-share UI rail) an auto-placed emoji is still allowed to sit.
# Also the fallback content band when the caller has no source-band reading
# (see render.py's content_band_y_px()) -- e.g. legacy render_settings.json.
EMOJI_TOP_SAFE_Y = 200
EMOJI_BOTTOM_SAFE_Y = 1660  # mirrors render.py's CAPTION_DRAG_MARGIN_BOTTOM floor

# How far from each side edge an auto-placed emoji's left/right slot sits.
# 60px (slot centre x/(W-size) ~= 0.066) read as clinging to the frame edge
# against the signature-style reference (brief-signature-style-followups.md
# item 5) -- 140 is the brief's own suggested first correction, an eyeball
# call to re-check against a rendered frame, not a computed value.
EMOJI_SIDE_MARGIN_PX = 140

# Matches the renderer's default caption anchor even for legacy callers that
# do not provide the current render settings.
DEFAULT_CAPTION_ANCHOR_Y = CANVAS_HEIGHT - CAPTION_SAFE_MARGIN_BOTTOM


def default_position_slots(
    caption_anchor_y: float | None = None,
    content_band: tuple[float, float] | None = None,
) -> list[tuple[int, int]]:
    """
    Build the four round-robin default slots for new emoji events.

    Never centered: a generated emoji sits in one of the two side gutters
    (left/right of the caption column) so it never covers a face or the
    caption text. Vertically it is confined to content_band -- the sharp
    source rectangle inside the 9:16 canvas (see render.py's
    content_band_y_px()) -- falling back to the historical
    EMOJI_TOP_SAFE_Y/EMOJI_BOTTOM_SAFE_Y range when the caller has no band
    reading, so an emoji floating in the blurred fill never reads as a
    mistake. If the caption text would collide with the band's bottom edge,
    the band is pulled up to clear it.
    """

    anchor_y = (
        float(caption_anchor_y)
        if caption_anchor_y is not None
        else float(DEFAULT_CAPTION_ANCHOR_Y)
    )
    top, bottom = content_band or (EMOJI_TOP_SAFE_Y, EMOJI_BOTTOM_SAFE_Y)
    top = float(top)
    bottom = float(bottom)

    caption_top = anchor_y - CAPTION_TEXT_HEIGHT_ESTIMATE_PX - EMOJI_CAPTION_GAP_PX
    bottom = min(bottom, caption_top)
    if bottom < top:
        bottom = top

    left_x = EMOJI_SIDE_MARGIN_PX
    right_x = CANVAS_WIDTH - EMOJI_SIZE - EMOJI_SIDE_MARGIN_PX

    def clamp_y(value: float) -> int:
        return round(max(top, min(bottom - EMOJI_SIZE, value)))

    upper_y = clamp_y(top + (bottom - top) * 0.25 - EMOJI_SIZE // 2)
    lower_y = clamp_y(top + (bottom - top) * 0.65 - EMOJI_SIZE // 2)

    return [
        (left_x, upper_y),
        (right_x, lower_y),
        (right_x, upper_y),
        (left_x, lower_y),
    ]


def console_safe_text(
    value: Any,
    encoding: str | None = None,
) -> str:
    text = str(
        value
    )
    target_encoding = (
        encoding
        or getattr(
            sys.stdout,
            "encoding",
            None,
        )
        or "utf-8"
    )

    return (
        text.encode(
            target_encoding,
            errors="backslashreplace",
        )
        .decode(
            target_encoding,
            errors="replace",
        )
    )


def coerce_emoji_fraction(value) -> float:

    try:
        number = float(value)
    except (TypeError, ValueError):
        return 0.0

    return max(0.0, min(1.0, number))


def coerce_emoji_scale(value) -> float:

    try:
        number = float(value)
    except (TypeError, ValueError):
        return 1.0

    return max(0.5, min(2.0, number))


def emoji_pixel_to_fraction(
    x: float,
    y: float,
    size: float = EMOJI_SIZE,
) -> tuple[float, float]:
    # (x, y) is the top-left corner of the emoji's on-screen box (EMOJI_SIZE
    # * that event's own scale, or plain EMOJI_SIZE for callers that don't
    # know about per-event scale), in canvas pixels. 0.0 = flush against the
    # left/top edge, 1.0 = flush against the right/bottom edge.
    x_span = max(1, CANVAS_WIDTH - size)
    y_span = max(1, CANVAS_HEIGHT - size)

    return (
        coerce_emoji_fraction(x / x_span),
        coerce_emoji_fraction(y / y_span),
    )


def emoji_fraction_to_pixel(
    position_x,
    position_y,
    size: float = EMOJI_SIZE,
) -> tuple[float, float]:

    x_span = max(1, CANVAS_WIDTH - size)
    y_span = max(1, CANVAS_HEIGHT - size)

    return (
        coerce_emoji_fraction(position_x) * x_span,
        coerce_emoji_fraction(position_y) * y_span,
    )


def event_default_position_px(
    index: int,
    caption_anchor_y: float | None = None,
    content_band: tuple[float, float] | None = None,
) -> tuple[int, int]:

    slots = default_position_slots(caption_anchor_y, content_band)
    return slots[index % len(slots)]


def normalize_emoji(emoji: str) -> str:

    emoji = str(emoji).strip()

    if "\\U" in emoji or "\\u" in emoji:

        try:
            emoji = (
                emoji
                .encode("utf-8")
                .decode("unicode_escape")
            )

        except UnicodeDecodeError:
            pass

    return emoji


def emoji_filename(emoji: str) -> str:

    emoji = normalize_emoji(emoji)

    codepoints = []

    for char in emoji:

        value = ord(char)

        if value in (0xFE0E, 0xFE0F):
            continue

        codepoints.append(
            f"{value:x}"
        )

    return "-".join(codepoints) + ".png"


# Signature-style retirement list (docs/briefs/brief-signature-style-followups.md
# item 2): twenty overused/generic Twemoji glyphs, off by default on every
# render path (GUI and batch) -- a profile's "emoji_blocklist" only adds to
# this, never replaces it. Enforced at candidate build time in
# make_captions.py's find_emoji()/find_local_reaction_asset(), and here at
# download time (round 6, item 2) -- see download_emoji()'s own comment for
# why the second point is needed. Lives in this module, not make_captions.py
# where it originated, because download_emoji() needs it and make_captions.py
# already imports from here, not the other way around; make_captions.py
# re-exports it via its own import of this name so its own tests are
# unaffected.
EMOJI_BLOCKLIST_PATH = ROOT / "app" / "emoji_blocklist.json"


def load_emoji_blocklist(path: Path = EMOJI_BLOCKLIST_PATH) -> tuple[str, ...]:
    """Round 6, item 3: the list lives in emoji_blocklist.json (the
    caption_guard_terms.json pattern) so tools/emoji_contact_sheet.py can
    append to it without patching Python source. A missing or corrupt file
    raises rather than returning an empty list -- silently un-retiring every
    glyph would ship exactly what the list exists to stop."""
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise RuntimeError(f"Could not read emoji blocklist {path}: {exc}") from exc
    entries = data.get("entries", []) if isinstance(data, dict) else []
    return tuple(str(entry).strip().lower() for entry in entries if str(entry).strip())


DEFAULT_EMOJI_BLOCKLIST = load_emoji_blocklist()


def normalized_emoji_identity(value: str) -> str:
    """Normalize a plain emoji glyph or escaped-codepoint string (e.g. an
    EMOJI_MAP value) to the bare codepoint-sequence form ("1f602",
    "1f1fa-1f1f8") used for blocklist comparison -- the same normalization
    emoji_filename() uses for its cache filename (strips variation
    selectors, lowercases), minus the ".png" suffix.
    """
    filename = emoji_filename(normalize_emoji(str(value)))
    return filename[:-4] if filename.lower().endswith(".png") else filename


def download_emoji(
    emoji: str,
    *,
    allow_blocked: bool = False,
) -> Path | None:

    EMOJI_DIR.mkdir(
        parents=True,
        exist_ok=True,
    )

    emoji = normalize_emoji(emoji)

    filename = emoji_filename(emoji)

    # Round 6, item 2 (brief-signature-style-round6.md): this is what makes
    # deleting a cached PNG under assets/emoji/ permanent. Checked before
    # the cache-hit branch below, not only before the network fetch below
    # that -- a codepoint added to DEFAULT_EMOJI_BLOCKLIST after a PNG was
    # already cached must stop being served too, not just a freshly
    # re-requested one. Without this check, deleting the file is cosmetic:
    # this function either fetches it right back from the Twemoji CDN, or
    # (for a cached file nobody deleted) keeps serving it, on the very next
    # render that asks for it. This has been explained three times now.
    #
    # allow_blocked exists for exactly one caller: a persistent_emoji.mode
    # "fixed" event (see its "allow_blocked" key in make_captions.py's
    # choose_emoji_events()) -- round 5, item 2's deliberate, user-visible
    # exemption for an explicit per-run glyph choice, which this
    # unconditional check would otherwise silently defeat via
    # prepare_emoji_events()'s "if not path: continue". Every other caller
    # leaves this False.
    if not allow_blocked and normalized_emoji_identity(emoji) in DEFAULT_EMOJI_BLOCKLIST:

        print(
            console_safe_text(
                f"Skipping blocked emoji (retired): {emoji}"
            )
        )

        return None

    output = EMOJI_DIR / filename

    if (
        output.exists()
        and output.stat().st_size > 0
    ):

        print(
            console_safe_text(
                # Round 6, item 3's contact-sheet tool (tools/emoji_contact_sheet.py)
                # parses this exact "[filename]" suffix to find the on-disk
                # asset for a used-emoji line without re-deriving it from the
                # label, which can be a description rather than the codepoint.
                f"Using cached emoji: {emoji} [{filename}]"
            )
        )

        return output

    url = TWEMOJI_BASE + filename

    print(
        console_safe_text(
            f"Downloading emoji: {emoji} [{filename}]"
        )
    )

    try:

        request = urllib.request.Request(
            url,
            headers={
                "User-Agent":
                    "ShortsFactory/1.0"
            },
        )

        with urllib.request.urlopen(
            request,
            timeout=15,
        ) as response:

            data = response.read()

        with output.open(
            "wb"
        ) as f:

            f.write(data)

        return output

    except Exception as exc:

        print(
            console_safe_text(
                f"WARNING: Could not download "
                f"{emoji}: {exc}"
            )
        )

        output.unlink(
            missing_ok=True
        )

        return None


def resolve_event_asset(
    event: dict,
) -> Path | None:

    raw_asset = event.get(
        "asset_path",
        "",
    )

    if not raw_asset:
        raw_asset = event.get(
            "asset",
            "",
        )

    raw_asset = str(
        raw_asset
    ).strip()

    if not raw_asset:
        return None

    path = Path(
        raw_asset
    )

    if not path.is_absolute():
        path = ROOT / path

    try:
        resolved = path.resolve()
        emoji_root = EMOJI_DIR.resolve()

        if not resolved.is_relative_to(
            emoji_root
        ):
            print(
                "WARNING: Ignoring emoji asset outside "
                f"asset folder: {raw_asset}"
            )
            return None

    except OSError:
        # Path resolution genuinely failed (e.g. a symlink loop) -- reject
        # rather than silently skip the asset-folder containment check
        # above.
        print(
            f"WARNING: Could not resolve emoji asset path: {raw_asset}"
        )
        return None

    if not resolved.exists():
        print(
            f"WARNING: Emoji asset not found: "
            f"{raw_asset}"
        )
        return None

    if resolved.suffix.lower() not in {
        ".gif",
        ".png",
    }:
        print(
            "WARNING: Unsupported emoji asset type: "
            f"{resolved.name}"
        )
        return None

    return resolved


def run(
    command: list[str],
) -> None:

    print()
    print("Running:")
    print(" ".join(command))
    print()

    result = subprocess.run(
        command,
        cwd=ROOT,
    )

    if result.returncode != 0:

        raise RuntimeError(
            f"FFmpeg failed with exit code "
            f"{result.returncode}"
        )


def prepare_emoji_events(
    events: list[Any],
) -> list[dict[str, Any]]:
    """
    Resolve each emoji event to a usable local asset (a saved reaction
    image/GIF, or a freshly downloaded emoji glyph), skipping events with
    neither an emoji nor an asset and events whose asset can't be
    resolved/downloaded.
    """
    prepared = []

    for event in events:

        asset_path = resolve_event_asset(
            event
        )

        emoji = normalize_emoji(
            event.get(
                "emoji",
                "",
            )
        )

        if not emoji and not asset_path:
            continue

        if asset_path:
            path = asset_path
            emoji_label = str(
                event.get(
                    "asset_description",
                    "",
                )
                or event.get(
                    "emoji",
                    "",
                )
                or path.stem
            )

            print(
                console_safe_text(
                    # See the matching comment on download_emoji()'s "Using
                    # cached emoji" line -- same "[filename]" suffix, same
                    # reason: emoji_label can be a human description, not
                    # the on-disk name.
                    f"Using local emoji asset: "
                    f"{emoji_label} [{path.name}]"
                )
            )

        else:
            path = download_emoji(
                emoji,
                allow_blocked=bool(event.get("allow_blocked")),
            )
            emoji_label = emoji

        if not path:
            continue

        start = float(
            event.get(
                "start",
                0,
            )
        )

        try:
            requested_end = float(
                event.get(
                    "end",
                    start + EMOJI_DURATION,
                )
            )
        except (TypeError, ValueError):
            requested_end = start + EMOJI_DURATION

        # Trust a stored end (e.g. lengthened/shortened by a manual drag
        # on the editor timeline) over the default duration -- only fall
        # back to it when the stored value is missing or invalid.
        end = (
            requested_end
            if requested_end > start
            else start + EMOJI_DURATION
        )

        prepared.append(
            {
                "id": str(event.get("id", "") or ""),
                "emoji": emoji_label,
                "path": path,
                "start": start,
                "end": end,
                "matched_word": str(event.get("matched_word", "") or ""),
                "position_x": event.get("position_x"),
                "position_y": event.get("position_y"),
                "scale": event.get("scale", 1.0),
                "origin": event.get("origin", ""),
            }
        )

    return prepared


def emoji_input_arguments(prepared: list[dict[str, Any]]) -> list[str]:
    """FFmpeg arguments for the prepared emoji asset inputs only."""

    inputs: list[str] = []
    for event in prepared:
        path = Path(
            event["path"]
        )
        if path.suffix.lower() == ".gif":
            inputs.extend(
                [
                    "-ignore_loop",
                    "0",

                    "-i",
                    str(
                        path
                    ),
                ]
            )
        else:
            inputs.extend(
                [
                    "-loop",
                    "1",

                    "-framerate",
                    "30",

                    "-i",
                    str(
                        path
                    ),
                ]
            )

    return inputs


def build_emoji_inputs(
    prepared: list[dict[str, Any]],
    input_path: Path = INPUT_PATH,
) -> list[str]:
    """
    Build the ffmpeg -i input arguments: one per emoji asset, looped
    (static images) or ignore-looped (animated GIFs) so each covers its
    whole overlay window.
    """
    inputs = ["-i", str(input_path)]
    inputs.extend(emoji_input_arguments(prepared))

    return inputs


def build_emoji_filter_complex(
    prepared: list[dict[str, Any]],
    base_label: str = "[0:v]",
    first_input_index: int = 1,
) -> tuple[str, str]:
    """
    Build the filter_complex chain overlaying every prepared emoji onto
    the base video with a gentle upward-float + horizontal-sway
    animation, chaining each overlay stage onto the previous stage's
    output. Returns (filter_complex, final_output_label) -- the label
    the caller should -map.
    """
    filters = []

    current = base_label

    for index, event in enumerate(
        prepared
    ):

        input_label = f"[{first_input_index + index}:v]"

        emoji_label = (
            f"[emoji{index}]"
        )

        output_label = (
            f"[ov{index}]"
        )

        start = float(
            event["start"]
        )

        end = float(
            event["end"]
        )

        # The trimmed clip and its float-upward animation must span the
        # actual requested display window (which may have been lengthened
        # or shortened by a manual drag on the editor timeline), not a
        # fixed constant -- otherwise the overlay silently vanishes at
        # the old fixed duration regardless of what `end` says.
        duration = max(
            0.1,
            end - start,
        )

        event_scale = coerce_emoji_scale(
            event.get("scale", 1.0)
        )
        event_size = max(
            1,
            round(EMOJI_SIZE * event_scale),
        )

        stored_x = event.get("position_x")
        stored_y = event.get("position_y")

        if stored_x is not None and stored_y is not None:
            x, y = emoji_fraction_to_pixel(
                stored_x,
                stored_y,
                size=event_size,
            )
        else:
            x, y = event_default_position_px(
                index
            )

        # Prepare a normal static full-color emoji.
        #
        # It has its own (possibly manually resized) size and its own
        # finite duration.
        filters.append(
            f"{input_label}"
            f"format=rgba,"
            f"scale="
            f"{event_size}:"
            f"{event_size},"
            f"trim="
            f"duration={duration},"
            f"setpts="
            f"PTS-STARTPTS+{start}/TB"
            f"{emoji_label}"
        )

        # Gentle motion:
        #
        # - slowly floats upward
        # - tiny horizontal sway
        #
        # No bouncing or duplicate layers. A persistent emoji (origin ==
        # "persistent", see make_captions.py's persistent-emoji injection)
        # is a title-bar element pinned for the whole clip, not a reaction --
        # it stays put rather than swaying/floating for its entire duration.
        is_persistent = event.get("origin") == "persistent"
        local_time = (
            f"(t-{start})"
        )

        moving_x = (
            f"{x}"
            if is_persistent
            else f"{x}+8*sin(4*{local_time})"
        )

        moving_y = (
            f"{y}"
            if is_persistent
            else f"{y}-22*({local_time}/{duration})"
        )

        filters.append(
            f"{current}"
            f"{emoji_label}"
            f"overlay="
            f"x='{moving_x}':"
            f"y='{moving_y}':"
            f"eof_action=pass:"
            f"repeatlast=0:"
            f"enable="
            f"'between(t,{start},{end})'"
            f"{output_label}"
        )

        current = output_label

    return ";".join(filters), current


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Composite captions and emoji overlays onto a render."
    )
    parser.add_argument(
        "--input",
        default=str(INPUT_PATH),
        help="Input video path.",
    )
    parser.add_argument(
        "--output",
        default=str(OUTPUT_PATH),
        help="Output video path.",
    )
    parser.add_argument(
        "--captions",
        default="",
        help="Optional ASS captions path to burn before emoji overlays.",
    )
    parser.add_argument(
        "--title",
        default="",
        help="Optional persistent-title ASS path to burn below captions.",
    )
    parser.add_argument(
        "--speed",
        type=float,
        default=1.0,
        help="Speed the picture up in this same encode. The sound is left for later.",
    )
    return parser.parse_args()


def resolve_project_path(value: str) -> Path:
    path = Path(value).expanduser()
    if not path.is_absolute():
        path = ROOT / path
    return path.resolve()


def main() -> int:

    args = parse_args()
    input_path = resolve_project_path(args.input)
    output_path = resolve_project_path(args.output)
    captions_path = (
        resolve_project_path(args.captions)
        if str(args.captions).strip()
        else None
    )
    title_path = (
        resolve_project_path(args.title)
        if str(args.title).strip()
        else None
    )

    print()
    print("=== STEP 9: Rendering captions and colorful emojis ===")
    print()

    if not input_path.exists():

        print(
            f"ERROR: Video not found: "
            f"{input_path}"
        )

        return 1

    emoji_enabled = bool(
        load_render_settings().get(
            "emoji_enabled",
            True,
        )
    )
    print(
        f"Emoji: {'ON' if emoji_enabled else 'OFF'}"
    )

    if not emoji_enabled:
        print(
            "Emoji disabled -- rendering captions without emoji overlays."
        )

    events = []
    if emoji_enabled and EVENTS_PATH.exists():
        with EVENTS_PATH.open(
            "r",
            encoding="utf-8",
        ) as f:
            data = json.load(f)

        events = data.get(
            "events",
            [],
        )

    if not events and captions_path is None:
        print("No emoji events found.")
        return 0

    prepared = prepare_emoji_events(
        events
    )

    if not prepared and captions_path is None:

        print(
            "No emoji assets available."
        )

        return 0

    print(f"Emoji events ready: {len(prepared)}")

    inputs = build_emoji_inputs(
        prepared,
        input_path,
    )

    filter_parts = []
    current = "[0:v]"
    if title_path is not None:
        filter_parts.append(
            f"[0:v]subtitles=filename={subtitle_filter_path(title_path)}[titled]"
        )
        current = "[titled]"
    if captions_path is not None:
        filter_parts.append(
            f"{current}{caption_filter_fragment(captions_path)}[captioned]"
        )
        current = "[captioned]"

    if prepared:
        emoji_filters, current = build_emoji_filter_complex(
            prepared,
            current,
        )
        filter_parts.append(emoji_filters)

    speeding = abs(args.speed - 1.0) > 1e-9
    if speeding:
        filter_parts.append(f"{current}setpts=PTS/{args.speed:.6f}[fast]")
        current = "[fast]"

    filter_complex = ";".join(filter_parts)

    command = [
        "ffmpeg",
        "-y",

        *inputs,

        "-filter_complex",
        filter_complex,

        "-map",
        current,

        "-map",
        "0:a?",

        "-c:v",
        "libx264",

        *FINAL,

        "-c:a",
        "copy",

        # The sound still has its full length here when only the picture is
        # sped up: sound effects are placed first, then it catches up.
        *(() if speeding else ("-shortest",)),

        "-movflags",
        "+faststart",

        str(output_path),
    ]

    run(command)

    # Preserve the legacy standalone invocation. Production passes distinct
    # input/output paths so captions and emojis share one encode.
    if (
        input_path == INPUT_PATH.resolve()
        and output_path == OUTPUT_PATH.resolve()
        and output_path.exists()
    ):
        input_path.unlink(missing_ok=True)
        output_path.replace(input_path)
        final_path = input_path
    else:
        final_path = output_path

    print()
    print(
        "Emoji overlay complete."
    )

    print(
        f"Final video: "
        f"{final_path}"
    )

    print()

    return 0


if __name__ == "__main__":

    raise SystemExit(
        main()
    )
