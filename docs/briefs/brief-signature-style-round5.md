# Brief — Round 5: emoji enforcement, effects in silence, caption safety

Evidence that settles the emoji question, three rounds late: a frame from
`batches/signature_round4_verify3/01_bbq-donut-scandal-uncovered.mp4` at
~0:03 shows two retired emoji on screen. That file is the round-4
verification render, so "the renders predated the fix" is ruled out. The
blocklist has never been checked against a rendered frame, only against plan
JSON — which is exactly the failure class CLAUDE.md rule 3 names.

The two emoji in that frame are two different bugs. Do not fix them as one.

---

## 1. `1f62e` is blocklisted and rendering — find the path that skips the check

The open-mouth face at frame-centre-right is `1f62e`, on the retired list, in
a current-build render.

The blocklist currently has exactly one enforcement point: candidate build
(`find_emoji()` / `find_local_reaction_asset()`). Something reaches the
overlay without passing through it. Candidate paths, in the order worth
checking:

1. **Plan load.** `load_editor_asset_plan()` returns EMOJI clips written by an
   earlier build. `replace_kind_clips(..., preserve_manual=True)` keeps any
   clip it judges manual — a clip whose `origin` is absent or unrecognized
   qualifies. Nothing filters on the way in.
2. **The pass-2 reuse loop and the filler loop.** Confirm both draw from the
   already-filtered candidate list rather than holding their own list built
   before the filter.
3. **The fallback rotation.** Round 2 found four blocklisted glyphs in the old
   rotation and replaced them. Confirm the replacements are not themselves
   blocked, and that the rotation reads the live blocklist rather than a
   snapshot taken at import time.

Start by printing, for this exact clip, every EMOJI clip in its plan with
`emoji`, `asset_path`, `origin`, and where it was created. The event at ~0:03
is the one to trace.

### Then add the two missing enforcement points

- **Plan load:** strip blocked identities when a plan is read, before
  `preserve_manual` gets a say. A retired emoji must not survive in an old
  plan.
- **Download:** `download_emoji()` refuses to fetch a blocked codepoint and
  returns `None`, and `resolve_event_asset()` treats that as no-asset.

The download point is what Luke actually asked for: with it in place, deleting
the PNG from `assets/emoji/` is permanent, because nothing can re-fetch it.
Without it, deletion is cosmetic. Say so in the code comment — this has been
explained twice and will be forgotten again otherwise.

After this lands, delete the 20 retired codepoint PNGs from `assets/emoji/`
and confirm a fresh render does not recreate them.

---

## 2. The crying cat is the persistent default, not a blocklist failure

`1f63f` at top-right is the profile's `persistent_emoji.emoji` default, which
round 1 deliberately exempted from the blocklist. It renders whenever the
per-clip picker finds no transcript match — which is exactly what happened on
clip 1.

The exemption was right when the persistent emoji was one fixed per-show
choice. It is wrong now that the picker chooses per clip: it turns a
"no match" into a guaranteed appearance of a glyph the user may have retired.

Change:

- Remove the blanket exemption. A blocked glyph is blocked, including as the
  persistent emoji. Keep one narrow exception: a glyph named explicitly in
  the profile's `persistent_emoji.emoji` with `mode: "fixed"` is honoured,
  because that is a deliberate per-run instruction, and log when it overrides
  the list.
- Change the no-match fallback. Instead of a fixed glyph, fall back to the
  clip's own shortlist top entry; if the shortlist is empty, fall back to a
  small neutral set defined in the profile — not one hard-coded face.
- Pick a different profile default than `1f63f`, since Luke wants it gone.

---

## 3. Effects during silence — §3a is cancelled

Luke's call: a clip starting on silence is fine; it must still carry emoji,
SFX and visual FX. So **do not** snap clip starts to the first spoken word.
Round 4's plan to do that is withdrawn.

The real fix is what was §3b, now the whole item. Emoji candidates, SFX beats
and visual-FX beats are all built by walking transcript words, so a wordless
stretch produces nothing.

- Detect any stretch longer than `emoji_max_gap_seconds` containing no word,
  including a wordless opening before the first word.
