# Brief — Signature style profile for batch Shorts

Goal: make `tools/batch_shorts.py` produce Shorts that match the reference
video's editing style exactly, with no GUI step. Everything below is a
profile value or a planner rule — no new hand-editing.

Reference measured from the uploaded example (720x1280, 46.76s), scaled to
the 1080x1920 canvas. Normalized fractions, not pixels, so the numbers
survive a canvas change.

---

## 0. What the reference actually looks like

| Element | Measured (normalized) |
|---|---|
| Upper blur band | y 0.000 - 0.338 |
| Sharp content band | y 0.338 - 0.648 |
| Lower blur band | y 0.648 - 1.000 |
| Persistent title | left edge x 0.083, text centre y 0.259 (in upper blur) |
| Persistent emoji | centre (0.725, 0.242), ~0.16 of width (~173px @1080) |
| Roaming emoji | centre (0.354, 0.400) — inside content band, left of centre |
| Captions | 2 lines, horizontally centred, last line bottom ~0.687 |
| Caption style | large bold white, heavy black outline, active word yellow |

The persistent emoji measures ~173px at 1080 wide — `EMOJI_SIZE = 175`
already matches. No scale work needed for it.

**The band boundaries are source-aspect-dependent.** 0.338 / 0.648 are what a
4:3 source produces in a 9:16 frame. A 16:9 episode gives a much thinner
content band. Do **not** hardcode these — add a helper that derives them:

```python
# render.py
def content_band_y_px(render_settings: dict) -> tuple[float, float]:
    """(top, bottom) of the sharp source rectangle inside the 9:16 canvas."""
```

It already has the portrait-composition geometry in `_compose_portrait`
(`portrait_plan`); expose the same numbers rather than recomputing them.
Every placement rule below reads this helper.

---

## 1. `profiles/signature.json`

New file — leave `profiles/default.json` alone so the Phase A regression
baseline still reproduces.

```json
{
  "name": "signature",
  "created": "2026-09-23",

  "fx_intensity": 200,
  "visual_fx_strength": 75,
  "auto_cut_aggression": 75,
  "sfx_mode": "auto",
  "sfx_intensity": 75,

  "standard_video_speed": 1.65,
  "standard_audio_pitch_semitones": 0.3,

  "caption_position_y": 0.66,

  "persistent_title": {
    "x": 0.30,
    "y": 0.24,
    "width": 0.60,
    "scale": 1.0,
    "active": true
  },

  "persistent_emoji": {
    "enabled": true,
    "emoji": "😿",
    "position_x": 0.769,
    "position_y": 0.217,
    "scale": 1.0
  },

  "emoji_enabled": true,
  "emoji_max_gap_seconds": 6.0,
  "emoji_duration_seconds": 3.0,
  "emoji_placement": "sides",
  "emoji_band": "content",

  "music": null
}
```

**One thing to confirm on review:** "Max filters, sound fx, and autocutting at
75%" is read here as *filters at max (200), SFX 75, autocut 75*. Visual FX
Strength was not specified and is set to 75 to match. If the intent was
"filters, SFX and autocut all at 75", change `fx_intensity` to 150 (75% of
the 0-200 range) and re-render one clip.

---

## 2. Emoji placement — the centred default has to go

`emoji_overlay.py:103 default_position_slots()` currently returns
`[(centre_x, y)] * 4` — every auto emoji lands horizontally centred. That is
the single line producing the behaviour being complained about.

Replace with alternating left/right slots, vertically inside the content band:

```python
EMOJI_SIDE_MARGIN_PX = 60

def default_position_slots(caption_anchor_y=None, content_band=None):
    """Alternating left/right slots inside the sharp source band.

    Never centred: a generated emoji sits in one of the two side gutters so
    it never covers a face or the caption column. Vertically it is confined
    to the sharp content band -- an emoji floating in the blurred fill reads
    as a mistake.
    """
    top, bottom = content_band or (EMOJI_TOP_SAFE_Y, EMOJI_BOTTOM_SAFE_Y)
    left_x = EMOJI_SIDE_MARGIN_PX
    right_x = CANVAS_WIDTH - EMOJI_SIZE - EMOJI_SIDE_MARGIN_PX
    upper_y = round(top + (bottom - top) * 0.25) - EMOJI_SIZE // 2
    lower_y = round(top + (bottom - top) * 0.65) - EMOJI_SIZE // 2
    clamp = lambda y: max(round(top), min(round(bottom) - EMOJI_SIZE, y))
    return [
        (left_x,  clamp(upper_y)),
        (right_x, clamp(lower_y)),
        (right_x, clamp(upper_y)),
        (left_x,  clamp(lower_y)),
    ]
```

`caption_anchor_y` stays in the signature (callers pass it) but is now only a
guard: if the content band's lower edge would collide with the caption text
block (`caption_anchor_y - CAPTION_TEXT_HEIGHT_ESTIMATE_PX`), pull `bottom`
up to that line.

`event_default_position_px(index, ...)` already does `slots[index % len]`, so
round-robin across the four slots comes free and consecutive emoji alternate
sides.

---

## 3. Emoji coverage — a gap rule, not a count

Today (`make_captions.py`): `MAX_EMOJI_EVENTS = 3`,
`MIN_EMOJI_SPACING_SECONDS = 4.5`, `EMOJI_DURATION_SECONDS = 1.50`, and
`choose_emoji_events` picks a target count from three duration buckets. A 90s
clip gets 3 emoji lasting 1.5s each — 4.5s of coverage in 90s.

Change the target from a count to a coverage guarantee:

1. Read `emoji_max_gap_seconds` (default 6.0) and `emoji_duration_seconds`
   (default 3.0) from render settings, alongside the existing
   `min_emoji_events`.
