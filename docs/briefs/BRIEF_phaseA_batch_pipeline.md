# Phase A — batch pipeline: one episode in, N finished Shorts out

New `tools/batch_shorts.py`, new `profiles/` directory. No GUI changes, no
uploading. This is the first step of `docs/ROADMAP_automation.md`.

## What already exists (this is mostly orchestration)

Both halves of the pipeline are already headless CLIs that the GUI drives as
subprocesses. Phase A does not need to extract anything from the GUI.

```
app/analyze.py --clip-discovery-only --max-clips N --video V --transcript T
    -> output/analysis.json : N clips, each with start/end/duration/score/title/hook

app/render.py --source V --start S --end E
    -> STEPs 1-11 end to end (crop, autocut, captions, SFX, emoji, motion,
       FX, music, burn-in, organize) -> a finished 1080x1920 MP4
```

`render_pipeline.py` line ~903 shows the GUI invoking exactly this:
`sys.executable app/render.py --source ... --start ... --end ...`. The batch
runner uses the same interface.

`render.py` line ~831 calls `load_render_settings()` — `output/render_settings.json`
is already the de-facto editing profile. Writing it before each render is how the
roadmap's "locked editing profile" gets implemented, with no new plumbing.

## The one real obstacle

`app/pipeline_paths.py` defines every intermediate at a **fixed global path**:
`output/subtitles.json`, `output/sfx_plan.json`, `output/edit_plan.json`, and so
on. Two clips rendered at once would destroy each other's plans.

**Phase A runs clips strictly sequentially.** That is correct, not a compromise —
these renders are ffmpeg-bound and would contend for the GPU anyway. State it in
the runner's docstring so nobody "optimizes" it into parallelism later.

If throughput ever matters, the clean fix is an env-var override in
`pipeline_paths.py` (`SHORTSFACTORY_OUTPUT_DIR`) plus one subprocess per clip
with its own output dir. Do not build that now.

## Prerequisite: an episode transcript

`analyze.py` needs `--video` and `--transcript` together. Episode-level
transcription currently happens in the GUI, not in any CLI.

For Phase A, **require `--transcript` as an argument** and fail with a clear
message if it is missing. Transcribe once in the GUI, then batch. A
`tools/transcribe.py` wrapper is a reasonable Phase A.1; it is not this task.

## The runner

```
python tools/batch_shorts.py
    --source "input/s17e9b farmers market feud.mp4"
    --transcript "output/transcript_cache/6fe326....json"
    --profile profiles/default.json
    --max-clips 10
    --out-dir batches/farmers_market_feud
```

Sequence:

1. Run `analyze.py`, read `output/analysis.json`.
2. For each clip, in score order:
   a. write the profile to `output/render_settings.json`;
   b. run `render.py --source --start --end`, streaming its output to a
      per-clip log;
   c. claim the produced MP4 and move it to `<out-dir>/NN_<slug>.mp4`, where
      `slug` comes from the clip's title;
   d. write `<out-dir>/NN_<slug>.json` — title, hook, score, sub-scores,
      start, end, duration, source filename, profile hash, render duration.
3. Write `<out-dir>/batch.json`: the run's inputs, the profile used, per-clip
   status, totals, wall-clock.

**Claiming the output matters.** `component_target_for()` already de-duplicates
by appending `_2`, `_3`, so consecutive renders will not clobber each other —
but they land in the shared `output/` tree with generic names. Move each final
out to `<out-dir>` immediately after its render returns, before starting the
next clip, and fail loudly if the expected file is not found rather than
silently continuing and mislabelling the next one.

## The editing profile

`profiles/default.json` — every setting that shapes a render, in one file:

```json
{
  "name": "default",
  "created": "2026-09-22",
  "fx_intensity": 100,
  "visual_fx_strength": 50,
  "auto_cut_aggression": 50,
  "sfx_mode": "auto",
  "emoji_enabled": true,
  "min_emoji_events": 3,
  "standard_video_speed": 1.0,
  "standard_audio_pitch_semitones": 0.0,
  "music": null,
  "caption_position_y": null
}
```

Derive the key names from `gui_app/settings_keys.py` and whatever
`load_render_settings()` actually reads — those two are the contract, not this
sketch. Record a short hash of the profile in each clip's metadata so a finished
Short can always be traced back to the exact settings that produced it.

This is the roadmap's "locked editing profile": the same numbers applied to every
clip in every batch, reproducible and recorded.

## Failure policy

Follow the rule that has served the ranker well: **degrade, never abort.** One
clip failing to render logs the error, marks that entry `"status": "failed"` in
`batch.json`, and the batch continues. A 10-clip batch that produces 9 is a good
outcome; one that dies on clip 3 and discards the two finished renders is not.

## Expect this to be slow

Ten clips is ten full render pipelines. Time one render first and multiply — if
it is 3 minutes a clip, a batch is half an hour. That is fine for an unattended
job and it is exactly why this belongs in a CLI rather than blocking the GUI.

Print progress per clip (`[3/10] rendering 00:04:03 -> 00:04:40 "Peanut butter
and jam toast"`) so a long run is legible.

## Tests

- The runner writes the profile to `render_settings.json` before each render.
- A failed render marks that clip failed and the batch continues.
- Each finished MP4 is moved out of `output/` before the next render starts.
- Metadata JSON carries title, hook, score, timings and the profile hash.
- A missing `--transcript` fails with a clear message rather than a traceback.
- Clip slugs are filesystem-safe and unique within a batch.

## Live test

One episode, `--max-clips 3` to keep it short. Pass: three MP4s in `<out-dir>`
with descriptive names, three metadata files, a `batch.json` with three
successes, and nothing left behind in `output/` that belongs to a clip. Watch
one of the three end to end and confirm it is a Short you would actually post.

## After this

Phase B is description and pinned comment (one more model call per clip, reusing
the titling guards). Phase C is the uploader — and the API compliance audit
should be applied for **before** C starts, since unaudited projects can only
upload private videos. See `docs/ROADMAP_automation.md`.
