# Brief — Round 8: editor playback audio, and the batch panel styling

Five reports. Items 2-4 are very likely one root cause and must be
investigated together before any of them is fixed separately. Item 1 is
cosmetic and independent. Item 5 is the expensive one and comes last.

**Instrument before fixing.** Rounds 3-6 were mostly wrong hypotheses
corrected by tracing; the two fixes that landed cleanly (the per-event
MarginV, the grounding matcher) both came from logging actual state rather
than reasoning about it. Same approach here.

---

## 0. First, count the players  *(do this before items 2-4)*

Print, at app start and after each of the actions below, every
`QMediaPlayer` and `QAudioOutput` instance the app holds: its `id()`, its
`source()`, its `audioOutput()`, its `playbackState()` and whether its
`audioOutput()` is still a live Python object.

Actions to instrument:

1. Load a source.
2. Press Play.
3. Click a transcript line.
4. Click Standard.
5. Click AI Recap.
6. Press Pause then Play.

Three specific things to look for, each of which would explain a different
part of the report:

- **More than one player.** If the program monitor and something else are
  separate `QMediaPlayer` instances, a control that seeks one and not the
  other produces exactly the persistent desync in item 2 — and pause/play
  "fixing" it is the second player being re-synced by chance.
- **A dropped `QAudioOutput` reference.** In PySide6 `QMediaPlayer` holds a
  *non-owning* pointer to its `QAudioOutput`. If the Python object is only a
  local, it is garbage-collected and audio goes silent with no error. This is
  the single most common cause of "audio stops after switching modes" in Qt6
  and matches item 3 precisely.
- **`setAudioOutput` not re-applied after `setSource`.**
  `playback.py`'s `load_video()` does `stop()` → `setSource(QUrl())` →
  `setVideoOutput(...)` → `setSource(file)`. If the audio output is bound
  once at construction but the *player* is recreated on a mode switch, video
  rebinds and audio does not.

Report the instrumentation output before changing code. The fix for 2, 3 and
4 may be one line or three; guessing which has cost this project several
rounds.

---

## 1. Batch panel styling

The "Make N Clips" button, its spinner and the "Analyzing…" label render in
default Qt light colours against the dark theme — white block, unreadable
text (see screenshot).

`gui_app/style.py` holds the dark theme. The new widgets were added without
object names or without matching selectors. Give them object names and style
them to match the existing controls: the button should read like
`Find Best Clips` above it, the spinner like the other numeric inputs.

Check the progress dialog from item 5 of round 7 too — it was only ever
rendered offscreen on a platform with no fonts, so nobody has seen it
styled.

---

## 2. Transcript click desyncs audio from video

Clicking a transcript line seeks the picture; the audio continues from where
it was, and stays offset until a manual pause/play.

If section 0 shows one player, this is a seek that updates the video sink
without going through `setPosition()` on the player. If it shows two, it is
the second player never being seeked.

Whichever it is, the fix is that **one seek path drives everything**: a
single `seek(position)` that every caller uses — transcript click, timeline
click, playhead drag, Set Start / Set End. Do not add a second seek call
alongside the existing one.

---

## 3. Mode switch kills audio; Recap mode has none at all

Standard/AI Recap switching stops audio. In Recap it never plays. Returning
to Standard plus a pause/play restores it.

"Pause/play restores it" is the signature of a player whose audio output is
detached but whose state machine is otherwise fine — restarting playback
re-attaches or re-creates it. Combined with Recap having no audio *ever*,
the likeliest shape is that the Recap path constructs its own player or its
own audio output and drops the reference.

Fix: one player, one `QAudioOutput`, both owned by the window (`self.`), both
outliving any mode switch. A mode switch changes the source and the overlay
state, never the player.

This also bears on the open editor-performance item, which already suspects
"per-preview `QMediaPlayer`/`QAudioOutput` instances never released". If
section 0 shows instances accumulating, record the count — that is evidence
for that investigation, and it may be the same bug seen from the other end.

---

## 4. No SFX audible in the editor

Expected, and a product-rule violation rather than a regression. Rule 4:
*preview is lightweight, render is high quality — but both read the same
semantic state.* Today SFX exist as `SFX` clips in the editor plan and are
mixed only at render, so the editor plays the bare source.

Preferred approach, lightest first:

- Load each active `SFX` clip's asset into a `QSoundEffect` once when the
  plan loads, and trigger it from the playhead timer when playback crosses
  its start. `QSoundEffect` is designed for exactly this and is far cheaper
  than remixing.
- Apply the clip's `gain_db` to the effect's volume so preview and render
  agree on level, not just on timing.
- Mute them while scrubbing, or item 5 turns into a machine-gun.

Do **not** pre-mix a preview audio track: it would need regenerating on every
plan edit, and manual edits being cheap to make is the point of the editor.

While here, confirm the preview applies `playbackRate` for the speed setting.
The screenshot shows Video Speed 1.70x; if the preview plays at 1.0x, then
preview and render disagree on timing and every SFX placement judged by ear
in the editor is being judged against the wrong tempo.

---

## 5. Scrub audio

Wanted: dragging the playhead plays the audio under it, at the edit's speed,
so fast scrubbing sounds like fast playback.

This is the most expensive item here and the least served by Qt's API —
`QMediaPlayer` has no scrub/jog audio mode. Two options:

- **Cheap approximation.** On each scrub step, `setPosition()` and play a
  short burst (60-120ms) with the rest muted. Coalesce steps so a fast drag
  produces a few bursts per second, not one per mouse event. This sounds like
  classic jog audio and is maybe a day's work.
- **Proper scrub.** Decode the audio track once into a buffer at load and
  feed a `QAudioSink` directly from the playhead position, with rate
  following drag velocity. Much better result, much more code, and it adds an
  audio decode step to source loading.

Start with the cheap version and see whether it is enough. Judge it by ear
before building the expensive one.

Two constraints: mute the SFX layer from item 4 during scrub, and make sure
this path cannot leave an audio device open when the drag ends — a leaked
sink is the same class of bug as the leaked players in item 3.

---

## Also worth deciding: GUI defaults vs the signature profile

The screenshot shows AutoCut 0, Filter Intensity 0%, Speed 1.70x, Pitch
+0.5st, Visual FX 100. `profiles/signature.json` has AutoCut 100, Filter 200,
Speed 1.65x, Pitch +0.3st, Visual FX 75.

So a manual render from the GUI produces a visibly different edit from what
the batch button produces on the same source. That may be intentional — the
GUI is for one-offs and experiments — but it is worth deciding rather than
drifting into it.

Options: load the signature profile as the GUI's defaults on startup; or add
a "Load signature profile" action; or leave them independent and document it
in CLAUDE.md. No code this round, just a decision.

---

## Order

0 first, always. Then 1 (small, independent, and makes the app usable while
the rest is in progress). Then 3, then 2 — both likely fall out of 0. Then 4.
Then 5.

## Test

All manual, in the real app, since every item is playback:

- Play, click three transcript lines in a row: picture and sound stay
  together, no pause/play needed.
- Play, switch Standard → Recap → Standard: audio continues throughout;
  Recap has audio.
- Player/audio-output instance count is stable after ten mode switches.
- An SFX is audible in the editor at the same timeline position it lands in
  the render, at a comparable level.
- Preview playback speed matches the Video Speed slider.
- Scrub fast and slow: audio follows the playhead and stops cleanly on
  release.
