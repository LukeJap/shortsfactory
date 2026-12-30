# app

The whole program. Start with `gui.py`, which opens the window, or `render.py`,
which makes a finished Short.

- `gui_app/` is the window: everything you see and click.
- `recap_intelligence/` writes the Recap's script. `recap_media/` records and builds it.
- The files right here are the steps that make a Short. `docs/MAP.md` lists them in order.

The window never makes video itself. It writes your settings and edits into
`output/`, then starts `render.py` or `analyze.py` as a separate program and
watches it. That is why the window doesn't freeze during an export.

Files shared by many steps:

- `pipeline_paths.py` says where every working file is kept.
- `safe_io.py` saves and loads files so that a crash can't ruin your work.
- `project_store.py` keeps each episode's edits.
- `editor_asset_plan.py` is what's on the timeline.
- `ollama_server.py` starts Ollama when it's needed.
