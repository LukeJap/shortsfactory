"""Sound effects, music and pitch."""

from __future__ import annotations

from PySide6.QtWidgets import QWidget

from standard_audio_pitch import format_standard_audio_pitch

from .common import ElidedLabel, Slider, Switch, button, label, line, page, row, setting


def _holder(*widgets) -> QWidget:
    holder = QWidget()
    holder.setLayout(row(*widgets, spacing=14))
    return holder


def build(win) -> QWidget:
    win.sfx_switch = Switch(checked=win.sfx_mode != "OFF")
    win.sfx_switch.toggled.connect(lambda on: win.sfx_mode_changed("AUTO" if on else "OFF"))
    win.generate_sfx_button = button(
        "Add sound effects", "", win.generate_sfx,
        "Picks sounds for this clip and puts them on the timeline, where you can change them.",
    )
    win.generate_sfx_button.setEnabled(False)
    win.open_sfx_folder_button = button(
        "Open the folder", "Link", win.open_sfx_folder,
        "Opens the folder of sounds. Add your own with names like whoosh, impact, pop or money.",
    )

    win.music_label = ElidedLabel("No music")
    win.music_button = button("Add music", "", win.choose_music, "MP3, WAV, M4A, AAC, FLAC or OGG.")
    win.clear_music_button = button("Remove", "Remove", win.clear_music)
    win.clear_music_button.setVisible(False)
    win.music_volume_slider = Slider(0, 50, win.music_volume)
    win.music_volume_slider.valueChanged.connect(win.music_volume_changed)
    win.music_volume_label = label(f"{win.music_volume}%")

    win.standard_audio_pitch_slider = Slider(
        -40, 40, round(win.standard_audio_pitch_semitones * 10)
    )
    win.standard_audio_pitch_slider.valueChanged.connect(win.standard_audio_pitch_changed)
    win.standard_audio_pitch_label = label(
        format_standard_audio_pitch(win.standard_audio_pitch_semitones)
    )
    win.audio_pitch_setting = setting(
        "Pitch", "Of the episode's own sound", win.standard_audio_pitch_slider,
        win.standard_audio_pitch_label,
    )

    song = _holder(win.music_label, win.clear_music_button, win.music_button)
    song.layout().setStretch(0, 1)  # a long song name gets the room, not the button

    scroll, body = page()
    body.addWidget(
        setting(
            "Sound effects", "Used in the finished video",
            _holder(win.sfx_switch, None, win.generate_sfx_button),
        )
    )
    body.addWidget(line())
    body.addWidget(
        setting("Music", "Plays under everything", song)
    )
    body.addWidget(setting("Music volume", "", win.music_volume_slider, win.music_volume_label))
    body.addWidget(line())
    body.addWidget(win.audio_pitch_setting)
    body.addWidget(line())
    body.addWidget(
        setting("Your own sounds", "Put files here to use them",
                _holder(None, win.open_sfx_folder_button))
    )
    body.addStretch(1)
    return scroll
