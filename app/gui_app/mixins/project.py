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
from PySide6.QtMultimedia import QMediaPlayer
from PySide6.QtWidgets import QApplication, QLineEdit, QPlainTextEdit, QTextEdit

import project_store
from editor_asset_plan import (
    clips_of_kind,
    load_editor_asset_plan,
    replace_kind_clips,
    save_editor_asset_plan,
    set_editor_plan_context,
    upsert_clip,
)
from pipeline_paths import WORK_DIR
from transcript_corrections_store import same_episode

UNDO_LIMIT = 50
GESTURE_MERGE_SECONDS = 1.0
# Values that change continuously under a drag, a slider or a spin box.
GESTURE_FIELDS = {
    "start", "end", "duration", "trim_in", "trim_out", "gain_db", "volume",
    "position_x", "position_y", "scale", "manual_override", "locked",
}
# Which clip a plan belongs to is not part of its content. A trim moves the
# selection, and is undone together with the selection on screen.
CONTEXT_KEYS = ("source_video", "selection_start", "selection_end", "edit_id", "version")


def _edit_content(plan: dict) -> dict:
    return {key: value for key, value in plan.items() if key not in CONTEXT_KEYS}


def _trim(plan: dict) -> tuple | None:
    if "selection_start" not in plan or "selection_end" not in plan:
        return None
    return plan["selection_start"], plan["selection_end"]


