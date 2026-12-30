"""How tight, how fast, how much movement and how strong the color is."""

from __future__ import annotations

from PySide6.QtWidgets import QWidget

from standard_video_speed import format_standard_video_speed

from .common import Slider, label, page, setting


def build(win) -> QWidget:
    win.auto_cut_aggression_slider = Slider(0, 100, win.auto_cut_aggression)
    win.auto_cut_aggression_slider.valueChanged.connect(win.auto_cut_aggression_changed)
    win.auto_cut_aggression_label = label(str(win.auto_cut_aggression))

    win.standard_video_speed_slider = Slider(50, 200, round(win.standard_video_speed * 100))
    win.standard_video_speed_slider.setSingleStep(5)
    win.standard_video_speed_slider.valueChanged.connect(win.standard_video_speed_changed)
    win.standard_video_speed_label = label(format_standard_video_speed(win.standard_video_speed))

    win.visual_fx_strength_slider = Slider(0, 100, win.visual_fx_strength)
    win.visual_fx_strength_slider.valueChanged.connect(win.visual_fx_strength_changed)
    win.visual_fx_strength_label = label(str(win.visual_fx_strength))

    win.fx_intensity_slider = Slider(0, 200, round(win.fx_intensity * 100))
    win.fx_intensity_slider.valueChanged.connect(win.fx_intensity_changed)
    win.fx_intensity_label = label(f"{round(win.fx_intensity * 100)}%")

    scroll, body = page()
    for name, note, slider, value in (
        ("Speed", "The whole video, picture and sound", win.standard_video_speed_slider,
         win.standard_video_speed_label),
        ("Tighten", "Cuts silence and repeated words. 0 is off", win.auto_cut_aggression_slider,
         win.auto_cut_aggression_label),
        ("Movement", "Zooms and shakes on big moments. 0 is off", win.visual_fx_strength_slider,
         win.visual_fx_strength_label),
        ("Color", "Richer color and darker edges. 0 is off", win.fx_intensity_slider,
         win.fx_intensity_label),
    ):
        body.addWidget(setting(name, note, slider, value))
    body.addStretch(1)
    return scroll
