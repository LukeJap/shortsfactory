# Brief — Signature style, round 3 (six defects from the live renders)

Measured from three player screenshots of the farmers-market batch. Method,
so the numbers are checkable: the player is 585px wide and the video is 9:16,
so full video height is 1040px and the video's top edge sits at y=25 in the
screenshot. Normalized coordinate = (screenshot_y - 25) / 1040. The control
bar hides the bottom ~125px of the video, which is why the frame looks
shorter than it is — do not measure against the visible height.

Two elements are already correct and should not be touched: the persistent
title (measured centre x 0.31, top y 0.245 — profile says 0.30 / 0.24) and the
persistent emoji (measured centre x 0.727 — profile 0.769 as a fraction works
out to 0.725). The geometry work from round 1 landed.

---

## 1. Captions — wrong on both axes, two separate causes

### 1a. Vertical: the profile value is not reaching the renderer

Measured caption block bottom across the three clips: **y ≈ 0.84**.
`profiles/signature.json` says `caption_position_y: 0.66`. The *default* with
no override would be 0.6875 (`CAPTION_SAFE_MARGIN_BOTTOM = 600` of 1920).

0.84 is neither the profile value nor the default, so this is not simply "the
profile key was dropped" — something downstream is positioning captions
independently. Find it before changing any number:

1. `grep caption_position_y` in the clip's `output/render_settings.json`. If
   absent, `RENDER_SETTINGS_KEYS` in `batch_shorts.py` is missing it.
2. If present, dump the actual `force_style` / `\pos` string that
   `caption_filter_fragment()` hands ffmpeg for that clip. Compare the MarginV
   or `\pos` y against 0.66 * 1920 = 1267.
3. If the fragment is right and the render is still at 0.84, the burn-in is
   being done by a different path than the one that read the setting.

Do not skip to step 3's fix. A number that is neither the configured value nor
the documented default means an assumption is wrong, and guessing which one
wastes a render cycle.

**Target once it is wired: `caption_position_y: 0.68`**, not 0.66. Measured
from the reference: line 1 centre 0.574, line 2 centre 0.664, block bottom
0.687, with the content band ending at 0.648. So line 1 sits fully inside the
sharp picture and line 2 straddles the boundary — which is exactly "slightly
in the video frame". 0.66 was my arithmetic error in round 1; 0.68 is what the
reference actually measures.

### 1b. Horizontal: the safe margins are asymmetric

Measured caption centre: **x ≈ 0.465 - 0.472** across all three clips.
Consistently left of centre, which is what the screenshots show.

Cause, and it is arithmetic rather than a guess: `render.py` has
`CAPTION_SAFE_MARGIN_LEFT = 110` and `CAPTION_SAFE_MARGIN_RIGHT = 180`. A
centred caption box between those margins has its centre at
`(110 + (1080 - 180)) / 2 = 505`, i.e. **0.4676** of the canvas. The measured
0.465-0.472 matches that to within a couple of pixels.

Fix: make them symmetric. `CAPTION_SAFE_MARGIN_LEFT = CAPTION_SAFE_MARGIN_RIGHT
= 150` centres the box at exactly 0.5 and keeps roughly the same usable width.

Check whether the 180 was deliberate — a right margin for a platform
like/comment/share rail is a real concern on some layouts. If it was, the fix
is instead to centre the *text* within the full canvas and keep the margins
only as a wrap boundary. Either is fine; silently shipping text 3.3% left of
centre is not.

Add a test asserting the caption centre is 0.5 ± 0.005 so this cannot drift
back.

---

## 2. Titles — drop the examples, then shorten in Python

Observed across the three clips:

- `"A free sample turns into a shocking"` — truncated mid-phrase
- `"A desperate search for a refund turns"` — truncated mid-phrase
- `"Feud for Food"` — correct

The failure is not only length. Two of the three are *hook sentences*, not
titles — "A free sample turns into a shocking…" is the opening of a sentence,
while "Feud for Food" is a title. The model is producing two different kinds
of object from one prompt, and the truncation fallback then cuts the sentences
mid-clause, which reads as a rendering bug to a viewer.

Two changes, in this order:

1. **Remove the example titles from the prompt.** This is rule 1 of the
   scoring-pipeline section: an example in a prompt is a specification, and
   `llama3.1:8b` has copied example phrasing verbatim four separate times in
   this codebase. Before removing them, check whether the two sentence-shaped
   outputs echo the examples' grammatical shape — if they do, that is this
   rule firing again and it should be recorded in CLAUDE.md as a fifth
   instance. State the constraint as a rule instead: *"A title, not a
   sentence. At most 4 words. No leading article."*
2. **Then shorten in Python, not in the prompt.** If the rule alone does not
   get to 3/3 on a re-run of the same three clips, stop tuning the prompt — an
   8B model counting its own words is exactly the kind of mechanical judgment
   that rule 5 says to hand to Python. Take the model's phrase and reduce it:
   drop leading articles, drop trailing function words, keep the first
   content-word run. `"A free sample turns into a shocking"` becomes
   `"Free Sample Shock"` by rule, not by cutting at character 20.

