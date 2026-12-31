"""
ShortsFactoryWindow, the QMainWindow that composes the entire desktop
app, and its main() launcher. The controls themselves are built in panels/
(one file per panel, put together by panels/layout.py). Owns QSettings load, QProcess setup for every subprocess the
GUI can launch (render, transcript preload, emoji preview planning),
keyboard shortcuts, and the single app-wide eventFilter() that the
emoji/caption placement-editor drag interactions route through. Everything else lives in
mixins/ -- see each mixin file's own docstring for what it owns; this
class's own body is mostly __init__ and layout construction, with method
bodies for each functional area coming from whichever mixin implements
them.
"""

from __future__ import annotations

import ctypes
import os
import sys
from pathlib import Path

from PySide6.QtCore import Qt, QEvent, QPoint, QProcess, QProcessEnvironment, QSettings, QTimer
from PySide6.QtGui import QIcon
from PySide6.QtMultimedia import QAudioOutput, QMediaPlayer
from PySide6.QtWidgets import QApplication, QLineEdit, QMainWindow, QPlainTextEdit, QTextEdit

import narrator_server
import ollama_server
import post_words
from editor_asset_plan import load_editor_asset_plan
from visual_emphasis import (
    auto_cut_aggression_from_energy,
    coerce_auto_cut_aggression,
    normalize_sfx_mode,
)
from visual_fx import coerce_visual_fx_strength
from standard_audio_pitch import (
    DEFAULT_STANDARD_AUDIO_PITCH_SEMITONES,
    coerce_standard_audio_pitch,
)
from standard_video_speed import (
    DEFAULT_STANDARD_VIDEO_SPEED,
    coerce_standard_video_speed,
)

from .constants import ROOT
from .settings_keys import (
    AUTO_CUTS_ENABLED,
    AUTO_CUT_AGGRESSION,
    EDIT_ENERGY,
    EMOJI_ENABLED,
    FILTERS_ENABLED,
    FX_INTENSITY,
    LOOK,
    MIN_EMOJI_EVENTS,
    PREVIEW_VOLUME,
    RECAP_NARRATION_GAIN_DB,
    RECAP_NARRATION_SPEED,
    RECAP_NARRATION_PITCH_SEMITONES,
    RECAP_SOURCE_PITCH_SEMITONES,
    RECAP_SCRIPT_SOURCE,
    RECAP_SPEED,
    RECAP_VOICE,
    SFX_MODE,
    STANDARD_AUDIO_PITCH_SEMITONES,
    STANDARD_VIDEO_SPEED,
    TRANSCRIPTION_QUALITY,
    VISUAL_FX_STRENGTH,
    WINDOW,
)
from . import diagnostics, theme
from .panels import layout
from .scrub_audio import ScrubAudio
from .sfx_preview import SfxPreview
from .standard_pitch_preview import StandardPitchPreview
from .thumbnails import Thumbnails

from recap_media.orpheus_provider import DEFAULT_VOICE as DEFAULT_ORPHEUS_VOICE
from recap_media.audio_mix import DEFAULT_NARRATION_GAIN_DB
from recap_media.render import (
    DEFAULT_NARRATION_PITCH_SEMITONES,
    DEFAULT_SOURCE_PITCH_SEMITONES,
    NARRATION_PITCH_SEMITONES_RANGE,
)

from .mixins.ai_clip_hunter import AIClipHunterMixin
from .mixins.batch_clips import BatchClipsMixin
from .mixins.caption_preview import CaptionPreviewMixin
from .mixins.editor_assets import EditorAssetsMixin
from .mixins.emoji_preview import EmojiPreviewMixin
from .mixins.music import MusicMixin
from .mixins.playback import PlaybackMixin
from .mixins.persistent_title import PersistentTitleMixin
from .mixins.posting import PostingMixin
from .mixins.project import ProjectMixin
from .mixins.uploading import UploadingMixin
from .mixins.recap import RecapMixin
from .mixins.reliability import ReliabilityMixin
from .mixins.render_pipeline import RenderPipelineMixin
from .mixins.settings import SettingsMixin
from .mixins.transcript import TranscriptMixin
from .mixins.workspace import WorkspaceMixin


