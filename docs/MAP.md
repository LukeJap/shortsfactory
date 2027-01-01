# Map of ShortsFactory

A one-page tour. ShortsFactory turns a long video into finished vertical Shorts,
or into a narrated Recap. Almost all of the code was written by AI (ChatGPT,
Codex, then Claude), directed by Luke.

## How a Short gets made

1. **You open an episode.** The app listens to it once and keeps the words (`subtitles.py`). `fast_listener.py` does it on the graphics card, in a minute or two.
2. **It finds clips.** Ollama scores moments all through the episode (`analyze.py`).
3. **You pick one and edit it.** Everything you change is saved per episode (`project_store.py`).
4. **You export.** `render.py` runs these steps in order, each one its own file:

| Step | What happens | File in `app/` |
|---|---|---|
| 1 | Cuts the clip out, makes it vertical, adds the blurred background and color | `render.py`, `base_video_polish.py` |
| 2 | Gets the words for that clip | `subtitles.py` |
| 3 | Finds silence to cut | `auto_cut.py` |
| 4 | Finds phrases said twice in a row and fillers like "um". Ollama says yes or no to each | `semantic_edit.py` |
| 5 | Makes all the cuts at once, yours included | `apply_smart_edit.py` |
| 6 | Lines the words up again after the cuts, adds camera movement, effects and freezes | `subtitles.py`, `motion_and_fx.py`, `temporal_edit.py` |
| 7 | Builds the captions and chooses emoji | `make_captions.py` |
| 8, 9 | Draws the title, captions and emoji on the video, and speeds the picture up | `emoji_overlay.py` |
| 10 | Adds sound effects, then speeds the sound up to match | `sfx_engine.py`, `render.py` |
| 11 | Puts the finished file in `output/rendered/` | `render.py`, `render_archive.py` |

Music goes on last (`music_overlay.py`).

## To change this, look there

| To change | Look in |
|---|---|
| Any color in the app | The Colors window in the app (no code). The starting colors are in `app/gui_app/theme.py` |
| The waves | `app/gui_app/panels/waves.py` |
| Words, buttons or sliders in the window | `app/gui_app/panels/`, one file per area |
| What a button does | `app/gui_app/mixins/`, one file per feature |
| The timeline | `app/gui_app/timeline_widget.py` |
| How clips are found and scored | `app/analyze.py`, and its instructions in `prompts/analyzer.md` |
| How the Recap script is written | The `prompts/recap_*.md` files. They are plain English |
| Caption size, color and grouping | `app/make_captions.py`, `app/caption_groups.py` |
| Which emoji go with which words | `app/make_captions.py`. The pictures are in `assets/emoji/` |
| Which sound goes with which moment | `app/sfx_engine.py`. The sounds are in `assets/sfx/` |
| Camera movement | `app/smart_motion.py` |
| Flashes, shakes and zooms | `app/visual_fx.py` |
| The color look on the video | `app/base_video_polish.py`, and `app/preview_colors.py` for the preview |
| The settings the "Make 10 finished Shorts" button uses | `profiles/signature.json`. It uses these, not the sliders in the window |
| The narrator | `app/recap_media/orpheus_provider.py`. Starting it is `app/narrator_server.py` |
| What the app says when a step is left out of a video | `app/render_problems.py` |
| How the title is placed and kept to one line | `app/persistent_title.py` |
| How titles, descriptions and pinned comments are written | `app/post_words.py`. The text file beside each video is `app/post_file.py` |
| The desktop icon and what it runs | `tools/open_app.pyw`. The picture is drawn by `tools/make_icon.py` |
| The "Ready to post" window | `app/gui_app/panels/ready_to_post.py` |
| Pasting in an episode's transcript | The window is `app/gui_app/panels/transcript.py`. Finding a clip in it is `app/episode_transcript.py` |
| The "Upload to YouTube" window | `app/gui_app/panels/upload.py` |
| How videos are sent and scheduled | `app/youtube_upload.py`. Signing in is `app/youtube_account.py` |
| The steps for connecting YouTube | `docs/youtube_setup.md` (the app shows this same file) |
| Video quality against speed | `app/encode_settings.py` |
| What the batch window says while it works | `STEP_WORDS` in `tools/batch_shorts.py` |
| Which AI model is used | `app/ollama_config.py` |

## The folders

| Folder | What's in it |
|---|---|
| `app/` | The program. Its README says where to start |
| `assets/` | Emoji pictures, sound effects, music and the font |
| `prompts/` | The plain-English instructions given to the AI |
| `profiles/` | Saved looks for making many Shorts at once |
| `tools/` | Things run by hand or by a button, such as the batch maker |
| `tests/` | Checks that the code still works |
| `docs/` | This map, the plans, and old notes |
| `input/` | Your episodes. Not backed up to GitHub |
| `output/` | Your saved edits and single exports. Not backed up to GitHub |
| `batches/` | Finished batches, one folder each. Not backed up to GitHub |

## Words used here

- **Clip:** the part of the episode that becomes one Short.
- **Batch:** many Shorts made in one go.
- **Base:** a clip that is cut out and vertical, with nothing added yet.
- **Cue:** one caption, on screen for a moment.
- **FFmpeg:** the free program that does the actual video work.
- **Ollama:** the free program that runs the AI on this computer. The app starts it when it needs it.
- **Orpheus:** the program that makes the narrator's voice. The app starts it when it needs it.
- **Mixin:** a file that holds one feature of the window, such as music. Together they make the window.
- **Panel:** one area of the window.
- **Plan:** a small file saying what will be done (cuts, sounds, emoji) before it's done.
- **Profile:** a saved set of settings.
- **Render:** making the finished video file.
- **Track A and Track B:** older names for writing the Recap (`recap_intelligence/`) and producing it (`recap_media/`).
- **Transcript:** the words said in the episode, with the time of each one.