- Place a time-anchored event at the midpoint of each such stretch, using the
  clip's persistent-emoji shortlist (blocklist applied) for the glyph.
- Give the visual-FX and SFX planners the same treatment: anchor a beat on a
  scene change, or failing that on a fixed interval, when no word is
  available.

Keep word-anchored placement the preference; this is a fallback for stretches
that have no words at all. This also makes the coverage-gap rule satisfiable
everywhere, which is why round 2's filler loop sometimes could not close a
gap.

Test on the clip that currently has 12 effect-free seconds: after the change
its largest effect-free stretch should be under 6s, opening included.

---

## 4. Caption term guard — do this before any uploader exists

A cached transcript for `s17e9b farmers market feud.mp4` contains a Whisper
mistranscription producing a racial slur where the dialogue is almost
certainly "neighbor". In a pipeline that burns text onto video and is headed
toward automated publishing, this is the one defect class that cannot be
corrected after the fact.

Two parts:

- **Fix that transcript now**, via the corrections mechanism in section 5,
  not by hand-editing the cache.
- **Add a guard.** A term list checked against caption `display_text` before
  burn-in. On a hit, the render **stops** and names the clip, the cue and the
  timestamp. Not a log warning — logs do not get read in a batch of ten.
  Keep the list in its own file, out of the profile, and out of anything that
  gets printed to a shared terminal.

This is not a style item and should not wait behind one.

---

## 5. Transcript corrections — verify the two gaps

`transcript_corrections.json` already exists as an overlay applied on top of
the cached transcript, edited from the GUI's transcript panel. That is the
right mechanism: editing the cached transcript directly is what causes the
cache miss, and it gets overwritten anyway.

Two things to confirm, both the same failure class as the persistent-title and
SFX gaps from earlier rounds:

1. **Does the headless path apply corrections?** `transcript_corrections`
   appears only in `gui_app/` code. If `render.py` and `make_captions.py` do
   not read it, a correction fixes the GUI preview and the batch still burns
   the original text — which for section 4 is the whole point.
2. **Are corrections bound to the episode?** The file sits at a fixed global
   `output/` path and is cleared on source load, which suggests per-session
   rather than per-episode. A correction to an episode's transcript should
   survive loading a different source and coming back.

Fix whichever of the two is broken. If both are, 2 first — a correction that
does not persist cannot be relied on by 1.

---

## 6. Noted, not in scope: "Make 10 Clips" button in the GUI

Luke wants a button on the loaded source that produces up to 10 finished
Shorts into their own folder containing only the final MP4s. Recording the
constraints now so they are not rediscovered:

- The work already exists — `tools/batch_shorts.py`. The button is a wrapper
  around it, not a reimplementation. Anything the GUI path does differently
  will drift, as the persistent-title and SFX gaps already showed.
- **`pipeline_paths.py` pins every intermediate to a fixed global path.**
  Clips must render strictly sequentially, and the GUI must not start a batch
  while any other render or preview is using those paths.
- It must run off the Qt main thread with progress and a cancel, or the app
  freezes for 15 minutes.
- Output: one folder per batch, final MP4s only. Logs, plans and
  `batch.json` go in a subfolder or elsewhere — Luke asked for a clean folder
  and that is the point of the feature.
- Watch the editor-performance degradation already on the open list: ten
  renders in one session is exactly the workload that surfaces it.

Do not start this until sections 1-5 are done. A one-click path that produces
ten clips with retired emoji is worse than no button.

---

## Test

One 3-clip batch. Evidence from the **delivered MP4s**, not plan JSON:

- Sampled frames across each clip: zero retired glyphs, persistent emoji
  included. Name the frames checked.
- The 20 retired PNGs deleted from `assets/emoji/` and still absent after the
  render.
- Largest effect-free stretch per clip, including any wordless opening: < 6s.
- The corrected transcript term appears corrected in the burned captions of a
  batch render, not just in the GUI.
- Caption guard: temporarily add a harmless word to the term list, confirm the
  render stops and names the cue, then remove it.
