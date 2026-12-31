"""
ReliabilityMixin: noticing failures the app used to ignore -- a background job
that never started, an error inside a handler, and Windows taking the sound
device away (a headset that sleeps, unplugs or reconnects).
"""

from __future__ import annotations

import time

from PySide6.QtCore import QProcess, QTimer
from PySide6.QtMultimedia import QAudioOutput, QMediaDevices, QMediaPlayer

import batch_launcher

from ..diagnostics import LOG_PATH, diagnostics, log

FAILED_TO_START_EXIT_CODE = -1
AUDIO_RETRY_SECONDS = 3.0
AUDIO_RETRY_LIMIT = 5
AUDIO_CALM_SECONDS = 30.0


class ReliabilityMixin:

    def init_reliability(self):
        self._watch_background_jobs()
        self._audio_attempts = 0
        self._last_audio_recovery = 0.0
        self._audio_recovery_timer = QTimer(self)
        self._audio_recovery_timer.setSingleShot(True)
        self._audio_recovery_timer.timeout.connect(self.recover_audio_output)
        self.media_devices = QMediaDevices(self)
        self.media_devices.audioOutputsChanged.connect(self.audio_devices_changed)
        diagnostics.audio_device_lost.connect(self.audio_device_lost)
        diagnostics.error_reported.connect(self.report_unexpected_error)

    # ------------------------------------------------ background jobs

    def _watch_background_jobs(self):
        """Qt never emits finished() for a program that could not start, which
        left the button on "Rendering..." for good. Treat it as a failed run."""
        for process, finished, label in (
            (self.render_process, self.render_finished, "The render"),
            (self.analysis_process, self.analysis_finished, "Find Best Clips"),
            (self.transcript_preload_process, self.transcript_preload_finished, "Transcription"),
            (self.emoji_preview_process, self.emoji_preview_plan_finished, "The emoji preview"),
            (self.reframe_process, self.reframe_finished, "Framing"),
            (self.music_process, self.music_finished, "The music mix"),
            (self.sfx_process, self.sfx_finished, "Generate SFX"),
            (self.emoji_generate_process, self.emoji_generate_finished, "Generate Emoji"),
        ):
            process.errorOccurred.connect(
                lambda error, p=process, f=finished, name=label: self._job_error(p, f, name, error)
            )

    def stop_background_jobs(self):
        """For closing. Qt only stops the program it started, so the FFmpeg that
        one started would go on making a video nobody is waiting for."""
        for process in (
            self.render_process, self.analysis_process, self.transcript_preload_process,
            self.emoji_preview_process, self.reframe_process, self.music_process,
            self.sfx_process, self.emoji_generate_process,
        ):
            if process.state() == QProcess.ProcessState.NotRunning:
                continue
            process.blockSignals(True)  # or stopping it starts the next step
            if not batch_launcher.kill_process_tree(int(process.processId())):
                process.kill()
            process.waitForFinished(3000)

    def _job_error(self, process, finished, label: str, error):
        if error != QProcess.ProcessError.FailedToStart:
            return
        message = f"{label} could not start: {process.errorString()}"
        log.error(message)
        self.render_log.append(f"ERROR: {message}")
        finished(FAILED_TO_START_EXIT_CODE, QProcess.ExitStatus.CrashExit)

    def report_unexpected_error(self, summary: str):
        self.render_log.append(
            f"ERROR: Something went wrong ({summary}). Your edits are saved. "
            f"Details are in {LOG_PATH}"
        )

    # --------------------------------------------------- sound output

    def audio_devices_changed(self):
        self._audio_attempts = 0
        self._audio_recovery_timer.start(400)

    def audio_device_lost(self):
        now = time.monotonic()
        if now - self._last_audio_recovery > AUDIO_CALM_SECONDS:
            self._audio_attempts = 0
        if self._audio_recovery_timer.isActive() or self._audio_attempts >= AUDIO_RETRY_LIMIT:
            return
        wait = max(0.2, AUDIO_RETRY_SECONDS - (now - self._last_audio_recovery))
        self._audio_recovery_timer.start(int(wait * 1000))

    def recover_audio_output(self):
        """Reopen sound on whatever Windows now calls the default device."""
        self._last_audio_recovery = time.monotonic()
        self._audio_attempts += 1
        device = QMediaDevices.defaultAudioOutput()
        if device.isNull():
            self.render_log.append("Sound: Windows has no sound output right now.")
            return
        for player, attribute in (
            (self.player, "audio_output"),
            (self.music_preview_player, "music_preview_audio"),
        ):
            old = getattr(self, attribute)
            new = QAudioOutput(device)
            new.setVolume(old.volume())
            new.setMuted(old.isMuted())
            # Qt drops the new output (silence) if it replaces an old one directly.
            player.setAudioOutput(None)
            player.setAudioOutput(new)
            setattr(self, attribute, new)
            old.deleteLater()
        self.sfx_preview.stop()  # reopens on the new device by itself
        self.scrub_audio.release()
        if self.player.playbackState() == QMediaPlayer.PlaybackState.PlayingState:
            self.stop_standard_pitch_preview()
            self.schedule_standard_pitch_preview_restart()
        log.info("Sound reopened on %s (attempt %d)", device.description(), self._audio_attempts)
        if self._audio_attempts == AUDIO_RETRY_LIMIT:
            self.render_log.append(
                f"Sound: Windows keeps refusing {device.description()}. "
                "Try reconnecting it or choosing another output in Windows."
            )