2. `required = ceil(clip_duration / emoji_max_gap_seconds)`. Use it as the
   effective floor: `effective_min = max(MIN_EMOJI_EVENTS, min_events, required)`,
   and raise `effective_max` to match. For a 60s clip at 6s that is 10 events,
   not 3.
3. Event end becomes `start + emoji_duration_seconds` (clamped to `clip_end`).
4. `MIN_EMOJI_SPACING_SECONDS` must not exceed the gap target, or the filler
   loop starves. Derive it: `spacing = min(4.5, emoji_max_gap_seconds * 0.6)`.
5. **Verify the gap, don't assume it.** After selection, walk the sorted
   events and assert no gap between one event's `end` and the next event's
   `start` exceeds `emoji_max_gap_seconds`; also check the head (clip start ->
   first event) and tail. Log the largest gap found. If the filler loop could
   not close a gap, say so in the clip log rather than silently shipping it.

The filler loop's even-spacing already does most of the work — it just has
never been asked for more than 3 events.

---

## 4. Persistent emoji

New concept: one emoji pinned for the whole clip, sitting beside the title in
the upper blur band. It is **exempt** from the content-band and side-gutter
rules in section 2 — it is a title-bar element, not a reaction.

- Emit it as an `EMOJI` clip with `"origin": "persistent"`, `start = 0`,
  `end = clip_duration`, and `position_x`/`position_y` taken verbatim from the
  profile.
- Exclude `origin == "persistent"` from the gap check in section 3 (the user's
  rule: "not counting the persistent one").
- Exclude it from the `used_emojis` de-dup set, so a roaming emoji of the same
  glyph is still allowed later.
- It must survive `replace_kind_clips(..., preserve_manual=True)` the same way
  a manual clip does.

Choosing which emoji: for now take it from the profile (a per-show constant,
as in the reference). A per-clip choice from the ranker's hook is a later
task, not this one.

---

## 5. Persistent title in batch

The title text already exists — task 17 produces a short catchy title per
clip. The wiring gap is that `persistent_title` lives in the **editor asset
plan** (`persistent_title_from_plan`), not in `render_settings.json`.

So `batch_shorts.py` must, per clip:

1. Write the ranker's title through `set_persistent_title_on_plan(plan, title)`.
2. Apply the profile transform through `set_persistent_title_transform_on_plan(
   plan, x=..., y=..., width=..., active=True)`.
3. Save the plan **before** invoking `render.py`, alongside the
   `source_video` / `selection_start` / `selection_end` keys it already writes.

Note the title's y clamp is 0.02-0.82 and x clamp 0.08-0.92 — 0.30 / 0.24 are
inside both. Style is Alignment 8 with an explicit `\pos`, so `y` is the top
of the text, not its centre.

Title length: the reference is one word. `MAX_TITLE_CHARACTERS` is 180, which
will wrap badly at `width: 0.60`. Cap the batch-supplied title at ~24
characters and fall back to truncating on a word boundary.

---

## 6. Captions

`caption_position_y: 0.66` puts the caption block's bottom anchor just into
the top of the lower blur band, matching the reference. Alignment 2 means
text grows upward from that anchor, so a two-line caption straddles the
content/blur boundary exactly as in the example.

`clamp_caption_drag_position` allows 0.073-0.865, so 0.66 passes through
untouched. Nothing else changes — the existing karaoke highlight, outline and
weight already match the reference.

---

## 7. Test

One live batch run on `input/s17e9b farmers market feud.mp4` with
`--profile profiles/signature.json`, 3 clips.

Checks, in order:

1. `render_settings.json` for clip 1 shows `source_video` /
   `selection_start` / `selection_end` — and the clip log shows
   `STEP 2: Preparing selected transcript from imported source cache`.
   (Without this STEP 2 silently re-transcribes the whole episode per clip.)
2. `editor_asset_plan.json` has a `persistent_title` block with the ranker's
   title and the profile transform.
3. EMOJI clips: exactly one with `origin: "persistent"` spanning `0 -> duration`;
   the rest inside the content band with `position_x` either < 0.25 or > 0.70
   (never near 0.5).
4. Largest non-persistent emoji gap, printed by the check in section 3, is
   <= 6.0s including head and tail.
5. Open the rendered MP4 and compare a frame at 25%, 50% and 75% against the
   reference. This is the one that actually decides it — the numbers above are
   measured from one video and will need a nudge.

Unit tests for `default_position_slots` (never returns a centred x, always
inside the band) and for the gap computation (a 60s clip at 6s yields >= 10
events) are necessary but not sufficient here.

---

## 8. Emoji assets — what is safe to delete

`assets/emoji/` holds two different kinds of file that behave differently:

**Twemoji codepoint files** — named like `1f602.png`. These are a *cache*.
`download_emoji()` re-fetches any missing one from the Twemoji CDN on the next
render. Deleting them frees space and changes nothing. To actually stop an
emoji appearing, remove its entry from `EMOJI_MAP` in `make_captions.py`
(line ~216, 92 word -> codepoint entries).

**Local reaction assets** — named like `talktowall.png`, `spongebob dance.png`,
`gasp.png`. These are discovered by scanning the directory
(`load_local_reaction_assets`) and matched on trigger words by
`find_local_reaction_asset()`. Deleting one removes it from the scan
permanently — that is the safe, correct way to retire it. Nothing re-downloads
these.

Caveat: any **already-generated** `editor_asset_plan.json` holding an
`asset_path` pointing at a deleted file will fail to composite on re-render.
Regenerate emoji for those clips, or delete the stale plans.
