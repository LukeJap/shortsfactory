"""Who narrates the Recap, how fast, and each recorded part."""

from __future__ import annotations

from PySide6.QtWidgets import QComboBox, QListWidget, QWidget

from recap_media.render import NARRATION_PITCH_SEMITONES_RANGE

from .common import NumberSlider, Slider, button, column, label, line, page, row, setting


def _times(value: float) -> str:
    return f"{value:.2f}x"


def _semitones(value: float) -> str:
    return f"{value:+.1f}" if value else "0"


def build(win) -> QWidget:
    win.recap_voice_combo = QComboBox()
    win.recap_voice_combo.addItem(win.recap_voice)
    # Small windows shrink the list of voices, not the buttons beside it.
    win.recap_voice_combo.setMinimumWidth(64)
    win.recap_voice_combo.currentTextChanged.connect(win.recap_voice_changed)
    win.recap_voice_preview_button = button(
        "Listen", "Link", win.preview_recap_voice, "Hear this voice say one line."
    )
    win.recap_refresh_voices_button = button(
        "Refresh", "Link", win.refresh_recap_voices, "Ask the voice server which voices it has."
    )
    voice = QWidget()
    voice.setLayout(
        row(
            win.recap_voice_combo, win.recap_voice_preview_button, win.recap_refresh_voices_button,
            spacing=14,
        )
    )
    voice.layout().setStretch(0, 1)

    low, high = NARRATION_PITCH_SEMITONES_RANGE
    win.recap_speed_slider = NumberSlider(1.0, 2.0, win.recap_speed, 0.05, _times)
    win.recap_speed_slider.valueChanged.connect(win.recap_speed_changed)
    win.recap_narration_speed_spinbox = NumberSlider(
        0.8, 1.2, win.recap_narration_speed, 0.01, _times
    )
    win.recap_narration_speed_spinbox.valueChanged.connect(win.recap_narration_speed_changed)
    win.recap_narration_pitch_spinbox = NumberSlider(
        low, high, win.recap_narration_pitch_semitones, 0.1, _semitones
    )
    win.recap_narration_pitch_spinbox.valueChanged.connect(win.recap_narration_pitch_changed)
    win.recap_source_pitch_spinbox = NumberSlider(
        low, high, win.recap_source_pitch_semitones, 0.1, _semitones
    )
    win.recap_source_pitch_spinbox.valueChanged.connect(win.recap_source_pitch_changed)

    win.recap_voiceover_list = QListWidget()
    win.recap_voiceover_list.setMinimumHeight(190)
    win.recap_voiceover_list.currentRowChanged.connect(win.update_recap_voiceover_context)
    win.generate_recap_voiceover_button = button(
        "Record what changed", "", win.generate_recap_voiceover,
        "Records the narrator again for parts whose words, voice or speed changed.",
    )
    win.generate_recap_voiceover_button.setEnabled(False)
    win.recap_voiceover_volume_slider = Slider(0, 100, 100)
    win.recap_voiceover_volume_slider.setEnabled(False)
    win.recap_voiceover_volume_slider.valueChanged.connect(win.recap_voiceover_volume_changed)
    win.recap_voiceover_toggle_button = button("Mute", "Link", win.toggle_selected_recap_voiceover_clip)
    win.recap_voiceover_regenerate_button = button(
        "Record again", "Link", win.regenerate_selected_recap_voiceover_clip
    )
    win.recap_voiceover_delete_button = button(
        "Delete", "Remove", win.delete_selected_recap_voiceover_clip
    )
    for control in (
        win.recap_voiceover_toggle_button,
        win.recap_voiceover_regenerate_button,
        win.recap_voiceover_delete_button,
    ):
        control.setEnabled(False)

    scroll, body = page()
    body.addWidget(setting("Narrator", "", voice))
    body.addWidget(setting("Speed", "The whole recap", win.recap_speed_slider))
    body.addWidget(setting("Narrator speed", "", win.recap_narration_speed_spinbox))
    body.addWidget(setting("Narrator pitch", "", win.recap_narration_pitch_spinbox))
    body.addWidget(setting("Episode pitch", "", win.recap_source_pitch_spinbox))
    body.addWidget(line())
    win.recap_parts_note = label(
        "The narrator's parts show up here when you press Edit.", "Soft", wrap=True
    )
    body.addLayout(row(label("Narrator parts", "Strong"), None, win.generate_recap_voiceover_button))
    body.addWidget(win.recap_parts_note)
    win.recap_parts = QWidget()
    win.recap_parts.setLayout(
        column(
            win.recap_voiceover_list,
            setting("Part volume", "", win.recap_voiceover_volume_slider),
            row(
                None, win.recap_voiceover_toggle_button, win.recap_voiceover_regenerate_button,
                win.recap_voiceover_delete_button, spacing=18,
            ),
            spacing=14,
        )
    )
    win.recap_parts.setVisible(False)
    body.addWidget(win.recap_parts)
    body.addStretch(1)
    return scroll
