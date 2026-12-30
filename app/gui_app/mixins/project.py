"""
ProjectMixin: saving and reopening the user's work (project_store.py), and
undo/redo for editor changes.

Everything hangs off places every edit already passes through --
save_editor_asset_plan_state(), save_manual_edit_plan(), update_selection_label()
and save_render_settings() -- so an edit added later is saved and undoable
without extra wiring.
"""

from __future__ import annotations

import copy
import time
from pathlib import Path

from PySide6.QtCore import QTimer
from PySide6.QtGui import QKeySequence, QShortcut
from PySide6.QtWidgets import QApplication, QLineEdit, QPlainTextEdit, QTextEdit

import project_store
from editor_asset_plan import save_editor_asset_plan, set_editor_plan_context
from transcript_corrections_store import same_episode

UNDO_LIMIT = 50
TYPING_MERGE_SECONDS = 1.0
# Which clip a plan belongs to is not an edit: trimming moves these on every
# mouse move, and undoing them would point the plan at a range no longer selected.
CONTEXT_KEYS = ("source_video", "selection_start", "selection_end", "edit_id", "version")


def _edit_content(plan: dict) -> dict:
    return {key: value for key, value in plan.items() if key not in CONTEXT_KEYS}


class ProjectMixin:

    # -------------------------------------------------------- setup

    def init_project_state(self):
        self.project: dict | None = None
        self.project_view_pending = False
        self.project_save_timer = QTimer(self)
        self.project_save_timer.setSingleShot(True)
        self.project_save_timer.setInterval(400)
        self.project_save_timer.timeout.connect(self.save_project_now)
        self._undo_stack: list[dict] = []
        self._redo_stack: list[dict] = []
        self._restoring_history = False
        self._last_history_push = 0.0
        self._last_history_kind = ""
        self._history_state = self._capture_history_state()

    def init_project_shortcuts(self):
        self._edit_shortcuts = []
        for keys, action in (
            ("Ctrl+Z", self.undo_edit),
            ("Ctrl+Y", self.redo_edit),
            ("Ctrl+Shift+Z", self.redo_edit),
        ):
            shortcut = QShortcut(QKeySequence(keys), self)
            shortcut.activated.connect(action)
            self._edit_shortcuts.append(shortcut)

    # ------------------------------------------------------ projects

    def project_applies(self) -> bool:
        """Recap edits live in the recap's own folder; projects cover sources."""
        return (
            getattr(self, "project", None) is not None
            and not getattr(self, "recap_editor_asset_plan_path", None)
        )

    def open_project(self, path: Path):
        self.project = None
        self.project_view_pending = False
        if getattr(self, "recap_editor_asset_plan_path", None):
            return
        self.project = project_store.load_project(path)
        self.project_view_pending = True
        # A source opened for the first time keeps the current placement.
        placement = self.project.get("caption")
        if isinstance(placement, dict):
            self.caption_position_x = placement.get("x")
            self.caption_position_y = placement.get("y")
            self.caption_scale = placement.get("scale")
        try:
            project_store.save_session(path)
        except OSError as exc:
            self.report_project_problem(exc)

    def project_manual_cuts(self) -> set[tuple[int, int]]:
        if not self.project_applies():
            return set()
        cuts = set()
        for item in self.project.get("manual_cuts") or []:
            try:
                cuts.add((int(item[0]), int(item[1])))
            except (TypeError, ValueError, IndexError):
                continue
        return cuts

    def mark_project_changed(self):
        if self.project_applies() and not self.project_view_pending:
            self.project_save_timer.start()

    def save_project_now(self):
        """Write everything worth reopening. Safe to call at any time."""
        if not hasattr(self, "project_save_timer"):
            return
        self.project_save_timer.stop()
        # Until the view is restored the window still shows the default
        # full-length selection, which must not replace the saved one.
        if not self.project_applies() or self.project_view_pending:
            return
        self.project["selection_ms"] = [self.start_ms, self.end_ms]
        self.project["manual_cuts"] = [list(key) for key in sorted(self.manual_cut_segments)]
        self.project["caption"] = {
            "x": self.caption_position_x,
            "y": self.caption_position_y,
            "scale": self.caption_scale,
        }
        self.project["music"] = {
            "path": str(self.music_path) if self.music_path else "",
            "volume": self.music_volume,
        }
        try:
            project_store.save_project(self.project)
        except OSError as exc:
            self.report_project_problem(exc)

    def remember_current_clip(self):
        """Keep the selected clip's plan in the project. In memory at once, so
        switching clips cannot outrun the delayed write to disk."""
        if not self.project_applies() or not self.editor_asset_context_matches_current_selection():
            return
        self.editor_asset_plan.setdefault("edit_id", project_store.new_edit_id())
        project_store.store_clip_plan(self.project, self.editor_asset_plan)
        self.mark_project_changed()

    def remember_loaded_plan(self):
        """After a plan was read from disk: a generator that worked on the
        current clip is one undoable step, anything else is a different clip."""
        if not hasattr(self, "_undo_stack"):
            return
        edit_id = self.editor_asset_plan.get("edit_id")
        if edit_id and edit_id == self._history_state["plan"].get("edit_id"):
            self.remember_current_clip()
            self.record_edit_history()
        else:
            self.clear_edit_history()

    def report_project_problem(self, exc: Exception):
        if hasattr(self, "render_log"):
            self.render_log.append(f"WARNING: Your edits could not be saved: {exc}")

    def restore_clip_edits_for_selection(self) -> bool:
        """Bring back the saved edits for the selected clip, if it has any."""
        if not self.project_applies() or self.end_ms <= self.start_ms:
            return False
        if self.editor_asset_context_matches_current_selection():
            return False
        plan = project_store.find_clip_plan(
            self.project, self.start_ms / 1000, self.end_ms / 1000
        )
        if plan is None:
            return False
        # A moved source file keeps its project, so point the plan at it.
        self.editor_asset_plan = set_editor_plan_context(
            plan, self.video_path, self.start_ms / 1000, self.end_ms / 1000
        )
        save_editor_asset_plan(self.editor_asset_plan)
        self.clear_edit_history()
        if hasattr(self, "load_persistent_title_state"):
            self.load_persistent_title_state()
        self.refresh_editor_asset_timeline()
        return True

    def restore_project_view(self):
        """Second half of opening a project: needs the media's duration."""
        if not self.project_view_pending or not self.project_applies():
            return
        self.project_view_pending = False
        analysis = self.project.get("analysis")
        if isinstance(analysis, dict):
            self.show_clip_suggestions(analysis)

        self._adopt_working_plan()

        music = self.project.get("music")
        if isinstance(music, dict):
            music_path = Path(str(music.get("path") or ""))
            if music.get("path") and music_path.is_file():
                self.set_music_path(music_path)
            else:
                self.clear_music()
            try:
                self.music_volume_slider.setValue(int(music.get("volume")))
            except (TypeError, ValueError):
                pass

        selection = self.project.get("selection_ms")
        try:
            start_ms, end_ms = int(selection[0]), int(selection[1])
        except (TypeError, ValueError, IndexError):
            return
        if not 0 <= start_ms < end_ms <= self.timeline.maximum():
            return
        self.start_ms, self.end_ms = start_ms, end_ms
        self.timeline.set_selection_range(start_ms, end_ms)
        index = next(
            (
                position
                for position, clip in enumerate(self.ai_candidates)
                if (clip["start_ms"], clip["end_ms"]) == (start_ms, end_ms)
            ),
            None,
        )
        self.timeline.set_selected_suggestion(index)
        self.refresh_clip_card_selection(index)
        self.update_selection_label()
        self.restore_clip_edits_for_selection()
        self.refresh_editor_asset_timeline()
        self.seek_video(start_ms)

    def _adopt_working_plan(self):
        """Edits made before projects existed are only in the working file."""
        plan = self.editor_asset_plan
        if (
            plan.get("clips")
            and not plan.get("edit_id")
            and same_episode(plan.get("source_video"), self.video_path)
        ):
            plan["edit_id"] = project_store.new_edit_id()
            project_store.store_clip_plan(self.project, plan)

    def reopen_last_session(self):
        source = project_store.last_session_source()
        if source is not None and self.video_path is None:
            self.load_video(source)

    # ---------------------------------------------------- undo / redo

    def _capture_history_state(self) -> dict:
        return {
            "plan": copy.deepcopy(getattr(self, "editor_asset_plan", {})),
            "cuts": set(getattr(self, "manual_cut_segments", set())),
        }

    def clear_edit_history(self):
        if not hasattr(self, "_undo_stack"):
            return
        self._undo_stack.clear()
        self._redo_stack.clear()
        self._history_state = self._capture_history_state()

    def record_edit_history(self):
        if not hasattr(self, "_undo_stack") or self._restoring_history:
            return
        before, after = self._history_state, self._capture_history_state()
        self._history_state = after
        old, new = _edit_content(before["plan"]), _edit_content(after["plan"])
        if old == new and before["cuts"] == after["cuts"]:
            return
        changed = {key for key in old.keys() | new.keys() if old.get(key) != new.get(key)}
        kind = "title" if changed == {"persistent_title"} else ""
        now = time.monotonic()
        # Typing a title saves on every letter; keep that as one undo step.
        merge = (
            kind == "title"
            and self._last_history_kind == "title"
            and now - self._last_history_push < TYPING_MERGE_SECONDS
        )
        self._last_history_push, self._last_history_kind = now, kind
        self._redo_stack.clear()
        if not merge:
            self._undo_stack.append(before)
            del self._undo_stack[:-UNDO_LIMIT]

    def undo_edit(self):
        self._step_history(self._undo_stack, self._redo_stack, "undo")

    def redo_edit(self):
        self._step_history(self._redo_stack, self._undo_stack, "redo")

    def _step_history(self, source: list, target: list, text_action: str):
        focused = QApplication.focusWidget()
        if isinstance(focused, (QLineEdit, QPlainTextEdit, QTextEdit)) and not focused.isReadOnly():
            getattr(focused, text_action)()
            return
        if not source or self.batch_is_running():
            return
        target.append(self._capture_history_state())
        state = source.pop()
        current = self.editor_asset_plan
        plan = copy.deepcopy(state["plan"])
        for key in CONTEXT_KEYS:
            if key in current:
                plan[key] = current[key]
            else:
                plan.pop(key, None)
        self._restoring_history = True
        try:
            self.editor_asset_plan = plan
            self.selected_sfx_clip_id = None
            self.selected_emoji_clip_id = None
            self.selected_timeline_item_kind = None
            self.selected_timeline_item_id = None
            self.save_editor_asset_plan_state()
            if self.manual_cut_segments != state["cuts"]:
                self.manual_cut_segments = set(state["cuts"])
                self.save_manual_edit_plan()
                self.update_transcript_panel()
                self.refresh_transcript_timeline_overlays()
            if hasattr(self, "load_persistent_title_state"):
                self.load_persistent_title_state()
            self.refresh_editor_asset_timeline()
        finally:
            self._restoring_history = False
            self._history_state = self._capture_history_state()
            self._last_history_kind = ""
