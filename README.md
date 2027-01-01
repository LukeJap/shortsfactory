# ShortsFactory

A local Windows desktop app (PySide6/Qt6, Python 3.12) that turns a long
source video — a full TV episode, podcast, movie, whatever — into an
edited, vertical 9:16 "Short" in the style of YouTube Shorts, TikTok, or
Instagram Reels.

## What it does

ShortsFactory automates the parts of Shorts-editing a human would
otherwise do by hand: finding a strong clip in a long source ("Find Best
Clips"), tightening it, captioning it karaoke-style, adding punch-in
camera motion and color grading, emoji reactions, sound effects, and
background music. A separate AI Recap pipeline turns a full episode into
a narrated recap short, with the narrator as the primary storyteller.

It runs entirely on your own machine against your own footage — one
user, one video at a time, local-first, no hosted backend. Every
automated/AI decision becomes a visible, editable entity on the editor
timeline — manual edits (moved emoji, resized SFX, caption edits, music
settings) are authoritative and survive regeneration.

## Requirements

- **Python 3.12**
- **[FFmpeg](https://ffmpeg.org/)**, built with `libass` — required for
  captions and effectively all video/audio processing.
- **[Ollama](https://ollama.com)**, with the `llama3.1:8b` model pulled — used
  for clip ranking and recap analysis. The app starts it when it's needed. No
  cloud AI calls are made.
- **[Orpheus-FastAPI](Orpheus-FastAPI/)** running locally on
  `http://localhost:5005` — used for recap narration TTS. The app starts it when
  a Recap needs it. Uses its own virtualenv, separate from the project's.

## Install

```powershell
python -m venv .venv
.\.venv\Scripts\pip install -r requirements.txt
.\.venv\Scripts\pip install -r requirements-dev.txt   # for running tests
.\.venv\Scripts\pip install -r requirements-graphics-card.txt   # NVIDIA card only: much faster transcripts
.\.venv\Scripts\hf download dropbox-dash/faster-whisper-large-v3-turbo   # the speech model for it

ollama pull llama3.1:8b
ollama pull gemma4:e4b      # titles and descriptions; without it llama3.1 writes them
```

Set up `Orpheus-FastAPI/` separately, in its own venv, per its own
instructions.

## Running

Double-click **ShortsFactory** on the desktop. If the icon is gone or the folder
moved, `powershell -ExecutionPolicy Bypass -File tools\make_shortcut.ps1` puts
it back. The long way, which also shows what the app prints:

```powershell
cd C:\Users\lukej\Desktop\ShortsFactory
.\.venv\Scripts\python.exe -m app.gui
```

This launches the desktop editor. From there: import a source video,
click **Find Best Clips** to get AI-suggested moments, select/trim a clip
on the timeline, adjust captions/emoji/effects, then
**Generate Final Video** — or use the AI Recap tab for a narrated recap.

## Running tests

```powershell
.\.venv\Scripts\python.exe -m pytest
```

The suite (~60 modules under `tests/`) is pure-Python/headless. It
verifies correctness, not the real GUI/media/Ollama/Orpheus behavior —
see `CLAUDE.md` for what still needs a live run.

## Configuration

A few optional environment variables, all with sensible defaults if unset:

| Variable | Purpose |
|---|---|
| `OLLAMA_HOST` | Ollama server address (default `http://127.0.0.1:11434`) |
| `OLLAMA_MODEL` | Ollama model name (default `llama3.1:8b`) |
| `OLLAMA_TITLE_MODEL` | The model that writes titles and descriptions (default `gemma4:e4b`) |
| `SHORTSFACTORY_WHISPER_MODEL` | Override the local Whisper transcription model |
| `SHORTSFACTORY_TRANSCRIPTION_QUALITY` | Default transcription quality preset |

## Project layout

[docs/MAP.md](docs/MAP.md) is a one-page tour: how a Short gets made, where to look
to change something, and what the words mean. Each main folder has its own short
README. `CLAUDE.md` holds the product rules.

## Non-negotiable product rules

The full list lives in `CLAUDE.md`. The two most load-bearing:

1. No AI-generated image inserts — removed permanently, do not reintroduce.
2. Manual edits are authoritative and survive regeneration.
