"""
WorkspaceMixin: moving around the window itself. The opening screen and its
list of recent episodes, Short or Recap tabs, light or dark, the settings and
details windows, and the strip along the bottom.
"""

from __future__ import annotations

import json

from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QWidget

import project_store

from .. import theme
from ..panels import clips, colors, opening, recap_steps
from ..settings_keys import COLORS, LOOK
from ..style import stylesheet


class WorkspaceMixin:

    # ------------------------------------------------- opening screen

    def show_opening_screen(self):
        self.recent_entries = project_store.recent_projects()[: opening.ROWS]
        opening.refresh(self, self.recent_entries)
        self.request_recent_pictures()
        self.player.pause()
        self.screens.setCurrentWidget(self.opening_screen)
        self._show_editor_controls(False)

    def request_recent_pictures(self):
        for number, (row, entry) in enumerate(zip(self.recent_buttons, self.recent_entries)):
            ask = self.thumbnails.add if number else self.thumbnails.request
            ask("recent", entry["path"], [(row, entry["moment"] + 1)], self._deliver_picture)

    def request_clip_pictures(self):
        moments = [
            (card, (clip["start_ms"] + clip["end_ms"]) / 2000)
            for card, clip in zip(self.clip_cards, self.ai_candidates)
        ]
        if self.video_path and moments:
            self.thumbnails.request("clips", self.video_path, moments, self._deliver_picture)

    def _deliver_picture(self, row, picture):
        if row in self.clip_cards or row in self.recent_buttons:
            row.set_picture(picture)

    def show_editor_screen(self):
        self.screens.setCurrentWidget(self.editor_screen)
        self._show_editor_controls(True)

    def toggle_opening_screen(self):
        if self.screens.currentWidget() is self.opening_screen:
            self.show_editor_screen()
        else:
            self.show_opening_screen()

    def _show_editor_controls(self, editing: bool):
        loaded = bool(self.video_path)
        self.open_button.setText("Open" if editing else "Back to editing")
        self.open_button.setVisible(editing or loaded)
        self.file_label.setVisible(editing)
        self.transport.setVisible(editing)
        self.undo_button.setVisible(editing)
        self.redo_button.setVisible(editing)
        self.generate_button.setVisible(editing)

    def name_current_video(self):
        """The episode's name, also while a recap of it is being edited."""
        path = self.video_path
        if getattr(self, "recap_editor_mode", False):
            path = self._recap_episode_source() or path
        self.file_label.setText(path.stem if path else "")
        self.file_label.setToolTip(str(path) if path else "")

    # ------------------------------------------------- clips and tabs

    def refresh_find_clips_button(self):
        found = bool(getattr(self, "ai_candidates", None))
        self.find_clips_button.setText("Find again" if found else "Find the best clips")
        clips.show_find_button(self, found)

    def show_mode_tabs(self, mode: str):
        self.tool_tabs.set_mode(mode)
        self.refresh_recap_steps()

    def refresh_recap_steps(self):
        if hasattr(self, "recap_steps"):
            recap_steps.refresh(self)

    def clear_timeline_choice(self):
        self.clear_timeline_item_selection()
        self.tool_tabs.hide_selected_item()

    # ------------------------------------------------- look

    def init_colors(self):
        self.color_window = None
        self._restyle_timer = QTimer(self)
        self._restyle_timer.setSingleShot(True)
        self._restyle_timer.setInterval(30)
        self._restyle_timer.timeout.connect(lambda: self.apply_style(settled=False))
        self.load_colors(self.settings.value(COLORS, ""))

    def load_colors(self, saved: str):
        """Colours he changed last time. Anything unreadable is left out."""
        try:
            theme.set_changes(json.loads(saved or "{}"))
        except (TypeError, ValueError):
            theme.set_changes({})

    def show_color_window(self):
        colors.show(self)

    def show_colors(self, settled: bool):
        """Show changed colours: painted things now, the stylesheet as fast as it can."""
        if settled:
            self._restyle_timer.stop()
            self.settings.setValue(COLORS, json.dumps(theme.changes()))
            self.apply_style()
        elif not self._restyle_timer.isActive():
            self._restyle_timer.start()
        self.repaint_everything()

    def apply_style(self, settled: bool = True):
        sheet = stylesheet(settled=settled)
        if sheet != self.styleSheet():  # it takes a moment, and waves aren't in it
            self.setStyleSheet(sheet)

    def repaint_everything(self):
        for widget in self.findChildren(QWidget):
            widget.update()

    def change_look(self, name: str):
        self.settings.setValue(LOOK, theme.set_look(name))
        self.apply_style()
        self.update_transcript_panel()
        self.repaint_everything()
        if self.color_window is not None:
            self.color_window.refresh()

    # ------------------------------------------------- side windows

    def show_settings(self):
        self.settings_dialog.show()
        self.settings_dialog.raise_()

    def show_details(self):
        recap = getattr(self, "recap_mode", "standard") == "recap"
        self._show_log(self.recap_log if recap else self.render_log)
        self.render_log_frame.show()
        self.render_log_frame.raise_()

    def show_other_log(self):
        showing_recap = self.log_pages.currentWidget() is self.recap_log
        self._show_log(self.render_log if showing_recap else self.recap_log)

    def _show_log(self, log):
        self.log_pages.setCurrentWidget(log)
        self.other_log_button.setText(
            "Show exporting" if log is self.recap_log else "Show recap building"
        )

    # ------------------------------------------------- the bottom strip

    def show_progress_strip(self, *, words: bool, bar: bool):
        self.progress_group.setVisible(words)
        self.render_progress_bar.setVisible(bar)