def _gesture_key(old: dict, new: dict) -> tuple | None:
    """What one continuous gesture is changing, or None for a one-off edit."""
    changed = {key for key in old.keys() | new.keys() if old.get(key) != new.get(key)}
    if changed == {"persistent_title"}:
        return ("title",)
    if changed != {"clips"}:
        return None
    before = {str(clip.get("id")): clip for clip in old.get("clips") or []}
    after = {str(clip.get("id")): clip for clip in new.get("clips") or []}
    if before.keys() != after.keys():
        return None
    moved = [clip_id for clip_id in after if before[clip_id] != after[clip_id]]
    if len(moved) != 1:
        return None
    a, b = before[moved[0]], after[moved[0]]
    if {key for key in a.keys() | b.keys() if a.get(key) != b.get(key)} <= GESTURE_FIELDS:
        return ("clip", moved[0])
    return None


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
        self._last_gesture: tuple | None = None
        self._last_history_dragging = False
        self._plan_jobs: dict[str, dict] = {}
        self._copied_clip: dict | None = None
        self._history_state = self._capture_history_state()

    def init_project_shortcuts(self):
        self._edit_shortcuts = []
        for keys, action in (
            ("Ctrl+Z", self.undo_edit),
            ("Ctrl+Y", self.redo_edit),
            ("Ctrl+Shift+Z", self.redo_edit),
            ("Ctrl+C", self.copy_selected_clip),
            ("Ctrl+V", self.paste_clip),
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

    def open_clip_edits_for_selection(self):
        """Bring back the selected clip's edits, or start it with none.

        Either way the plan and the undo steps belong to the clip on screen
        from the moment it is selected, not only after its first edit. Nothing
        is written for a clip that is only looked at.
        """
        if not self.project_applies() or self.end_ms <= self.start_ms:
            return
        if self.editor_asset_context_matches_current_selection():
            return
        if not self.restore_clip_edits_for_selection():
            self.editor_asset_plan.pop("edit_id", None)
            self.editor_asset_plan = set_editor_plan_context(
                self.editor_asset_plan,
                self.video_path,
                self.start_ms / 1000,
                self.end_ms / 1000,
                clear_clips_on_change=True,
            )
            self.clear_edit_history()
            if hasattr(self, "load_persistent_title_state"):
                self.load_persistent_title_state()

    def restore_project_view(self):
        """Second half of opening a project: needs the media's duration."""
        if not self.project_view_pending or not self.project_applies():
            return
        self.project_view_pending = False
        analysis = self.project.get("analysis")
        if isinstance(analysis, dict):
            self.show_clip_suggestions(analysis, seek=False)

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
        self.open_clip_edits_for_selection()
        self.refresh_editor_asset_timeline()
        self.preview_prime_position_ms = start_ms
        self.timeline.setValue(start_ms)
        # The media is still loading here, so a seek now would be dropped.
        QTimer.singleShot(0, self.show_restored_position)

    def show_restored_position(self):
        if self.player.playbackState() == QMediaPlayer.PlaybackState.StoppedState:
            self.prime_preview_frame()
        elif self.player.playbackState() == QMediaPlayer.PlaybackState.PausedState:
            self.seek_video(self.preview_prime_position_ms)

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

    # ------------------------------------------- background planners

    def begin_plan_job(self, kind: str, plan_path: Path) -> Path:
        """Give a planner its own copy of the plan to write into, so its result
        cannot land on whichever clip happens to be selected when it is done."""
        self._plan_jobs.pop(kind, None)
        if not self.project_applies():
            return plan_path  # a recap has one plan, in its own folder
        job_path = WORK_DIR / f"{kind.lower()}_job_plan.json"
        save_editor_asset_plan(self.editor_asset_plan, job_path)
        self._plan_jobs[kind] = {
            "path": job_path,
            "source": self.video_path,
            "edit_id": self.editor_asset_plan.get("edit_id"),
        }
        return job_path

    def finish_plan_job(self, kind: str) -> bool:
        """Merge a planner's result. False if its clip is no longer on screen."""
        job = self._plan_jobs.pop(kind, None)
        if job is None:
            self.load_editor_asset_plan_state()
            return True
        generated = [
            clip
            for clip in clips_of_kind(load_editor_asset_plan(job["path"]), kind)
            if not clip.get("manual_override") and not clip.get("locked")
        ]
        if self.project_applies() and self.editor_asset_plan.get("edit_id") == job["edit_id"]:
            self.editor_asset_plan = replace_kind_clips(self.editor_asset_plan, kind, generated)
            self.save_editor_asset_plan_state()
            self.refresh_editor_asset_timeline()
            return True
        same_source = self.project_applies() and self.video_path == job["source"]
        project = self.project if same_source else project_store.load_project(job["source"])
        plan = project["clips"].get(job["edit_id"])
        if plan is not None:
            project_store.store_clip_plan(project, replace_kind_clips(plan, kind, generated))
            try:
                project_store.save_project(project)
            except OSError as exc:
                self.report_project_problem(exc)
        return False

    # ------------------------------------------------- copy / paste

    def _typing_widget(self):
        focused = QApplication.focusWidget()
        if isinstance(focused, (QLineEdit, QPlainTextEdit, QTextEdit)):
            return focused
        return None

    def paste_position_ms(self) -> int:
        return int(self.timeline.value())

    def copy_selected_clip(self):
        typing = self._typing_widget()
        if typing is not None:
            typing.copy()
            return
        clip = self.selected_sfx_clip() or self.selected_emoji_clip()
        if clip is not None:
            self._copied_clip = copy.deepcopy(clip)

    def paste_clip(self):
        typing = self._typing_widget()
        if typing is not None:
            typing.paste()
            return
        if self._copied_clip is None or not self.video_path or self.batch_is_running():
            return
        position = self.paste_position_ms()
        clip = copy.deepcopy(self._copied_clip)
        length = float(clip["end"]) - float(clip["start"])
        if not self.start_ms <= position < self.end_ms or length > (self.end_ms - self.start_ms) / 1000:
            self.suggestions_label.setText(
                "Move the playhead inside the selected clip to paste there."
            )
            return
        self.ensure_current_editor_asset_context(clear_on_change=True)
        kind = str(clip["kind"]).upper()
        start = min(position / 1000, self.end_ms / 1000 - length)
        clip.update(
            id=f"{kind}_{project_store.new_edit_id()}",
            start=round(start, 3),
            end=round(start + length, 3),
            duration=round(length, 3),
            manual_override=True,
            locked=True,
        )
        self.editor_asset_plan = upsert_clip(self.editor_asset_plan, clip)
        self.selected_sfx_clip_id = clip["id"] if kind == "SFX" else None
        self.selected_emoji_clip_id = clip["id"] if kind == "EMOJI" else None
        self.selected_timeline_item_kind = kind
        self.selected_timeline_item_id = clip["id"]
        self.save_editor_asset_plan_state()
        self.refresh_editor_asset_timeline()

    # ---------------------------------------------------- undo / redo

    def _capture_history_state(self) -> dict:
        return {
            "plan": copy.deepcopy(getattr(self, "editor_asset_plan", {})),
            "cuts": set(getattr(self, "manual_cut_segments", set())),
        }

    def clear_edit_history(self):
        if not hasattr(self, "_undo_stack"):
            return
        self._last_gesture = None
        self._undo_stack.clear()
        self._redo_stack.clear()
        self._history_state = self._capture_history_state()

    def record_edit_history(self):
        if not hasattr(self, "_undo_stack") or self._restoring_history:
            return
        before, after = self._history_state, self._capture_history_state()
        self._history_state = after
        dragging = bool(getattr(getattr(self, "timeline", None), "dragging_asset_clip", False))
        was_dragging, self._last_history_dragging = self._last_history_dragging, dragging
        old, new = _edit_content(before["plan"]), _edit_content(after["plan"])
        trimmed = _trim(before["plan"]) != _trim(after["plan"])
        if old == new and before["cuts"] == after["cuts"] and not trimmed:
            return
        # A drag, a slider or typing saves many times; keep it one undo step.
        gesture = (
            _gesture_key(old, new)
            if before["cuts"] == after["cuts"] and not trimmed
            else None
        )
        now = time.monotonic()
        merge = (
            gesture is not None
            and gesture == self._last_gesture
            and (
                was_dragging
                if dragging
                else now - self._last_history_push < GESTURE_MERGE_SECONDS
            )
        )
        self._last_history_push, self._last_gesture = now, gesture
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
        trim = _trim(state["plan"])
        untrim = (
            trim is not None
            and trim != _trim(current)
            and getattr(self, "recap_editor_asset_plan_path", None) is None
        )
        if untrim:
            plan["selection_start"], plan["selection_end"] = trim
        self._restoring_history = True
        try:
            self.editor_asset_plan = plan
            if untrim:
                self.start_ms, self.end_ms = (round(seconds * 1000) for seconds in trim)
                self.timeline.set_selection_range(self.start_ms, self.end_ms)
                self.update_selection_label()
            self.selected_sfx_clip_id = None
            self.selected_emoji_clip_id = None
            self.selected_timeline_item_kind = None
            self.selected_timeline_item_id = None
            self.save_editor_asset_plan_state()
            cuts_changed = self.manual_cut_segments != state["cuts"]
            if cuts_changed:
                self.manual_cut_segments = set(state["cuts"])
                self.save_manual_edit_plan()
            if cuts_changed or untrim:
                self.update_transcript_panel()
                self.refresh_transcript_timeline_overlays()
            if hasattr(self, "load_persistent_title_state"):
                self.load_persistent_title_state()
            self.refresh_editor_asset_timeline()
        finally:
            self._restoring_history = False
            self._history_state = self._capture_history_state()
            self._last_gesture = None
