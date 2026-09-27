"""Opt-in playback audio diagnostics. Set SF_AUDIO_DEBUG=1 before launching."""

from __future__ import annotations

import gc
import os
import time

ENABLED = os.environ.get("SF_AUDIO_DEBUG", "") not in ("", "0")
_T0 = time.monotonic()


def log(message: str) -> None:
    if ENABLED:
        print(f"[audio {time.monotonic() - _T0:8.2f}s] {message}", flush=True)


def _live(cls):
    try:
        import shiboken6

        gc.collect()
        return [
            o for o in gc.get_objects()
            if isinstance(o, cls) and shiboken6.isValid(o)
        ]
    except Exception:
        return []


def dump(window, label: str) -> None:
    if not ENABLED:
        return
    from PySide6.QtMultimedia import QAudioOutput, QAudioSink, QMediaPlayer

    players = _live(QMediaPlayer)
    outputs = _live(QAudioOutput)
    sinks = _live(QAudioSink)
    log(f"=== {label}: players={len(players)} outputs={len(outputs)} sinks={len(sinks)}")
    names = {
        id(getattr(window, attr, None)): attr
        for attr in ("player", "sfx_preview_player", "music_preview_player")
    }
    for player in players:
        try:
            output = player.audioOutput()
            out_desc = (
                f"out#{id(output) & 0xFFFF:04x} muted={output.isMuted()} vol={output.volume():.2f}"
                if output is not None
                else "out=None"
            )
            log(
                f"  {names.get(id(player), '?'):20s} #{id(player) & 0xFFFF:04x} "
                f"state={player.playbackState().name} status={player.mediaStatus().name} "
                f"pos={player.position()} rate={player.playbackRate():.2f} {out_desc} "
                f"src={player.source().fileName() or '-'}"
            )
        except Exception as exc:
            log(f"  player inspect failed: {exc!r}")
    preview = getattr(window, "standard_pitch_preview", None)
    if preview is not None:
        log(
            f"  pitch stream: -ss={preview.last_start_ms}ms "
            f"ffmpeg={preview._process.state().name} sink={'yes' if preview._sink is not None else 'no'}"
        )
    log(
        f"  pitch_preview_active={preview is not None and preview._sink is not None} "
        f"recap_mode={getattr(window, 'recap_mode', '?')} "
        f"native_muted_expected={window.standard_pitch_preview_enabled()} "
        f"paused_seek_refresh_pending={getattr(window, 'paused_seek_refresh_pending', '?')}"
    )
