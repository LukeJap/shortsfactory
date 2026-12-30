"""Sound effects in the editor preview.

Effects are decoded once by ffmpeg, kept in memory and mixed into a single audio
stream, so overlapping effects are all heard and replays start at once.

Deliberately not QMediaPlayer: giving a player a new source while it is still
loading the last one locks up the whole window (Qt 6.11), and nudging an
effect's volume or playing two close together did exactly that.
"""

from __future__ import annotations

import time
from collections import OrderedDict
from pathlib import Path

import numpy as np
from PySide6.QtCore import QProcess, QTimer
from PySide6.QtMultimedia import QAudioFormat, QAudioSink

from standard_video_speed import build_standard_audio_tempo_filter

RATE = 48_000
FRAME_BYTES = 4  # two 16-bit channels
BUFFER_MS = 80
CACHE_LIMIT = 40
# An effect that took longer than this to load would only be heard out of place.
TOO_LATE_SECONDS = 0.6


class _Sound:
    """One file at one speed, playable as soon as it is decoded."""

    def __init__(self, path: Path, rate: float, parent, on_ready):
        self.samples: np.ndarray | None = None
        self._on_ready = on_ready
        self._process = QProcess(parent)
        self._process.finished.connect(self._finished)
        self._process.errorOccurred.connect(self._failed)
        tempo = build_standard_audio_tempo_filter(rate)
        self._process.start(
            "ffmpeg",
            ["-nostdin", "-loglevel", "error", "-i", str(path), "-map", "0:a:0", "-vn",
             *(["-af", tempo] if tempo else []),
             "-ac", "2", "-ar", str(RATE), "-f", "s16le", "pipe:1"],
        )

    def _finished(self, *_args):
        data = self._process.readAllStandardOutput().data()
        data = data[: len(data) - len(data) % FRAME_BYTES]
        self.samples = np.frombuffer(data, dtype="<i2").reshape(-1, 2).astype(np.float32)
        self._process.deleteLater()
        self._on_ready(self)

    def _failed(self, error):
        if error == QProcess.ProcessError.FailedToStart:
            self.samples = np.zeros((0, 2), dtype=np.float32)

    def cancel(self):
        if self.samples is None and self._process.state() != QProcess.ProcessState.NotRunning:
            self._process.finished.disconnect(self._finished)
            self._process.kill()
            self._process.waitForFinished(200)


class SfxPreview:
    def __init__(self, parent):
        self._parent = parent
        self._master = 1.0
        self._sounds: OrderedDict[tuple[str, float], _Sound] = OrderedDict()
        self._waiting: list[tuple[_Sound, float, dict]] = []
        self._voices: list[dict] = []
        self._sink: QAudioSink | None = None
        self._device = None
        self._timer = QTimer(parent)
        self._timer.setInterval(10)
        self._timer.timeout.connect(self._pump)
        self._idle = QTimer(parent)
        self._idle.setSingleShot(True)
        self._idle.setInterval(1000)
        self._idle.timeout.connect(self._close_sink)

    # ------------------------------------------------------- use

    def prepare(self, path: Path, rate: float = 1.0) -> _Sound:
        """Decode ahead of time, so the effect starts on its mark."""
        key = (str(path), round(float(rate), 3))
        sound = self._sounds.get(key)
        if sound is None:
            sound = self._sounds[key] = _Sound(path, rate, self._parent, self._sound_ready)
            while len(self._sounds) > CACHE_LIMIT:
                self._sounds.popitem(last=False)[1].cancel()
        self._sounds.move_to_end(key)
        return sound

    def play(
        self,
        path: Path,
        *,
        gain: float = 1.0,
        trim_in_ms: int = 0,
        duration_ms: int | None = None,
        rate: float = 1.0,
    ) -> None:
        """``rate`` matches the final video, where effects speed up with it."""
        sound = self.prepare(path, rate)
        first = round(max(0, trim_in_ms) * RATE / 1000 / rate)
        length = None if duration_ms is None else round(duration_ms * RATE / 1000 / rate)
        voice = {"gain": max(0.0, float(gain)), "at": first,
                 "end": None if length is None else first + length}
        if sound.samples is None:
            self._waiting.append((sound, time.monotonic(), voice))
        else:
            self._start(sound, voice)

    def stop(self) -> None:
        self._waiting.clear()
        self._voices.clear()
        self._timer.stop()
        self._close_sink()

    def shutdown(self) -> None:
        self.stop()
        for sound in self._sounds.values():
            sound.cancel()
        self._sounds.clear()

    def set_master_volume(self, volume: float) -> None:
        self._master = max(0.0, min(1.0, float(volume)))

    def active_count(self) -> int:
        return len(self._voices)

    # -------------------------------------------------- internals

    def _sound_ready(self, sound: _Sound) -> None:
        ready = [item for item in self._waiting if item[0] is sound]
        self._waiting = [item for item in self._waiting if item[0] is not sound]
        for _sound, asked, voice in ready:
            late = time.monotonic() - asked
            if late <= TOO_LATE_SECONDS:
                # Join it where it would be by now, not from its beginning.
                self._start(sound, {**voice, "at": voice["at"] + round(late * RATE)})

    def _start(self, sound: _Sound, voice: dict) -> None:
        end = len(sound.samples) if voice["end"] is None else min(voice["end"], len(sound.samples))
        if voice["at"] >= end:
            return
        self._voices.append({**voice, "end": end, "samples": sound.samples})
        self._idle.stop()
        if self._sink is None:
            audio_format = QAudioFormat()
            audio_format.setSampleRate(RATE)
            audio_format.setChannelCount(2)
            audio_format.setSampleFormat(QAudioFormat.SampleFormat.Int16)
            self._sink = QAudioSink(audio_format)
            self._sink.setBufferSize(BUFFER_MS * RATE // 1000 * FRAME_BYTES)
            self._device = self._sink.start()
        self._timer.start()
        self._pump()

    def mix(self, frames: int) -> np.ndarray:
        """The next ``frames`` of every playing effect added together."""
        mixed = np.zeros((frames, 2), dtype=np.float32)
        for voice in self._voices:
            chunk = voice["samples"][voice["at"] : min(voice["end"], voice["at"] + frames)]
            mixed[: len(chunk)] += chunk * voice["gain"]
            voice["at"] += len(chunk)
        self._voices = [voice for voice in self._voices if voice["at"] < voice["end"]]
        return np.clip(mixed * self._master, -32768, 32767)

    def _pump(self) -> None:
        if self._sink is None or self._device is None:
            self.stop()  # no sound device: nothing to keep a queue for
            return
        frames = self._sink.bytesFree() // FRAME_BYTES
        if frames > 0 and self._voices:
            self._device.write(self.mix(frames).astype("<i2").tobytes())
        if not self._voices:
            self._timer.stop()
            self._idle.start()

    def _close_sink(self) -> None:
        self._idle.stop()
        if self._sink is not None:
            self._sink.stop()
            self._sink.deleteLater()
        self._sink = self._device = None
