r"""Emoji review surface (docs/briefs/brief-signature-style-round6.md item 3).

Retiring an emoji used to mean matching thumbnails to hex filenames in a file
browser, which left the blocklist under-inclusive (1f632 "astonished" was
missed while its look-alike 1f62e was listed). This reads a batch's clip logs,
collects every emoji asset the pipeline actually handed to ffmpeg, and writes
one self-contained HTML contact sheet -- image, identity, and how many times it
appeared -- so look-alike pairs sit side by side and "which of these do I not
want" is answered by looking.

    .\.venv\Scripts\python.exe tools\emoji_contact_sheet.py sheet `
        --batch-dir batches\signature_round4_verify3
    # open the HTML, note the identities to drop, then:
    .\.venv\Scripts\python.exe tools\emoji_contact_sheet.py retire 1f632 29067-talktowall

`retire` appends to app/emoji_blocklist.json. It refuses an identity that is in
make_captions.FALLBACK_EMOJI_ROTATION: that rotation is indexed with
`% len(...)` and its disjointness from the blocklist is a tested invariant, so
retiring one of its members needs a replacement member first, not a bare append.

Logs written before round 6 have no "[filename]" suffix on the emoji lines; the
identity is recovered from the label instead (see resolve_usage_entry).
"""
from __future__ import annotations

import argparse
import base64
import html
import json
import re
import sys
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
APP_DIR = ROOT / "app"
if str(APP_DIR) not in sys.path:
    sys.path.insert(0, str(APP_DIR))

from emoji_overlay import (  # noqa: E402
    EMOJI_BLOCKLIST_PATH,
    EMOJI_DIR,
    load_emoji_blocklist,
    normalized_emoji_identity,
)
from make_captions import FALLBACK_EMOJI_ROTATION  # noqa: E402

USED_LINE_RE = re.compile(
    r"^(?P<kind>Using cached emoji|Downloading emoji|Using local emoji asset): "
    r"(?P<label>.*?)(?: \[(?P<filename>[^\]]+)\])?\s*$"
)
ASSET_EXTENSIONS = (".png", ".gif")


def parse_used_lines(text: str) -> list[tuple[str, str, str | None]]:
    """(kind, label, filename-or-None) for every emoji-usage line in a log."""
    found = []
    for line in text.splitlines():
        match = USED_LINE_RE.match(line.strip())
        if match:
            found.append((match["kind"], match["label"].strip(), match["filename"]))
    return found


def resolve_usage_entry(
    kind: str, label: str, filename: str | None, emoji_dir: Path = EMOJI_DIR
) -> str | None:
    """Asset filename for one log line, or None if it can't be pinned down.

    New-format lines carry the filename. Old-format lines: a Twemoji label is
    an (escaped) glyph, so its filename is its normalized codepoint identity;
    a local-asset label is a description or a stem, so match it against the
    files actually on disk and give up (None) rather than guess on ambiguity.
    """
    if filename:
        return filename
    if kind != "Using local emoji asset":
        return normalized_emoji_identity(label) + ".png"
    wanted = re.sub(r"\s+", "-", label.strip().lower())
    matches = sorted(
        path.name
        for path in emoji_dir.iterdir()
        if path.suffix.lower() in ASSET_EXTENSIONS
        and (path.stem.lower() == wanted or path.stem.lower().endswith(f"-{wanted}"))
    ) if emoji_dir.is_dir() else []
    return matches[0] if len(matches) == 1 else None


def identity_of(filename: str) -> str:
    return Path(filename).stem.lower()


def collect_usage(batch_dir: Path, emoji_dir: Path = EMOJI_DIR) -> tuple[dict[str, dict[str, Any]], int]:
    """{filename: {"count": n, "clips": {log names}}} plus a count of usage
    lines that could not be resolved to a file."""
    counts: Counter[str] = Counter()
    clips: dict[str, set[str]] = defaultdict(set)
    unresolved = 0
    for log_path in sorted(batch_dir.glob("*.log")):
        text = log_path.read_text(encoding="utf-8", errors="replace")
        for kind, label, filename in parse_used_lines(text):
            resolved = resolve_usage_entry(kind, label, filename, emoji_dir)
            if resolved is None:
                unresolved += 1
                continue
            counts[resolved] += 1
            clips[resolved].add(log_path.name)
    usage = {name: {"count": counts[name], "clips": clips[name]} for name in counts}
    return usage, unresolved


def rotation_identities() -> set[str]:
    return {normalized_emoji_identity(glyph) for glyph in FALLBACK_EMOJI_ROTATION}


def _thumbnail_src(path: Path) -> str | None:
    if not path.is_file():
        return None
    mime = "image/gif" if path.suffix.lower() == ".gif" else "image/png"
    return f"data:{mime};base64," + base64.b64encode(path.read_bytes()).decode("ascii")


