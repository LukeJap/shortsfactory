"""Short bursts of the clip's own sound while the playhead is dragged.

The episode's sound is decoded once in the background after it opens, and every
burst is a slice of it: a drag can cross minutes in a second, far faster than
sound could be decoded on demand. (About 3 MB a minute; an 11-minute episode
takes about five seconds.)
"""

from __future__ import annotations

import time
from pathlib import Path

import numpy as np
from PySide6.QtCore import QProcess, QTimer
from PySide6.QtMultimedia import QAudioFormat, QAudioSink

RATE = 24_000
BYTES_PER_MS = RATE * 2 // 1000
# Very long sources keep only this much, around the playhead.
WINDOW_MS = 45 * 60_000
WINDOW_BEFORE_MS = 20 * 60_000
RESTART_SECONDS = 1.0
BURST_MS = 90
FADE_SAMPLES = RATE * 6 // 1000


class ScrubAudio:
    def __init__(self, parent):
        self._process = QProcess(parent)
        self._process.readyReadStandardOutput.connect(self._read)
        self._source: Path | None = None
        self._window_start_ms = 0
        self._decode_started = 0.0
        self._samples = bytearray()
        self.bursts_played = 0
        self._waiting: tuple[int, float] | None = None
        self._sink: QAudioSink | None = None
        self._device = None
        self._idle = QTimer(parent)
        self._idle.setSingleShot(True)
        self._idle.setInterval(400)
        self._idle.timeout.connect(self.release)

    def prepare(self, source: Path, position_ms: int = 0) -> None:
        """Have the sound around this position ready, decoding it if needed."""
        inside = (
            source == self._source
            and self._window_start_ms <= position_ms
            and position_ms + BURST_MS <= self._window_start_ms + WINDOW_MS
        )
        recent = time.monotonic() - self._decode_started < RESTART_SECONDS
        if not inside and not (source == self._source and recent):
            self._decode(source, position_ms)

    def play_at(self, source: Path, position_ms: int, volume: float) -> None:
        position_ms = max(0, int(position_ms))
        self.prepare(source, position_ms)
        self._waiting = (position_ms, volume)
        self._play_waiting()

    def release(self) -> None:
        """The drag ended: stop sound now, keep the decoded minute for the next."""
        self._idle.stop()
        self._waiting = None
        if self._sink is not None:
            self._sink.stop()
            self._sink.deleteLater()
        self._sink = self._device = None

    def shutdown(self) -> None:
        self.release()
        self._stop_decoding()
        self._source = None
        self._samples.clear()

    def _stop_decoding(self) -> None:
        if self._process.state() != QProcess.ProcessState.NotRunning:
            self._process.kill()
            self._process.waitForFinished(200)
        self._process.readAllStandardOutput()

    def _decode(self, source: Path, position_ms: int) -> None:
        self._stop_decoding()
        self._samples.clear()
        self._source = source
        self._decode_started = time.monotonic()
        self._window_start_ms = (
            0 if position_ms < WINDOW_MS - WINDOW_BEFORE_MS else position_ms - WINDOW_BEFORE_MS
        )
        self._process.start(
            "ffmpeg",
            ["-nostdin", "-loglevel", "error", "-ss", f"{self._window_start_ms / 1000:.3f}",
             "-t", f"{WINDOW_MS / 1000:.3f}", "-i", str(source), "-map", "0:a:0?", "-vn",
             "-ac", "1", "-ar", str(RATE), "-f", "s16le", "pipe:1"],
        )

    def _read(self) -> None:
        self._samples.extend(self._process.readAllStandardOutput().data())
        self._play_waiting()

    def burst(self, position_ms: int) -> bytes:
        """The samples for one burst, faded at both ends so it does not click."""
        first = (position_ms - self._window_start_ms) * BYTES_PER_MS
        if first < 0:
            return b""
        data = bytes(self._samples[first : first + BURST_MS * BYTES_PER_MS])
        if len(data) < BURST_MS * BYTES_PER_MS:
            return b""
        samples = np.frombuffer(data, dtype="<i2").astype(np.float32)
        fade = np.linspace(0.0, 1.0, FADE_SAMPLES, dtype=np.float32)
        samples[:FADE_SAMPLES] *= fade
        samples[-FADE_SAMPLES:] *= fade[::-1]
        return samples.astype("<i2").tobytes()

    def _play_waiting(self) -> None:
        if self._waiting is None:
            return
        position_ms, volume = self._waiting
        data = self.burst(position_ms)
        if not data:
            return  # still decoding; tried again as more arrives
        self._waiting = None
        if self._sink is None:
            audio_format = QAudioFormat()
            audio_format.setSampleRate(RATE)
            audio_format.setChannelCount(1)
            audio_format.setSampleFormat(QAudioFormat.SampleFormat.Int16)
            self._sink = QAudioSink(audio_format)
            self._sink.setBufferSize(BURST_MS * 2 * BYTES_PER_MS)
            self._device = self._sink.start()
        self._sink.setVolume(max(0.0, min(1.0, volume)))
        self._idle.start()
        # A full buffer means the mouse is ahead of the sound: drop this one.
        if self._device is not None and self._sink.bytesFree() >= len(data):
            self._device.write(data)
            self.bursts_played += 1
