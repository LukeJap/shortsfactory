# Brief — Round 7: titles, fallback emoji, silence, and the batch button

Five items. 1 and 2 are the two that visibly degrade every clip today. 5 is
the feature Luke asked for and is last on purpose.

---

## 1. Title grounding rejects good titles  *(highest value)*

Round 6's live batch produced "Clever solution brings peace" while
`"Krusty Krab Ripoff"` and `"Plankton's Peace Plan"` were rejected by
`_shares_content_word` and replaced by hook-derived fragments.

**The guard's failure mode costs more than the risk it mitigates.** A
model title that is merely ungrounded is better output than a truncated
hook. Today a rejection silently downgrades the clip.

Worth re-examining what the check is for. Task 17's goal was stopping titles
that *quote* the transcript. `_shares_content_word` does close to the
opposite — it requires a shared word and so rejects the most original titles.
Two separate concerns got fused into one test.

Three changes, in this order, each measured on the same 3 clips:

1. **Rejection becomes non-fatal.** On a grounding failure, keep the model
   title and log the decision. Fall back to the hook only when there is no
   model title at all. Measure the hold rate before and after; this alone may
   settle it.
2. **Stopword list instead of the 3-character floor.** "sea" and "Krab" are
   content words; "the", "and", "you" are not. Length was always a proxy for
   the wrong thing.
3. **Stem matching** rather than the round-4 trailing-`s` strip, so
   "Donut"/"donuts" was the last of that family rather than the first.

Keep the anti-quoting check as its own separate test — reject a title that
reproduces a long verbatim span. That is the thing task 17 actually wanted.

Report the three titles, each with its provenance (model / hook / trim) and
the rejection reason where one fired.

---

## 2. The fallback emoji rotation is the wrong shape

Round 6 found `1f632` is the single most-used glyph — 3 uses across 3 clips —
because it sits in the hard-coded four-glyph rotation, and `retire` refuses
to remove a rotation member to avoid a `% len` divide-by-zero.

Two things are wrong with that:

- An implementation detail is vetoing an editorial decision. Nothing should
  be unretirable.
- 3 uses across 3 clips means **every clip hit no-match**. The fallback is
  not an edge case, it is the common path, so it has to look good.

Change:

- **Draw the fallback from local reaction assets**, not Twemoji faces. Those
  are the meme-style images the reference video uses, and Luke curates them by
  deleting files — which, since round 6's download refusal, is now permanent
  and reliable. This aligns the fallback with the control surface that already
  works.
- Build the pool at runtime as *available reaction assets minus blocklist*,
  keyed by clip position for variety. No hard-coded list.
- If the pool is empty, **disable the persistent emoji for that clip** and log
  it. Never divide by zero, never fall back to a fixed glyph.
- Remove `retire`'s rotation-member refusal once the pool is dynamic.

Then retire `1f632` and whatever else the contact sheet turns up.

Separately, note as a finding rather than fixing here: a shortlist that is
empty on 3 of 3 clips suggests keyword matching is weak. Worth its own look
once titles settle.

---

## 3. Effects during silence

Deferred twice for lack of evidence. Get the evidence first: from the clip
with the 12-second opening, extract frames at 2s, 6s and 10s and confirm no
emoji, SFX or visual-FX beat is present. Then fix.

Luke's ruling stands: a clip may start on silence; it must still carry
effects. Do **not** snap clip starts to the first spoken word.

- Detect any stretch longer than `emoji_max_gap_seconds` with no transcript
  word, including a wordless opening before the first word.
- Place a time-anchored emoji at the midpoint, drawn from the section-2 pool.
- Give the SFX and visual-FX planners the same fallback: anchor on a scene
  change, or a fixed interval if no scene change is detectable.

Word-anchored placement stays the preference. This is what makes the coverage
rule satisfiable everywhere, which is why round 2's filler loop sometimes
could not close a gap.

Verify with frames, not plan counts: largest effect-free stretch per clip
under 6s, opening included.

---

## 4. Transcript corrections — the two real gaps

Round 5 confirmed the headless path already applies corrections, so §5.1 was
never broken. Two things are:

- **Corrections are not bound to an episode.** The file sits at a fixed global
  `output/` path and is cleared on source load. A correction to one episode
  should survive loading another and coming back. Key it by episode.
- **`apply_transcript_corrections.py` never validates its own
  `source_video`/`selection` against the current render** before applying —
  the staleness class `editor_plan_context_matches()` guards elsewhere. Add
  the same check.

Do the binding first; a correction that does not persist cannot be validated
against anything.

Note for scope: corrections patch `output/subtitles.json` only, never the
transcript cache `analyze.py` reads. Closing that is a separate round. The
round-6 term guard now covers the title path, so the exposure is contained
meanwhile.

---

## 5. "Make 10 Clips" button

One button on the loaded source that produces up to 10 finished Shorts into
their own folder containing only the final MP4s.

**Wrap `tools/batch_shorts.py`. Do not reimplement it.** Every time the GUI
and batch paths have diverged in this project — the persistent title, SFX
planning, emoji parity — something silently stopped working on one side. The
button collects arguments, launches the existing runner as a subprocess, and
streams its output. That is the whole feature.

Constraints, each of which has a matching scar in this repo:

- **`pipeline_paths.py` pins every intermediate to a fixed global path.**
  Clips render strictly sequentially. The button must be disabled while any
  other render, preview or emoji-planning action is running, and must refuse
  to start rather than queue.
- **Off the Qt main thread.** Ten clips is roughly 15 minutes; on the main
  thread the app is frozen for all of it. `QProcess` with output piped to a
  progress panel is the least surprising shape, and it also gives cancel for
  free.
- **Cancel must leave the repo clean** — no half-written plan, no orphaned
  `ffmpeg.exe`. Check for orphans on cancel; that is already a suspect in the
  editor-performance issue.
- **Output layout:** `<batch folder>/` holds only the final MP4s. Logs,
  plans, `batch.json` and the contact sheet go in `<batch folder>/_run/`.
  Luke asked for a clean folder and that is the point of the feature.
- **Clip count:** a spinner, 1-10, defaulting to 10.
- **Profile:** use `profiles/signature.json`. Do not add a profile picker in
  this round.
- The batch requires a transcript. If the loaded source has no cached
  transcript, the button explains that and points at Find Best Clips rather
  than failing mid-run.

Watch for the editor-performance degradation already on the open list — ten
renders in one session is exactly the workload that surfaces it. If the app
is visibly worse afterwards, that is a finding worth recording, not a
blocker for this item.

---

## Order

1, then 2. Both are per-clip quality and both are measurable on the same
3-clip run. Then 3 (with frames first), then 4, then 5.

Do not start 5 until 1 and 2 are verified on delivered MP4s. A one-click path
that reliably produces ten clips with bad titles is worse than no button.

## Test

One 3-clip batch for items 1-3, reporting from the delivered MP4s:

- three titles with provenance and any rejection reason
- persistent emoji per clip, all from reaction assets, none blocked, not all
  identical
- largest effect-free stretch per clip, opening included, under 6s
- retired glyphs absent from sampled frames

Then, for item 5, one 10-clip run from the button:

- 10 MP4s and nothing else in the batch folder
- app responsive throughout; cancel at clip 3 leaves no orphaned ffmpeg and no
  partial plan
- a second batch started immediately afterwards behaves identically