def render_sheet_html(
    usage: dict[str, dict[str, Any]],
    unresolved: int,
    batch_name: str,
    blocklist: tuple[str, ...],
    emoji_dir: Path = EMOJI_DIR,
) -> str:
    retired = set(blocklist)
    in_rotation = rotation_identities()
    cards = []
    ordered = sorted(usage.items(), key=lambda item: (-item[1]["count"], item[0]))
    for filename, info in ordered:
        identity = identity_of(filename)
        badges = []
        if identity in retired:
            badges.append('<span class="badge retired">already retired</span>')
        if identity in in_rotation:
            badges.append('<span class="badge rotation">fallback rotation</span>')
        src = _thumbnail_src(emoji_dir / filename)
        img = f'<img src="{src}" alt="">' if src else '<div class="missing">file missing</div>'
        cards.append(
            f'<div class="card">{img}<div class="id">{html.escape(identity)}</div>'
            f'<div class="n">{info["count"]}&times; in {len(info["clips"])} clip(s)</div>'
            f'{"".join(badges)}</div>'
        )
    note = f"<p>{unresolved} usage line(s) could not be resolved to a file.</p>" if unresolved else ""
    return (
        "<!doctype html><meta charset='utf-8'><title>Emoji contact sheet</title>"
        "<style>body{font:14px sans-serif;background:#161616;color:#ddd;margin:16px}"
        ".grid{display:flex;flex-wrap:wrap;gap:12px}"
        ".card{width:150px;background:#222;border-radius:8px;padding:10px;text-align:center}"
        ".card img{width:110px;height:110px;object-fit:contain}"
        ".id{font-family:monospace;margin-top:6px;word-break:break-all}.n{color:#999}"
        ".badge{display:block;font-size:11px;margin-top:4px;border-radius:4px;padding:1px 4px}"
        ".retired{background:#5a2a2a}.rotation{background:#5a4a1a}"
        ".missing{height:110px;line-height:110px;color:#777}</style>"
        f"<h2>Emoji actually used &mdash; {html.escape(batch_name)}</h2>"
        f"<p>{len(usage)} distinct asset(s). Retire with: "
        "<code>tools\\emoji_contact_sheet.py retire &lt;identity&gt; ...</code></p>"
        f"{note}<div class='grid'>{''.join(cards)}</div>"
    )


def retire_identities(
    identities: list[str], blocklist_path: Path = EMOJI_BLOCKLIST_PATH
) -> tuple[list[str], list[str], list[str]]:
    """Append identities to the blocklist file. Returns (added, already
    present, refused). Refused = a FALLBACK_EMOJI_ROTATION member."""
    current = list(load_emoji_blocklist(blocklist_path))
    protected = rotation_identities()
    added, already, refused = [], [], []
    for raw in identities:
        identity = re.sub(r"\.(png|gif)$", "", raw.strip().lower())
        if not identity:
            continue
        if identity in protected:
            refused.append(identity)
        elif identity in current:
            already.append(identity)
        else:
            current.append(identity)
            added.append(identity)
    if added:
        data = json.loads(blocklist_path.read_text(encoding="utf-8"))
        data["entries"] = current
        blocklist_path.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
    return added, already, refused


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    sub = parser.add_subparsers(dest="command", required=True)
    sheet = sub.add_parser("sheet", help="write an HTML contact sheet for a batch")
    sheet.add_argument("--batch-dir", required=True, type=Path)
    sheet.add_argument("--out", type=Path, help="default: <batch-dir>/emoji_contact_sheet.html")
    retire = sub.add_parser("retire", help="append identities to app/emoji_blocklist.json")
    retire.add_argument("identities", nargs="+")
    retire.add_argument(
        "--delete-files",
        action="store_true",
        help="also delete the cached Twemoji PNG (codepoint names only; permanent, "
        "since download_emoji() refuses blocked codepoints)",
    )
    args = parser.parse_args(argv)

    if args.command == "sheet":
        if not args.batch_dir.is_dir():
            print(f"Batch directory not found: {args.batch_dir}")
            return 2
        usage, unresolved = collect_usage(args.batch_dir)
        out = args.out or args.batch_dir / "emoji_contact_sheet.html"
        out.write_text(
            render_sheet_html(usage, unresolved, args.batch_dir.name, load_emoji_blocklist()),
            encoding="utf-8",
        )
        print(f"{len(usage)} distinct emoji asset(s), {unresolved} unresolved -> {out}")
        return 0

    added, already, refused = retire_identities(args.identities)
    for identity in added:
        print(f"retired: {identity}")
        if args.delete_files and re.fullmatch(r"[0-9a-f]+(?:-[0-9a-f]+)*", identity):
            (EMOJI_DIR / f"{identity}.png").unlink(missing_ok=True)
    for identity in already:
        print(f"already retired: {identity}")
    for identity in refused:
        print(
            f"REFUSED: {identity} is in FALLBACK_EMOJI_ROTATION (make_captions.py). Replace "
            "that member first, then retire it -- the rotation must stay disjoint from the list."
        )
    return 1 if refused else 0


if __name__ == "__main__":
    raise SystemExit(main())