class ShortsFactoryWindow(
    QMainWindow,
    PlaybackMixin,
    TranscriptMixin,
    SettingsMixin,
    AIClipHunterMixin,
    BatchClipsMixin,
    MusicMixin,
    RenderPipelineMixin,
    PersistentTitleMixin,
    EditorAssetsMixin,
    EmojiPreviewMixin,
    CaptionPreviewMixin,
    RecapMixin,
    PostingMixin,
    ProjectMixin,
    ReliabilityMixin,
    UploadingMixin,
    WorkspaceMixin,
):

    def __init__(self):

        super().__init__()

        self.video_path: Path | None = None

        self.start_ms = 0
        self.end_ms = 0

        self.render_process = QProcess(self)

        self.render_process.setWorkingDirectory(
            str(ROOT)
        )

        # Force UTF-8 for render.py and every Python subprocess it launches.
        # This prevents Windows cp1252 crashes when logs contain emoji or
        # other Unicode characters.
        process_env = QProcessEnvironment.systemEnvironment()
        process_env.insert("PYTHONIOENCODING", "utf-8")
        process_env.insert("PYTHONUTF8", "1")

        # render.py's own stdout is a pipe (not a terminal), so Python
        # defaults to full block-buffering for it -- its own print()
        # "=== STEP N ===" progress headers then sit in that buffer for
        # the entire multi-minute render and only appear all at once right
        # before the process exits, even though the ffmpeg/whisper
        # subprocesses it shells out to stream their own output live (each
        # is short-lived, so its buffer auto-flushes at its own exit).
        # Forcing every Python process this app launches fully unbuffered
        # makes the live render log actually reflect progress in real time.
        process_env.insert("PYTHONUNBUFFERED", "1")

        self.render_process.setProcessEnvironment(
            process_env
        )

        # Shared with the Make Clips runner (BatchClipsMixin) so its QProcess
        # gets the same UTF-8 / unbuffered environment as every other one.
        self.subprocess_env = process_env

        self.render_process.readyReadStandardOutput.connect(
            self.read_render_output
        )

        self.render_process.readyReadStandardError.connect(
            self.read_render_error
        )

        self.render_process.finished.connect(
            self.render_finished
        )

        self.analysis_process = QProcess(self)

        self.analysis_process.setWorkingDirectory(
            str(ROOT)
        )

        self.analysis_process.setProcessEnvironment(
            process_env
        )

        self.analysis_process.readyReadStandardOutput.connect(
            self.read_analysis_output
        )

        self.analysis_process.readyReadStandardError.connect(
            self.read_analysis_error
        )

        self.analysis_process.finished.connect(
            self.analysis_finished
        )

        self.analysis_stage: str | None = None
        self.analysis_source: Path | None = None
        self.preview_prime_position_ms = 0

        # Background source-transcript preparation. This uses the same
        # subtitles.py cache path/quality rules as Find Best Clips, but runs
        # as soon as a source is loaded so later analysis can reuse it.
        self.transcript_preload_process = QProcess(self)
        self.transcript_preload_process.setWorkingDirectory(
            str(ROOT)
        )
        self.transcript_preload_process.setProcessEnvironment(
            process_env
        )
        self.transcript_preload_process.readyReadStandardOutput.connect(
            self.read_transcript_preload_output
        )
        self.transcript_preload_process.readyReadStandardError.connect(
            self.read_transcript_preload_error
        )
        self.transcript_preload_process.finished.connect(
            self.transcript_preload_finished
        )
        self.transcript_preload_source = ""
        self.transcript_preload_quality = ""
        self.transcript_preload_output = ""
        self.pending_find_best_after_preload = False

        self.emoji_preview_process = QProcess(self)

        self.emoji_preview_process.setWorkingDirectory(
            str(ROOT)
        )

        self.emoji_preview_process.setProcessEnvironment(
            process_env
        )

        self.emoji_preview_process.finished.connect(
            self.emoji_preview_plan_finished
        )

        self.emoji_preview_dragging = False
        self.emoji_preview_drag_slot = None
        self.emoji_preview_drag_origin = QPoint()
        self.emoji_preview_drag_start_x = 0.0
        self.emoji_preview_drag_start_y = 0.0
        self.emoji_preview_active: list = []
        self.emoji_preview_labels: list = []

        self.caption_position_x: float | None = None
        self.caption_position_y: float | None = None
        self.caption_scale: float | None = None
        self.caption_preview_dragging = False
        self.caption_preview_drag_origin = QPoint()
        self.caption_preview_drag_start_x = 0.0
        self.caption_preview_drag_start_y = 0.0
        self.youtube_ui_preview_enabled = False

        self.editor_asset_plan: dict = load_editor_asset_plan()
        self.selected_sfx_clip_id: str | None = None
        self.selected_emoji_clip_id: str | None = None
        self.selected_timeline_item_kind: str | None = None
        self.selected_timeline_item_id: str | None = None
        self.sfx_preview_triggered: set[str] = set()
        self.sfx_preview_last_position = -1

        # Pre-render subject-aware 9:16 framing stage.
        self.reframe_process = QProcess(self)

        self.reframe_process.setWorkingDirectory(
            str(ROOT)
        )

        self.reframe_process.setProcessEnvironment(
            process_env
        )

        self.reframe_process.readyReadStandardOutput.connect(
            self.read_reframe_output
        )

        self.reframe_process.readyReadStandardError.connect(
            self.read_reframe_error
        )

        self.reframe_process.finished.connect(
            self.reframe_finished
        )

        self.pending_render_source: Path | None = None
        self.pending_render_duration_seconds = 0.0
        self.pending_original_start_seconds = 0.0
        self.pending_original_end_seconds = 0.0
        self.render_progress_active = False
        self.render_progress_started_at = 0.0
        self.render_progress_stage_started_at = 0.0
        self.render_progress_estimate_seconds = 0.0
        self.render_progress_stage = "idle"
        self.render_progress_floor = 0
        self.render_progress_ceiling = 100
        self.render_progress_stage_estimate_seconds = 1.0
        self.render_progress_last_value = 0
        self.render_said = ""

        self.music_path: Path | None = None
        self.music_volume = 18

        # AI clip candidates currently shown in the editor.
        # Each item stores rank, timing, score, hook, description, and reason.
        self.ai_candidates: list[dict] = []

        self.source_transcript_segments: list[dict] = []

        # Manual transcript cuts are stored using absolute source timing.
        # They survive switching between AI clip candidates for the same source.
        self.manual_cut_segments: set[tuple[int, int]] = set()

        # User-fixed transcript text, keyed by absolute source segment timing.
        self.transcript_corrections: dict[tuple[int, int], str] = {}

        self.updating_timeline_item_inspector = False
        self.updating_timeline_controls = False
        self.paused_seek_refresh_pending = False
        self.selection_loop_enabled = False
        self.play_request_counter = 0
        self.settings = QSettings(
            "ShortsFactory",
            "ShortsFactory",
        )
        self.preview_volume = int(
            self.settings.value(
                PREVIEW_VOLUME,
                80,
            )
            or 80
        )
        self.preview_volume = max(
            0,
            min(
                100,
                self.preview_volume,
            ),
        )
        self.transcription_quality = str(
            self.settings.value(
                TRANSCRIPTION_QUALITY,
                "AUTO",
            )
            or "AUTO"
        ).upper()
        if self.transcription_quality not in {
            "AUTO",
            "FAST",
            "ACCURATE",
        }:
            self.transcription_quality = "AUTO"

        legacy_edit_energy = self.settings.value(EDIT_ENERGY, None)
        legacy_slider_value = (
            auto_cut_aggression_from_energy(legacy_edit_energy)
            if legacy_edit_energy is not None
            else None
        )
        if legacy_edit_energy is not None:
            self.settings.remove(EDIT_ENERGY)

        # The former on/off controls are now represented by their sliders:
        # zero means disabled. Migrate old stored booleans once, while an
        # explicit slider value remains authoritative.
        legacy_auto_cuts_value = self.settings.value(AUTO_CUTS_ENABLED, None)
        legacy_auto_cuts_disabled = (
            legacy_auto_cuts_value is not None
            and str(legacy_auto_cuts_value).strip().lower() in ("false", "0", "")
        )
        if legacy_auto_cuts_value is not None:
            self.settings.remove(AUTO_CUTS_ENABLED)
        stored_auto_cut_aggression = self.settings.value(AUTO_CUT_AGGRESSION, None)
        if stored_auto_cut_aggression is None:
            self.auto_cut_aggression = (
                0 if legacy_auto_cuts_disabled else legacy_slider_value or 50
            )
            if legacy_slider_value is not None or legacy_auto_cuts_disabled:
                self.settings.setValue(
                    AUTO_CUT_AGGRESSION,
                    self.auto_cut_aggression,
                )
        else:
            self.auto_cut_aggression = coerce_auto_cut_aggression(
                stored_auto_cut_aggression
            )
        self.standard_audio_pitch_semitones = coerce_standard_audio_pitch(
            self.settings.value(
                STANDARD_AUDIO_PITCH_SEMITONES,
                DEFAULT_STANDARD_AUDIO_PITCH_SEMITONES,
            )
        )
        self.standard_video_speed = coerce_standard_video_speed(
            self.settings.value(
                STANDARD_VIDEO_SPEED,
                DEFAULT_STANDARD_VIDEO_SPEED,
            )
        )

        legacy_filters_value = self.settings.value(FILTERS_ENABLED, None)
        legacy_filters_disabled = (
            legacy_filters_value is not None
            and str(legacy_filters_value).strip().lower() in ("false", "0", "")
        )
        if legacy_filters_value is not None:
            self.settings.remove(FILTERS_ENABLED)

        self.emoji_enabled = str(
            self.settings.value(
                EMOJI_ENABLED,
                True,
            )
        ).strip().lower() not in ("false", "0", "")

        self.recap_voice = str(
            self.settings.value(
                RECAP_VOICE,
                DEFAULT_ORPHEUS_VOICE,
            )
            or DEFAULT_ORPHEUS_VOICE
        )
        self.recap_script_source = str(
            self.settings.value(RECAP_SCRIPT_SOURCE, "local") or "local"
        ).strip().lower()
        if self.recap_script_source not in {"local", "external"}:
            self.recap_script_source = "local"
        try:
            self.recap_speed = float(self.settings.value(RECAP_SPEED, 1.5) or 1.5)
        except (TypeError, ValueError):
            self.recap_speed = 1.5
        self.recap_speed = max(1.0, min(2.0, self.recap_speed))
        try:
            self.recap_narration_speed = float(
                self.settings.value(RECAP_NARRATION_SPEED, 1.0) or 1.0
            )
        except (TypeError, ValueError):
            self.recap_narration_speed = 1.0
        self.recap_narration_speed = max(0.8, min(1.2, self.recap_narration_speed))
        try:
            self.recap_narration_gain_db = float(
                self.settings.value(
                    RECAP_NARRATION_GAIN_DB,
                    DEFAULT_NARRATION_GAIN_DB,
                )
                or DEFAULT_NARRATION_GAIN_DB
            )
        except (TypeError, ValueError):
            self.recap_narration_gain_db = DEFAULT_NARRATION_GAIN_DB
        try:
            self.recap_narration_pitch_semitones = float(
                self.settings.value(
                    RECAP_NARRATION_PITCH_SEMITONES,
                    DEFAULT_NARRATION_PITCH_SEMITONES,
                )
                or DEFAULT_NARRATION_PITCH_SEMITONES
            )
        except (TypeError, ValueError):
            self.recap_narration_pitch_semitones = DEFAULT_NARRATION_PITCH_SEMITONES
        pitch_low, pitch_high = NARRATION_PITCH_SEMITONES_RANGE
        self.recap_narration_pitch_semitones = max(
            pitch_low,
            min(pitch_high, self.recap_narration_pitch_semitones),
        )
        stored_visual_fx_strength = self.settings.value(VISUAL_FX_STRENGTH, None)
        if stored_visual_fx_strength is None:
            self.visual_fx_strength = legacy_slider_value or 50
            if legacy_slider_value is not None:
                self.settings.setValue(
                    VISUAL_FX_STRENGTH,
                    self.visual_fx_strength,
                )
        else:
            self.visual_fx_strength = coerce_visual_fx_strength(
                stored_visual_fx_strength
            )
        try:
            self.recap_source_pitch_semitones = float(
                self.settings.value(
                    RECAP_SOURCE_PITCH_SEMITONES,
                    DEFAULT_SOURCE_PITCH_SEMITONES,
                )
                or DEFAULT_SOURCE_PITCH_SEMITONES
            )
        except (TypeError, ValueError):
            self.recap_source_pitch_semitones = DEFAULT_SOURCE_PITCH_SEMITONES
        self.recap_source_pitch_semitones = max(
            pitch_low,
            min(pitch_high, self.recap_source_pitch_semitones),
        )
        self.recap_active_script: dict | None = None
        self.recap_active_inputs = None
        self.recap_artifact_context = None
        self.recap_external_script_path: Path | None = None
        self.recap_script_valid = False
        self.recap_sequence = None

        try:
            self.min_emoji_events = max(
                0,
                min(
                    10,
                    int(
                        self.settings.value(
                            MIN_EMOJI_EVENTS,
                            0,
                        )
                    ),
                ),
            )
        except (TypeError, ValueError):
            self.min_emoji_events = 0
        stored_fx_intensity = self.settings.value(FX_INTENSITY, None)
        try:
            self.fx_intensity = min(
                2.0,
                max(
                    0.0,
                    float(
                        0.0
                        if stored_fx_intensity is None and legacy_filters_disabled
                        else stored_fx_intensity
                        if stored_fx_intensity is not None
                        else 1.0
                    ),
                ),
            )
        except (TypeError, ValueError):
            self.fx_intensity = 1.0
        if stored_fx_intensity is None and legacy_filters_disabled:
            self.settings.setValue(FX_INTENSITY, self.fx_intensity)

        self.sfx_mode = normalize_sfx_mode(
            self.settings.value(
                SFX_MODE,
                "AUTO",
            )
            or "AUTO"
        )

        self.music_process = QProcess(self)

        self.music_process.setWorkingDirectory(
            str(ROOT)
        )

        self.music_process.setProcessEnvironment(
            process_env
        )

        self.music_process.readyReadStandardOutput.connect(
            self.read_music_output
        )

        self.music_process.readyReadStandardError.connect(
            self.read_music_error
        )

        self.music_process.finished.connect(
            self.music_finished
        )

        self.sfx_process = QProcess(self)

        self.sfx_process.setWorkingDirectory(
            str(ROOT)
        )

        self.sfx_process.setProcessEnvironment(
            process_env
        )

        self.sfx_process.readyReadStandardOutput.connect(
            self.read_sfx_output
        )

        self.sfx_process.readyReadStandardError.connect(
            self.read_sfx_error
        )

        self.sfx_process.finished.connect(
            self.sfx_finished
        )

        self.emoji_generate_process = QProcess(self)

        self.emoji_generate_process.setWorkingDirectory(
            str(ROOT)
        )

        self.emoji_generate_process.setProcessEnvironment(
            process_env
        )

        self.emoji_generate_process.readyReadStandardOutput.connect(
            self.read_emoji_generate_output
        )

        self.emoji_generate_process.readyReadStandardError.connect(
            self.read_emoji_generate_error
        )

        self.emoji_generate_process.finished.connect(
            self.emoji_generate_finished
        )

        self.render_progress_timer = QTimer(
            self
        )
        self.render_progress_timer.setInterval(
            500
        )
        self.render_progress_timer.timeout.connect(
            self.update_render_progress
        )

        # Always-on footer activity polling. Render progress remains
        # determinate; every other QProcess-backed generation task is shown
        # as an indeterminate busy bar so the user never has to scroll to see
        # whether ShortsFactory is still working.
        self.global_progress_timer = QTimer(
            self
        )
        self.global_progress_timer.setInterval(
            250
        )
        self.global_progress_timer.timeout.connect(
            self.update_global_progress
        )

        self.setWindowTitle(
            "ShortsFactory"
        )

        self.resize(1500, 900)
        self.setMinimumSize(1180, 700)
        self.setAcceptDrops(True)

        self.audio_output = QAudioOutput()

        self.audio_output.setVolume(
            self.preview_volume
            / 100
        )

        self.player = QMediaPlayer()
        self.standard_pitch_preview = StandardPitchPreview(self)
        self.standard_pitch_preview_restart_timer = QTimer(self)
        self.standard_pitch_preview_restart_timer.setSingleShot(True)
        self.standard_pitch_preview_restart_timer.setInterval(120)
        self.standard_pitch_preview_restart_timer.timeout.connect(
            self.restart_standard_pitch_preview
        )

        self.player.setAudioOutput(
            self.audio_output
        )

        self.player.positionChanged.connect(
            self.position_changed
        )

        self.player.durationChanged.connect(
            self.duration_changed
        )

        self.player.playbackStateChanged.connect(
            self.update_play_button
        )
        self.player.playbackStateChanged.connect(
            self.silence_when_not_playing
        )

        self.player.mediaStatusChanged.connect(
            self.media_status_changed
        )

        self.player.errorOccurred.connect(
            self.playback_error_occurred
        )

        self.sfx_preview = SfxPreview(self)
        self.scrub_audio = ScrubAudio(self)
        self.sfx_prepare_timer = QTimer(self)
        self.sfx_prepare_timer.setSingleShot(True)
        self.sfx_prepare_timer.setInterval(250)
        self.sfx_prepare_timer.timeout.connect(self.prepare_sfx_preview)

        self.music_preview_audio = QAudioOutput()
        self.music_preview_player = QMediaPlayer()
        self.music_preview_player.setAudioOutput(
            self.music_preview_audio
        )
        self.music_preview_player.setLoops(
            QMediaPlayer.Loops.Infinite
        )
        self.player.playbackStateChanged.connect(
            self.update_music_preview_playback_state
        )

        self.thumbnails = Thumbnails(self)
        theme.set_look(str(self.settings.value(LOOK, theme.DEFAULT_LOOK)))
        self.init_colors()
        self.init_posting()
        self.init_uploading()
        self.build_ui()
        self.apply_style()
        app = QApplication.instance()
        if app is not None:
            app.installEventFilter(
                self
            )
        self.init_project_state()
        self.init_project_shortcuts()
        self.init_reliability()
        self.load_editor_asset_plan_state()
        self.global_progress_timer.start()
        self.update_global_progress()

    def build_ui(self):

        self.setCentralWidget(layout.build(self))
        self.set_standard_short_mode()
        self.show_opening_screen()

    def keyPressEvent(
        self,
        event,
    ):

        if self.handle_editor_shortcut(
            event
        ):
            return

        super().keyPressEvent(
            event
        )

    def _point_in_widget(self, widget, event, watched=None) -> bool:
        try:
            point = event.position().toPoint()
            parent = widget.parentWidget()
            if watched is not None and parent is not None and watched is not parent:
                point = watched.mapTo(parent, point)
            return widget.geometry().contains(point)
        except AttributeError:
            return False

    def eventFilter(
        self,
        watched,
        event,
    ):

        video_widget = getattr(
            self,
            "video_widget",
            None,
        )
        preview_surface_widgets = (
            video_widget,
            getattr(self, "program_monitor_composition", video_widget),
        )

        title_handle_widgets = list(
            getattr(self, "persistent_title_resize_handles", {}).values()
        )
        title_label = getattr(self, "persistent_title_preview_label", None)

        if (
            event.type() == QEvent.Type.MouseButtonPress
            and event.button() == Qt.MouseButton.LeftButton
            and hasattr(self, "persistent_title_resize_handles")
        ):
            if self.begin_persistent_title_resize_drag(event, watched):
                event.accept()
                return True

        if (
            getattr(self, "persistent_title_resize_dragging", False)
            and event.type() == QEvent.Type.MouseMove
        ):
            self.update_persistent_title_resize_drag(event)
            event.accept()
            return True

        if (
            getattr(self, "persistent_title_resize_dragging", False)
            and event.type() == QEvent.Type.MouseButtonRelease
        ):
            self.finish_persistent_title_resize_drag()
            event.accept()
            return True

        if (
            event.type() == QEvent.Type.MouseButtonDblClick
            and event.button() == Qt.MouseButton.LeftButton
            and title_label is not None
            and title_label.isVisible()
            and (
                watched is title_label
                or (
                    watched in preview_surface_widgets
                    and self._point_in_widget(title_label, event, watched)
                )
            )
        ):
            self.edit_persistent_title_from_preview()
            event.accept()
            return True

        if (
            event.type() == QEvent.Type.MouseButtonPress
            and event.button() == Qt.MouseButton.LeftButton
            and (
                watched in preview_surface_widgets
                or watched is title_label
                or watched in title_handle_widgets
            )
        ):
            if self.begin_persistent_title_preview_drag(event, watched):
                event.accept()
                return True

        if (
            getattr(self, "persistent_title_dragging", False)
            and event.type() == QEvent.Type.MouseMove
        ):
            self.update_persistent_title_preview_drag(event)
            event.accept()
            return True

        if (
            getattr(self, "persistent_title_dragging", False)
            and event.type() == QEvent.Type.MouseButtonRelease
        ):
            self.finish_persistent_title_preview_drag()
            event.accept()
            return True

        emoji_handle_widgets = [
            handle
            for handles in getattr(self, "emoji_resize_handles", [])
            for handle in handles.values()
        ]

        if (
            event.type() == QEvent.Type.Enter
            and (
                watched in getattr(self, "emoji_preview_labels", [])
                or watched in emoji_handle_widgets
            )
        ):
            hover_index = None
            for index, label in enumerate(
                getattr(self, "emoji_preview_labels", [])
            ):
                if watched is label:
                    hover_index = index
                    break
            if hover_index is None:
                for index, handles in enumerate(
                    getattr(self, "emoji_resize_handles", [])
                ):
                    if watched in handles.values():
                        hover_index = index
                        break
            if hover_index is not None:
                self.set_emoji_resize_hover(hover_index)
        elif (
            event.type() == QEvent.Type.Leave
            and (
                watched in getattr(self, "emoji_preview_labels", [])
                or watched in emoji_handle_widgets
            )
            and not getattr(self, "emoji_resize_dragging", False)
        ):
            self.set_emoji_resize_hover(None)
        elif (
            event.type() == QEvent.Type.MouseMove
            and watched in preview_surface_widgets
            and not getattr(self, "emoji_preview_dragging", False)
            and not getattr(self, "emoji_resize_dragging", False)
        ):
            hover_slot = None
            try:
                point = self.preview_event_point(event, watched)
                for index, label in enumerate(
                    getattr(self, "emoji_preview_labels", [])
                ):
                    if label.isVisible() and label.geometry().adjusted(
                        -8, -8, 8, 8
                    ).contains(point):
                        hover_slot = index
                        break
            except Exception:
                hover_slot = None
            self.set_emoji_resize_hover(hover_slot)

        if (
            event.type() == QEvent.Type.MouseButtonPress
            and event.button() == Qt.MouseButton.LeftButton
            and hasattr(self, "emoji_resize_handles")
        ):
            if self.begin_emoji_resize_drag(event, watched):
                event.accept()
                return True

        if (
            getattr(self, "emoji_resize_dragging", False)
            and event.type() == QEvent.Type.MouseMove
        ):
            self.update_emoji_resize_drag(event)
            event.accept()
            return True

        if (
            getattr(self, "emoji_resize_dragging", False)
            and event.type() == QEvent.Type.MouseButtonRelease
        ):
            self.finish_emoji_resize_drag()
            event.accept()
            return True

        if (
            event.type() == QEvent.Type.MouseButtonPress
            and event.button() == Qt.MouseButton.LeftButton
            and (
                watched in preview_surface_widgets
                or watched in getattr(self, "emoji_preview_labels", [])
            )
        ):
            if self.begin_emoji_preview_drag(event, watched):
                event.accept()
                return True

        if (
            getattr(self, "emoji_preview_dragging", False)
            and event.type() == QEvent.Type.MouseMove
        ):
            self.update_emoji_preview_drag(event)
            event.accept()
            return True

        if (
            getattr(self, "emoji_preview_dragging", False)
            and event.type() == QEvent.Type.MouseButtonRelease
        ):
            self.finish_emoji_preview_drag()
            event.accept()
            return True

        if (
            event.type() == QEvent.Type.MouseButtonDblClick
            and event.button() == Qt.MouseButton.LeftButton
        ):
            for slot_index, label in enumerate(
                getattr(self, "emoji_preview_labels", [])
            ):
                if not label.isVisible():
                    continue
                hit = watched is label or (
                    watched in preview_surface_widgets
                    and self._point_in_widget(label, event, watched)
                )
                if hit:
                    self.open_emoji_picker(slot_index)
                    event.accept()
                    return True

        if (
            event.type() == QEvent.Type.MouseButtonDblClick
            and event.button() == Qt.MouseButton.LeftButton
        ):
            dbl_click_caption_label = getattr(self, "caption_preview_label", None)
            if (
                dbl_click_caption_label is not None
                and dbl_click_caption_label.isVisible()
                and (
                    watched is dbl_click_caption_label
                    or (
                        watched in preview_surface_widgets
                        and self._point_in_widget(dbl_click_caption_label, event, watched)
                    )
                )
            ):
                self.open_caption_corrector(self.player.position())
                event.accept()
                return True

        caption_handle_widgets = list(
            getattr(self, "caption_resize_handles", {}).values()
        )
        caption_label = getattr(self, "caption_preview_label", None)

        if (
            event.type() == QEvent.Type.Enter
            and (watched is caption_label or watched in caption_handle_widgets)
        ):
            self.set_caption_resize_hover(True)
        elif (
            event.type() == QEvent.Type.Leave
            and (watched is caption_label or watched in caption_handle_widgets)
            and not getattr(self, "caption_resize_dragging", False)
        ):
            self.set_caption_resize_hover(False)
        elif (
            event.type() == QEvent.Type.MouseMove
            and watched in preview_surface_widgets
            and caption_label is not None
            and caption_label.isVisible()
            and not getattr(self, "caption_preview_dragging", False)
            and not getattr(self, "caption_resize_dragging", False)
        ):
            try:
                hovering = caption_label.geometry().adjusted(
                    -8, -8, 8, 8
                ).contains(self.preview_event_point(event, watched))
            except Exception:
                hovering = False
            self.set_caption_resize_hover(hovering)

        if (
            event.type() == QEvent.Type.MouseButtonPress
            and event.button() == Qt.MouseButton.LeftButton
            and hasattr(self, "caption_resize_handles")
        ):
            if self.begin_caption_resize_drag(event, watched):
                event.accept()
                return True

        if (
            getattr(self, "caption_resize_dragging", False)
            and event.type() == QEvent.Type.MouseMove
        ):
            self.update_caption_resize_drag(event)
            event.accept()
            return True

        if (
            getattr(self, "caption_resize_dragging", False)
            and event.type() == QEvent.Type.MouseButtonRelease
        ):
            self.finish_caption_resize_drag()
            event.accept()
            return True

        if (
            not getattr(self, "emoji_preview_dragging", False)
            and event.type() == QEvent.Type.MouseButtonPress
            and event.button() == Qt.MouseButton.LeftButton
            and (
                watched in preview_surface_widgets
                or watched is getattr(self, "caption_preview_label", None)
            )
        ):
            if self.begin_caption_preview_drag(event, watched):
                event.accept()
                return True

        if (
            getattr(self, "caption_preview_dragging", False)
            and event.type() == QEvent.Type.MouseMove
        ):
            self.update_caption_preview_drag(event)
            event.accept()
            return True

        if (
            getattr(self, "caption_preview_dragging", False)
            and event.type() == QEvent.Type.MouseButtonRelease
        ):
            self.finish_caption_preview_drag()
            event.accept()
            return True

        if (
            event.type() == QEvent.Type.MouseButtonPress
            and event.button() == Qt.MouseButton.RightButton
        ):
            for slot_index, label in enumerate(
                getattr(self, "emoji_preview_labels", [])
            ):
                if not label.isVisible():
                    continue
                if watched is label or (
                    watched in preview_surface_widgets
                    and self._point_in_widget(label, event, watched)
                ):
                    if self.reset_emoji_preview_position(slot_index):
                        event.accept()
                        return True
                    break

            caption_label = getattr(self, "caption_preview_label", None)
            if caption_label is not None and caption_label.isVisible():
                if watched is caption_label or (
                    watched in preview_surface_widgets
                    and self._point_in_widget(caption_label, event, watched)
                ):
                    self.reset_caption_position()
                    event.accept()
                    return True

        if (
            watched in preview_surface_widgets
            and event.type() == QEvent.Type.Resize
        ):
            QTimer.singleShot(
                0,
                lambda: self.update_emoji_preview_overlay(
                    self.player.position()
                ),
            )
            QTimer.singleShot(
                0,
                lambda: self.update_caption_preview_overlay(
                    self.player.position()
                ),
            )
            QTimer.singleShot(
                0,
                self.update_persistent_title_preview,
            )

        if (
            event.type()
            == QEvent.Type.KeyPress
            and self.handle_editor_shortcut(
                event,
                watched,
            )
        ):
            return True

        return super().eventFilter(
            watched,
            event,
        )

    def text_editor_has_focus(
        self,
        source_widget=None,
    ) -> bool:

        candidates = [
            source_widget,
            QApplication.focusWidget(),
        ]

        for widget in candidates:
            while widget is not None:
                if isinstance(
                    widget,
                    (
                        QLineEdit,
                        QPlainTextEdit,
                        QTextEdit,
                    ),
                ):
                    if hasattr(
                        widget,
                        "isReadOnly",
                    ) and widget.isReadOnly():
                        return False
                    return True

                if not hasattr(
                    widget,
                    "parentWidget",
                ):
                    break

                widget = widget.parentWidget()

        return False

    def handle_editor_shortcut(
        self,
        event,
        source_widget=None,
    ) -> bool:

        if self.text_editor_has_focus(
            source_widget
        ):
            return False

        key = event.key()
        modifiers = event.modifiers()

        if (
            QApplication.activeModalWidget() is None
            and key == Qt.Key.Key_Backspace
            and modifiers == Qt.KeyboardModifier.NoModifier
        ):
            if self.selected_sfx_clip() is not None:
                self.delete_selected_sfx_clip()
                event.accept()
                return True

        if (
            key == Qt.Key.Key_Space
            and modifiers == Qt.KeyboardModifier.NoModifier
        ):
            if not event.isAutoRepeat():
                self.toggle_playback()
            event.accept()
            return True

        if (
            key == Qt.Key.Key_F
            and modifiers == Qt.KeyboardModifier.NoModifier
        ):
            self.fit_timeline_selection()
            event.accept()
            return True

        if (
            key == Qt.Key.Key_0
            and modifiers
            & Qt.KeyboardModifier.ControlModifier
        ):
            self.fit_timeline_source()
            event.accept()
            return True

        return False

    def resizeEvent(self, event):
        super().resizeEvent(event)
        layout.fit(self)

    def dragEnterEvent(self, event):
        self.drop_zone.dragEnterEvent(event)

    def dropEvent(self, event):
        self.drop_zone.dropEvent(event)

    def closeEvent(
        self,
        event,
    ):

        if self.color_window is not None:
            self.color_window.close()
        if self.post_window is not None:
            self.post_window.close()
        self.shutdown_batch_clips()
        self.stop_background_jobs()
        self.thumbnails.stop()
        self.save_project_now()
        self.player.pause()
        self.stop_standard_pitch_preview()
        self.scrub_audio.shutdown()
        self.sfx_preview.shutdown()
        post_words.closing.set()
        narrator_server.stop_if_started()
        ollama_server.stop_if_started()
        self.post_writer.finish()
        self.youtube.close()
        self.settings.setValue(WINDOW, self.saveGeometry())
        super().closeEvent(
            event
        )


def main() -> int:

    diagnostics.install()

    arguments = list(sys.argv)
    if sys.platform == "win32" and "QT_QPA_PLATFORM" not in os.environ:
        # Windows' own letters get orange and blue edges on solid buttons.
        arguments += ["-platform", "windows:fontengine=freetype"]
        # Its own name, or the taskbar shows Python's icon.
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("ShortsFactory")
    app = QApplication(arguments)
    app.setWindowIcon(QIcon(str(ROOT / "assets" / "app_icon.ico")))

    window = ShortsFactoryWindow()

    geometry = window.settings.value(WINDOW)
    if geometry and window.restoreGeometry(geometry):
        window.show()
    else:
        window.showMaximized()
    QTimer.singleShot(0, window.reopen_last_session)

    return app.exec()


if __name__ == "__main__":
    raise SystemExit(
        main()
    )
