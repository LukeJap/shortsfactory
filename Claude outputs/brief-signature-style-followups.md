# Brief — Signature style follow-ups (1 of 5 blocks the others)

Five items, in dependency order. Item 1 is a prerequisite for item 2 — do not
reorder them. Items 3-5 are independent and can be done in any order.

---

## 1. Emoji reuse in the filler loop  *(do this first)*

Symptom from the signature live test: clip 2 logged
`WARNING: emoji coverage gap 8.0s exceeds target 6.0s`. The checker is
correct; the output is not. An 8-second hole is a visible defect in a shipped
Short, so this is a bug, not a warning to live with.

Cause to confirm before fixing: `choose_emoji_events()` maintains
`used_emojis` (keyed on `asset_path`, falling back to the glyph) and skips any
candidate whose identity is already used. Under the old `MAX_EMOJI_EVENTS = 3`
that never bound. Under the gap rule a 60s clip needs ~10 events, and the pool
of *distinct* matched emoji in one clip's transcript is often smaller than
that. The filler loop then has nothing left to place.

Verify by logging, for the failing clip, the number of distinct candidate
identities found versus the number of events required. If distinct < required,
that is the cause.

Fix: two-pass selection.

1. **Pass 1 — distinct only.** Current behaviour, unchanged. Prefer variety.
2. **Pass 2 — reuse allowed.** Only runs if a gap still exceeds
   `emoji_max_gap_seconds` after pass 1. Reuse is permitted, subject to a
   *reuse* spacing floor: the same identity may not reappear within
   `emoji_reuse_spacing_seconds` (default 15.0, new profile key). The ordinary
   `MIN_EMOJI_SPACING_SECONDS` still applies between any two events.

A repeated emoji 20 seconds later is better than eight dead seconds. Variety
stays the preference; it stops being a veto.

Keep the gap check and its log line exactly as built — after this change a
warning means the clip genuinely has no usable word near the hole, which is
worth seeing.

---

## 2. Emoji blocklist  *(depends on item 1)*

Twenty Twemoji glyphs are to be retired. They are all codepoint-cache files,
so **deleting the PNGs does nothing** — `download_emoji()` re-fetches each one
from the CDN on the next render. The block has to happen in selection.

The twenty, by codepoint:

```
1f3c3  runner          1f3e0  house           1f4a1  light bulb
1f4a5  collision       1f4b0  money bag       1f4fc  videocassette
1f6aa  door            1f6ab  prohibited      1f6d1  stop sign
1f9e0  brain           1f60a  smiling face    1f62e  face with open mouth
1f440  eyes            1f442  ear             1f480  skull
1f525  fire            1f602  face with tears 1f914  thinking face
23f0   alarm clock     274c   cross mark
```

**Why this order matters:** removing 20 glyphs shrinks the distinct-candidate
pool that item 1 is about. Landing the blocklist first makes the gap warnings
more frequent, not less. Item 1 first, then this.

Design:

- New profile key `emoji_blocklist`, a list of strings. A repo-level default
  list lives beside it (`profiles/emoji_blocklist.json` or a module constant)
  so it applies to the GUI path too, with the profile able to extend it.
- Entries match **either** a normalized codepoint sequence (`"1f602"`,
  `"1f1fa-1f1f8"`) **or** a local asset stem (`"talktowall"`). One list, two
  kinds — so retiring a local reaction asset later needs no new mechanism and
  no file deletion.
- Normalize before comparing: strip variation selectors (`FE0E`/`FE0F`) and
  lowercase, exactly as `emoji_filename()` already does. `1f602` must block
  😂 whether or not it arrives with a variation selector.
- Enforce at **candidate build time**, not at render time. A blocked word
  simply produces no candidate, so the selector moves on to the next word
  naturally. Blocking later would leave holes the gap logic has already
  counted as filled.