Keep the fallback logged either way, and report the hold rate out of 3 rather
than a pass/fail.

---

## 3. AutoCut to 100

`auto_cut_aggression: 100` in `profiles/signature.json`.

One caution worth a single test render before accepting it: aggression is a
continuous 0-100 slider, and at the top of the range the risk is cutting
inside a word or clipping the breath before a punchline, which is more
noticeable than slack pacing. Render one clip at 100, watch it, and if it
sounds chopped settle at 85-90 rather than assuming the maximum is best.

Note the coupling: every cut shifts the timeline, and the emoji gap rule
measures gaps in post-cut time. Re-check the largest-gap log after this
change — a tighter cut can open or close gaps that were fine before.

---

## 4. Blocked emoji still appearing — establish which build produced these

The blocklist landed, but these renders show retired glyphs. Three
possibilities, cheapest first:

1. **These clips predate the blocklist commit.** Check the render timestamps
   against the commit. If so, nothing is wrong — re-render and re-check.
2. **Stale `editor_asset_plan.json`.** The plan persists between runs and
   `replace_kind_clips(..., preserve_manual=True)` deliberately keeps clips it
   considers manual. A retired emoji already in the plan from an earlier run
   would survive. If this is it, the blocklist needs a second enforcement
   point: strip blocked identities when *loading* a plan, not only when
   building candidates.
3. **A selection path that bypasses the check.** The blocklist went into
   `find_emoji()` / `find_local_reaction_asset()`. Confirm the pass-2 reuse
   path and the filler loop both go through those and do not hold their own
   candidate list from before the filter.

The test from the last brief — grep every clip's plan for the 20 codepoints —
distinguishes 1 from 2 and 3 immediately. Run it against a fresh render.

---

## 5. No sound effects in batch renders

Hypothesis to verify first: **SFX planning never runs in the headless path.**
SFX reach the render as `SFX` clips inside `editor_asset_plan.json`, and in
the GUI they get there because the user runs the SFX planning action.
`batch_shorts.py` writes `EMOJI` clips into the plan (via
`emoji_planner --editor-plan`) and writes the persistent title, but nothing in
the runner invokes `sfx_engine.py`. If that is right, `sfx_mode: "auto"` in
the profile is being read and then having no plan to act on.

Confirm by dumping the clip counts by kind from a batch clip's plan. The recap
path's editor plan holds `7 VOICEOVER, 6 SFX, 4 RECAP_VISUAL_FX…` — a batch
clip's plan showing `0 SFX` confirms it.

Fix, if confirmed: add an SFX planning step to the runner, in the same place
and the same way emoji planning is invoked, before `render.py` is called.
Write it as a headless entry point on `sfx_engine.py` mirroring
`emoji_planner.py --editor-plan`, so the two stay symmetrical — that symmetry
is what will make the next one of these obvious.

This is also where the retired `sfx_intensity` key belongs, if you decide to
implement density later. Not now.

---

## 6. Persistent emoji per clip

All three clips use the same crying cat, because the profile names one glyph.
That was deliberate in round 1 and is now the thing to change.

Design, following the two rules that apply:

- **Python shortlists.** Collect every emoji and local reaction asset matched
  anywhere in the clip's transcript, excluding the blocklist, with its match
  count and the emphasis score of its matched word. This is counting, so
  Python does it.
- **One model call picks.** A single request per clip: here is the clip's
  hook line and a numbered shortlist, return the index that best fits the
  clip's overall tone. One judgment per request, per rule 2 — do not fold this
  into the titling call, and do not ask for a ranking of all of them.
- **No examples in that prompt either.**
- **Degrade, never abort.** If the call fails or returns nonsense, fall back
  to the shortlist's highest-emphasis entry, then to the profile's configured
  default. A missing persistent emoji should cost a nicer choice, not the clip.

Prefer a local reaction asset over a plain Twemoji when both are on the
shortlist — the reference's persistent emoji is a reaction-style image, and
that is the look you are matching.

Keep `persistent_emoji.emoji` in the profile as the fallback and add
`persistent_emoji.mode: "auto" | "fixed"` so a fixed per-show emoji stays
possible.

---

## Order

1 and 3 are small and independent — do them first, they are the most visible.
4 is a diagnosis that may turn out to be nothing. 5 is the largest missing
feature. 2 and 6 both touch the Ollama prompts and should be done one at a
time, with a measured hold rate for each, not batched.

## Test

One live 3-clip batch after each of 1, 3, 5. After 2 and 6, report:

- titles: how many of 3 are <= 4 words and read as titles, fallback fire count
- persistent emoji: the three chosen, and whether each fits its clip
- captions: measured centre x and block bottom y from a rendered frame,
  against 0.500 and 0.680
- plan clip counts by kind, showing non-zero `SFX`
- zero blocked codepoints among non-persistent EMOJI clips
- largest emoji gap, re-checked after the AutoCut change
