# gui_app

The window. Start with `main_window.py`, which puts everything together.

- `panels/` is what you see, one file per area. `panels/layout.py` places them.
- `mixins/` is what happens when you click, one file per feature.
- `timeline_widget.py` is the timeline. `widgets.py` has the video picture and other custom controls.
- `theme.py` has every color and the font. `style.py` turns them into the look of the buttons.
- `settings_keys.py` lists every setting the app remembers.

A panel puts its controls on the window by name (`win.play_button`), and the
mixins find them by that name. If you rename one, rename it in both.