- Enforce in the shared helper both paths call (`find_emoji()` /
  `find_local_reaction_asset()`), so `make_captions.py` and
  `emoji_planner.py` cannot drift. A test that asserts both paths reject the
  same identity is the guard.
- The **persistent emoji is exempt.** It is named explicitly in the profile;
  an explicit choice outranks the blocklist.

Leave `EMOJI_MAP` alone. Deleting entries there would work but scatters the
policy across 92 lines of dict and leaves no record of what was retired or
why. One list, one place, hashed into the profile.

Cache files: the 20 PNGs can be deleted or left. Deleting frees a little
space; they will not come back once nothing selects them. Not worth a step.

---

## 3. Decide what "SFX at 75%" means — or drop the key

`sfx_intensity: 75` is in `profiles/signature.json` and wired to nothing. This
is a flaw in the original brief, not the implementation: it specified a knob
the app does not have. The app has `sfx_mode` (a mode string) and per-clip
`gain_db`, with nothing in between.

A dead key in a file whose hash is stamped on every finished Short is worse
than no key, because a future edit to it will silently do nothing while the
hash claims the render changed. Same for `emoji_placement` and `emoji_band`,
which are also recorded and unread.

Two options:

- **Drop all three keys.** Honest, immediate, zero risk. `emoji_placement` and
  `emoji_band` describe behaviour that is now unconditional anyway.
- **Implement `sfx_intensity` as density.** Scale `sfx_engine.py`'s
  events-per-minute target by `sfx_intensity / 100`, leaving `gain_db` alone.
  Density is almost certainly the intent — "more sound effects", not "louder
  sound effects".

Recommended: drop `emoji_placement` and `emoji_band` now, and implement
`sfx_intensity` as density as its own small task. Do not leave it recorded and
inert in the meantime.

---

## 4. Short titles from the ranker, not truncation

The live test produced `"Feud forgotten for a taste sensation"` →
`"Feud forgotten for a"`. A title that stops mid-phrase reads as a bug to a
viewer, which is worse than a title that is merely bland.

Truncation is the wrong layer. The ranker already generates titles and hooks
(task 17); give it the length constraint in the prompt — "at most 4 words" —
so it produces something that is actually a title at that length.

Two cautions from the scoring-pipeline rules, both of which have bitten this
model before:

- **Do not put an example title in the prompt.** `llama3.1:8b` copied example
  phrasing verbatim four separate times. State the constraint as a rule.
- Keep this in the **existing** titling call. A separate call per candidate
  for shortening would double the wall clock for no gain.

Keep word-boundary truncation as the fallback for when the model overruns.
Log when it fires — if it fires often, the prompt constraint is not working
and that is worth knowing.

---

## 5. Check the side margin against the reference

Roaming emoji currently land at x ≈ 0.066 / 0.934 — effectively flush to the
frame edge. The reference video's roaming emoji sits at centre x ≈ 0.354, well
inside the picture.

`EMOJI_SIDE_MARGIN_PX = 60` was a guess in the original brief and looks too
aggressive. Pull a frame from a rendered clip, compare against the reference,
and if the emoji reads as clinging to the border raise the margin to ~140 and
re-render one clip. This is an eyeball decision, not a computed one.

---

## Test

Items 1 and 2 together, one live batch run, 3 clips, `profiles/signature.json`:

1. No clip logs a coverage-gap warning. If one does, its log line shows
   distinct-candidates >= required — i.e. the warning is now about a genuine
   transcript gap, not pool exhaustion.
2. Grep every clip's `editor_asset_plan.json` for the 20 blocked codepoints:
   zero hits among non-persistent EMOJI clips.
3. The persistent emoji still appears on every clip, even if its glyph is on
   the blocklist.
4. GUI "Generate emojis" on the same selection produces the same identities as
   the batch path — the two-path parity check.

Unit tests: blocklist normalization (with and without variation selector),
reuse spacing honoured in pass 2, pass 2 not entered when pass 1 already
closes every gap.
