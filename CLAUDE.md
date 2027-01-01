# ShortsFactory — Agent Guide

Local Windows desktop app (PySide6/Qt6, Python 3.12) that turns long source video
into 1080x1920 9:16 Shorts. Local-first, single user, no hosted backend.

## Run / test

```powershell
cd C:\Users\lukej\Desktop\ShortsFactory
.\.venv\Scripts\python.exe -m app.gui          # launch the app (Luke uses the desktop icon: tools/open_app.pyw)
.\.venv\Scripts\python.exe -m pytest           # full suite (tests/, pythonpath=app)
.\.venv\Scripts\python.exe -m pytest tests/test_analyze.py -x -q
```

Ollama (llama3.1:8b, clip ranking + analysis) is started by the app when a step
needs it and stopped when the window closes, unless it was already running
(`app/ollama_server.py`). The Recap narrator works the same way
(`app/narrator_server.py`, http://localhost:5005, log in `output/logs/narrator.log`).

Transcripts: `app/fast_listener.py` (faster-whisper, large-v3-turbo, NVIDIA card,
1 to 2 minutes an episode) with openai-whisper on the processor as the fallback (24 min).
Its word times are corrected in `fix_times`; cuts and captions depend on them.
Spots with a voice but no words are heard twice, or a shout gets cut as a pause.

Use the Orpheus venv for Orpheus, the project `.venv` for everything else.

## Branch / commit rules

- Work on `tighten-1.0`.
- `output/`, `input/`, `Orpheus-FastAPI/` and recovery files are gitignored.
- Never `git add .` — generated emoji PNGs under `assets/emoji/` and scratch
  recovery files have repeatedly shown up untracked. Stage explicit paths.
- Never discard uncommitted local work without asking.

## Layout

`docs/MAP.md` is the tour: the render steps in order, "to change X, look in Y" and
a word list. Every main folder has a short `README.md`. When a file is added,
moved or removed, update the map or README that names it.

`app/*.py` steps run as separate programs, started by path from `render.py`, the
mixins and each other. Moving one means changing every path that names it.

## Look of the window

- Luke's general preferences for every project: `lukes-general-preferences.md`.
- One screen: clips (or Recap steps) on the left, tabs beside them, a
  full-height 9:16 preview on the right, the timeline underneath. The one thing
  to press next is the only `action`-coloured button. Technical output lives
  behind Details.
- Dark is the starting look (Luke, Dec 30 2026), lettering is Montserrat
  (`assets/fonts`), and his black and red waves (`panels/waves.py`) mark the
  opening screen, the empty clip list, the timeline clip and progress.
- Square corners, plain sentence-case words, no gradients, cyan or purple.
  Colours come only from `theme.py`; `tests/test_look.py` checks that, plus
  readable contrast and no cut-off buttons from 1180x700 up.
- Every pop-up is built in `panels/ask.py`; never use QMessageBox or
  QInputDialog directly. `app/preview_colors.py` gives the live preview the
  export's exact colors (tested against FFmpeg).
- Panels create controls as attributes of the window (`win.play_button`),
  because the mixins look them up there by name.
- Qt event overrides (`resizeEvent`, `dropEvent`...) go in `main_window.py`.
  QMainWindow comes before the mixins, so one in a mixin is never called.
- The blurred preview background is blurred and graded as a small copy of each
  frame (`widgets.py`). Doing it at full size costs a third more processor.

## Saved work, undo and the live preview

- `app/project_store.py` keeps one project per source video in
  `output/projects/`: every clip's edits, cuts, suggestions and music. The
  `output/*.json` working files are only the clip that is open right now. Save
  edits through `save_editor_asset_plan_state()`, which also feeds undo.
- During a drag, change things in memory and save once on release. Saving on
  every mouse move is slow and turns one drag into many undo steps.
- `SHORTSFACTORY_OUTPUT_DIR` moves the whole output folder. Tests must use it
  (tests/conftest.py does), because the real folder holds Luke's saved work.
- Preview sound effects (`gui_app/sfx_preview.py`) and scrub audio
  (`gui_app/scrub_audio.py`) are decoded by ffmpeg into memory and mixed into
  one output. Do not go back to QMediaPlayer for them: replaying a sound quickly
  locks the window up. Before giving any QMediaPlayer a new file, clear it with
  `setSource(QUrl())`.
- Preview titles and captions are drawn by `gui_app/outlined_text.py` to match
  libass. Caption word grouping lives in `app/caption_groups.py`, shared with
  the renderer.

## Non-negotiable product rules

1. **No AI-generated image inserts.** The feature was removed permanently. Do not
   reintroduce generated cutaways, Stable Diffusion, or AI-visual event lanes.
2. **Manual edits are authoritative.** Moved emoji, resized SFX, caption edits and
   music settings survive regeneration. Regeneration is scoped and explicit; it
   never rebuilds unrelated editor state.
3. **The editor timeline is the source of truth after generation.** Every
   generated decision becomes a visible, editable timeline entity. No hidden
   planner-only state driving the UI. (Recurring bug class: "planner says 18 SFX,
   lane is empty".)
4. **Preview is lightweight, render is high quality — but both read the same
   semantic state** (strength, timing, gain, positions, speed, pitch).
5. **Continuous sliders, not presets.** Visual FX Strength 0–100, AutoCut
   Aggression 0–100, Filter Intensity 0–200%. Do not restore LOW/PUNCHY/MAXIMUM.
6. **Nothing is hard-coded to old experiment values** — recap speed, narrator
   pitch and source pitch stay user-adjustable (no fixed 1.50x / +1.8 semitones).
7. **Find Best Clips returns variable-length clips, 15-90s**, with start and end
   on real content boundaries (clean line in, payoff out — never mid-sentence).
   Spread across the whole source, non-overlapping, no intro/theme bias. Ranking
   quality must be semantic — never content-specific heuristics. The former
   exact-60.0s rule was retired 2026-09-17: it was the main cause of poor clip
   quality, because the good clip was usually not in the candidate set.
8. **TTS expression tags (`<gasp>`, `<chuckle>`…) never appear in captions.**
   Keep `display_text` separate from `tts_text`.
9. **Recap captions live in recap-timeline coordinates**, never raw source
   timestamps: `recap_t = timeline_start + (word.t - source_start) / speed`.
10. **Narration duration comes from the processed WAV**, never a word-count
    estimate. Cache keys include text, tts_text, voice, speed and pitch.
11. Don't claim any editing recipe guarantees fair use, Content ID safety, or
    monetization.

## AI Recap editorial direction

Narrator is the primary storyteller; the recap must hold together with source
dialogue removed. Hook first, then minimal context, then causal escalation
(A causes B forces C) — not scene-by-scene chronology. Compress hard, protect the
payoff, end fast. Rhythm is narration → short source punch (~9–14s) → narration.
No "In this episode…" openers.

## Scoring pipeline — hard-won rules

These cost several iterations each. Do not undo them without reading the
matching brief.

1. **An example in a prompt is a specification.** `llama3.1:8b` copied example
   phrasing verbatim four separate times, and copied an example's *score shape*
   once (a descending pair produced a descending ramp across 26 candidates).
   Never put a descriptive sentence in a JSON example field, and never let two
   example entries imply an ordering.
2. **One judgment per request.** Asking for N scores in one response conditions
   each score on the ones already written, which is positional by construction —
   the same clip scored 7 and 84 depending on prompt order. Per-candidate calls
   are no slower and are exactly reproducible.
3. **`num_ctx` 8192 is a VRAM budget, not a knob.** On the 8GB 2070, 16384 spills
   the KV cache to CPU: generation drops from ~35 tok/s to ~7.
4. **Anchor rating scales inside the candidate distribution.** Extreme anchors
   (a perfect clip vs. a filler greeting) compress every real candidate against
   the top. A mid anchor is what makes the scale work.
5. **Let Python judge what is mechanical.** `hook_strength` returned a constant
   20 across three runs and three wordings; a 15-line rule function gives 5
   distinct values. The model judges meaning; Python counts words and adds up.
6. **Degrade, never abort.** A short, truncated or failed model response costs
   one candidate, not the run.

## AI Recap workflow — the stage chain

The four buttons run in order, and each stage's output feeds the next. Skipping
one silently leaves the next stage working from stale inputs, which has cost
several debugging sessions.

```
Validate Script     binds the script file + artifact context to the episode
Generate Voiceover  synthesizes narration WAVs   (starts Orpheus itself)
Generate Recap      assembles the sequence; timings come from the new WAV durations
Open in Editor      renders the editor base and binds it to the timeline
Render Final Video  consumes the base; does NOT re-run any of the above
```

After editing `recap_script.json` you need **Validate Script -> Generate
Voiceover -> Generate Recap -> Open in Editor**. Voiceover alone is not enough:
changed text changes WAV duration, which moves every later segment, and only
Generate Recap reassembles the sequence. Regenerating a single segment updates
that segment's duration but does not re-cascade later positions — run Generate
Voiceover in full for that.

`Render Final Video` replays the existing base render, so a script change can
never appear from an export alone.

The recap panel says which step is out of date (`recap_media/freshness.py`
compares hashes of the inputs, not file dates). `final_recap.json` records what
the last final video was made from.

## Working style

One small issue at a time: find the failure point, make the smallest change, run
one live test, move on. No broad rewrites, no multi-feature batches. State what
you changed and what the single next manual test is.

Unit tests are necessary but not sufficient — stale audio, timeline refresh,
Qt dialog styling, real TTS behavior, Ollama timeouts and render sync need a real
GUI/media run. Regression sources: `input/s17e9a duct tape dystopia.mp4` (recap),
`input/s17e9b farmers market feud.mp4` (clip discovery).

## Current open work

- Find Best Clips: **done** (tasks 1-10, 2026-09-21). Variable-length candidates
  on content boundaries, region-aware trim, one-model-call-per-candidate rubric
  scoring, titles and hooks, results wired to the cards. Verified: 10 clips,
  8 distinct scores, seed-stable (mean delta 0.5), 9/10 deciles covered, ~2 min
  end to end. The briefs `BRIEF_clip_discovery*.md` record why each choice was
  made; `tools/compare_rank_seeds.py` is the regression check.
- Recap correctness: **the original handoff's stabilization list is cleared.**
  Triaged against the live duct-tape artifacts on 2026-09-22 — re-verify before
  re-opening any of these, and record new evidence if one comes back:
  - stale narration in editor — fixed (tasks 11-13), live test passed.
  - TTS expression tags in captions — fixed (task 16): 0 of 307 cues carry a tag,
    cue count 310 -> 307 (exactly the three tag-only cues), Orpheus did not
    re-synthesize.
  - source-caption remapping — already correct: all 310 cues land inside their
    own segment window. **Caption cues are in *final* (speed-adjusted) time while
    `recap_sequence.json` durations are *pre-speed*** — any check must divide by
    `playback_speed` first, or it reports a false failure.
  - dropped narration words — does not reproduce: all 155 script words across
    N_001..N_007 appear in the aligned audio, including "refuses" (the handoff's
    §23 example).
  - SFX / emoji lane population — does not reproduce: the editor plan holds
    7 VOICEOVER, 6 SFX, 4 RECAP_VISUAL_FX, 4 RECAP_MOTION, 3 EMOJI, all active.

  Still genuinely open: the **narrator voice selector** (§20 — a feature, never
  built).

- **Phase A batch pipeline: done and verified** (2026-09-23). `tools/batch_shorts.py`
  takes one episode + its transcript + `profiles/default.json` and produces N
  finished Shorts with metadata, logs and a `batch.json` summary, no GUI.
  Verified on farmers market feud: 10/10 rendered in 14.5 min, 59-128s per clip
  (~2.9x realtime), 0 of 20 titles/hooks quoting the transcript.
  - `render.py --source --start --end` runs STEPs 1-11 headlessly; the batch
    runner drives it exactly as the GUI does.
  - `output/render_settings.json` is the editing profile. The runner writes it
    from `profiles/*.json` before each render and records a profile hash on every
    clip, so any finished Short traces back to its exact settings.
  - It must also write `source_video` / `selection_start` / `selection_end` into
    `render_settings.json`, or `render.py` STEP 2 silently re-transcribes the
    whole episode per clip instead of slicing the cache. Check a clip log for
    `STEP 2: Preparing selected transcript from imported source cache`.
  - Clips render **strictly sequentially** — `pipeline_paths.py` pins every
    intermediate to a fixed global path, so two at once would destroy each
    other's plans. Do not parallelize without an output-dir override.
  - Episode-level transcription is still GUI-only; the runner requires
    `--transcript`. A `tools/transcribe.py` wrapper is the obvious next gap.

- Automation roadmap (`docs/ROADMAP_automation.md`): Phase B is done (title,
  description and comment to pin, in a `.txt` beside each finished video:
  `app/post_words.py`, `app/post_file.py`). Phase C (uploader) is built but not
  yet tried on the real YouTube. Next: Phase D (watch folder). Never upload or
  publish anything without Luke's go-ahead.
  - Every upload says `privacyStatus: private` out loud: YouTube makes a video
    public when it's missing, and also at once when `publishAt` has passed.
  - What was sent is in `output/youtube/uploads.json`, by the file's contents.
    A video that may have arrived is never sent again without asking.
  - Tests talk to `tests/pretend_youtube.py`; `conftest.py` blocks the real one.
  - A Short's title is a line really said in it. The local AI can't tell who is
    speaking, so its own titles are only offered as alternatives.
    With a pasted transcript (`app/episode_transcript.py`) it does know, so its
    titles go first. Titles use `gemma4:e4b` (`OLLAMA_TITLE_MODEL`), always with
    `think: false`, or thinking uses up the whole answer.
    Lines with a word Whisper wasn't sure of (below 0.6) come last, as it may be
    misheard.
  - Words changed by hand are kept when the same clip is exported again.

- **Editor performance degrades within a long session** — playback gets laggy
  and drops frames after generating several clips or running many previews.
  Unmeasured as of 2026-09-21. Handoff §31 flagged the same class of problem.
  First diagnostics: watch the process's memory and GPU in Task Manager across a
  session (monotonic climb = leak, plateau with dropped frames = compositing
  load), and check for orphaned `ffmpeg.exe` processes. Suspects: per-preview
  `QMediaPlayer`/`QAudioOutput` instances never released, and program-monitor
  overlay layers accumulating as editor entities grow.
- Then: base filter + Visual FX parity for Recap.
