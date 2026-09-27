# Brief — Round 4: one hypothesis explains three of the four defects

Three items reported fixed and live-verified in round 3 are still wrong in the
videos Luke watched: titles, the per-clip persistent emoji, and the retired
emoji. Two items from the same batch — captions and SFX — are now correct.

**That split is the clue. Do not start by re-fixing the three features.**

---

## 1. The split, and what it points at

| Correct now | Still wrong |
|---|---|
| Caption position (render-time ASS style) | Persistent title text |
| SFX audible (render-time audio mix) | Persistent emoji choice |
| AutoCut (render-time cut list) | Retired emoji still appearing |

Everything in the left column is computed during `render.py` from
`render_settings.json`. Everything in the right column is **stored in
`output/editor_asset_plan.json`** — `persistent_title`, the persistent EMOJI
clip, and the auto EMOJI clips.

So the single hypothesis worth testing first: **the plan is not being rebuilt
per clip.** Stale plan state from an earlier clip or an earlier run survives,
and the render faithfully draws what the plan says. Three independent feature
bugs would be a coincidence; one stale artifact feeding all three is not.

Two known mechanisms that would produce exactly this:

- `pipeline_paths.py` pins `editor_asset_plan.json` to a fixed global path.
  The batch runner renders strictly sequentially for exactly this reason, but
  sequential is not the same as *clean* — clip N+1 inherits clip N's file
  unless something clears it.
- `replace_kind_clips(..., preserve_manual=True)` deliberately keeps clips it
  judges manual. A clip whose `origin` is missing, unrecognized, or was
  written by an older build can be treated as manual and preserved forever.
  That alone would explain a retired emoji surviving a blocklist that is only
  enforced at candidate-build time — which is where it was put, and the round-3
  brief flagged that a load-time enforcement point would also be needed.

### Test this before writing any fix

Run a 3-clip batch and dump `editor_asset_plan.json` **between** clips, not
just at the end:

1. Before clip 1, after clip 1, after clip 2, after clip 3.
2. For each dump, print: `persistent_title.text`, every EMOJI clip's
   `emoji` / `asset_path` / `origin` / `start` / `end`, and the total clip
   count by kind.
3. The question being answered: does clip 2's plan contain anything from
   clip 1?

If yes, the fix is one place — reset the plan to a clean state at the top of
each clip, keeping only what the profile puts there — and all three defects
close together. If no, the plan is clean and the three are genuinely separate
bugs; only then split them up.

---

## 2. The verification gap — worth fixing as its own thing

Three rounds have now ended with "live-verified" followed by Luke opening the
videos and seeing the opposite. The pattern is consistent: verification checks
the *intermediate artifact* (the plan JSON, the event list, the log line) and
the artifact is right, while the *delivered MP4* is wrong.

CLAUDE.md already names this class — rule 3, "planner says 18 SFX, lane is
empty" — and it keeps recurring because the checks are written against
whichever file is easiest to assert on.

Change what counts as verified for anything in the right-hand column above:

- The evidence is a **frame or an audio window from the finished MP4** that
  the user will actually open, not a JSON field.
- For the persistent title: OCR or eyeball the rendered frame and quote the
  text that appears on screen.
- For the persistent emoji: state which asset file appears in the frame, for
  each of the three clips, and confirm the three differ.
- For the blocklist: sample frames across the clip and confirm no retired
  glyph is drawn — the plan containing zero blocked codepoints is necessary
  but, as this round proves, not sufficient.

Also record which commit produced the MP4 being inspected. Part of the
confusion in round 3 was that nobody established whether the renders Luke
watched predated the commits.

---

## 3. Dead air at the start of a clip

One clip opens with 12 seconds of no dialogue and therefore no emoji, no SFX
and no visual FX — everything resumes when speech starts.

This is two defects, and the first one matters more.

### 3a. Clip discovery should not have chosen that start

Product rule 7: clips start and end on real content boundaries, *clean line
in*. A start 12 seconds before the first spoken word violates that rule
directly. A viewer who gets 12 silent seconds is gone before the clip begins.

Check `snap_window_to_sentence_boundaries()` and the beat-based window
generation: something is allowing a window to open in a gap rather than on a
line. The likely candidate is `CLIP_BOUNDARY_LEEWAY_SECONDS = 4.0` being
applied without a guard that the resulting start is actually near a word. Add
the guard: a window's start must be within ~1s of a transcript word's start,
or it gets snapped forward to the first word.

This one is worth doing even if 3b is also done. Silence at the top of a Short
is a content failure, not a decoration failure.

### 3b. Effects should not be wholly word-dependent

Emoji candidates, SFX beats and visual-FX beats are all built by walking
transcript words. No words means no candidates, so a wordless stretch gets
nothing — including the emoji gap rule, which counts gaps but has no way to
fill one where there is no word to anchor to. That is also why the round-2 gap
warning could not always be closed.

Add a time-anchored fallback: when a stretch longer than
`emoji_max_gap_seconds` contains no word, place an event at the midpoint of
that stretch using the clip's persistent-emoji shortlist, and let the visual-FX
planner place a beat on a scene-change instead of a word. This makes the gap
rule satisfiable everywhere rather than only where people are talking.

Keep it a fallback. Word-anchored placement stays the preference.

---

## 4. Titles — still open regardless of the plan question

If section 1 turns out to explain the title defect, this section is moot.
If the plan is clean and the titles are genuinely being generated badly, then:

Report the three actual title strings and the path each came from (model
output, hook fallback, or Python trim). Round 3 found the mid-sentence titles
came from the hook fallback rather than the length rule — the same confusion
may simply have moved rather than gone. Without the per-title provenance this
is guesswork, and it has been guessed at twice already.

---

## 5. Not in scope: which moments get picked

Luke's note that the selected moments still are not great is a Find Best Clips
ranking issue, not a style issue. It is real and worth its own round, but
mixing ranking changes into a style fix makes both harder to evaluate. Keep it
on the list; do not start it here.

---

## Order

1 first, and it is a diagnosis, not a fix — the dump comparison is maybe
twenty minutes and may close three items at once. Then 3a. Then whatever of
4 and 3b survives.

## Test

One 3-clip batch, and report against the *delivered MP4s*:

- the three on-screen titles, quoted from rendered frames, with provenance
- the three persistent emoji asset filenames, confirmed different
- retired-glyph sample across frames: zero
- first-word timestamp of each clip vs its start: within 1s
- largest effect-free stretch in each clip, including any wordless opening
