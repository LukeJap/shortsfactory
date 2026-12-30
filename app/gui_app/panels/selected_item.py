"""The settings of the one thing chosen on the timeline."""

from __future__ import annotations

from PySide6.QtWidgets import QDoubleSpinBox, QWidget

from .common import NumberSlider, Switch, button, column, label, line, page, row, setting


def _seconds(win) -> QDoubleSpinBox:
    box = QDoubleSpinBox()
    box.setRange(0.0, 86_400.0)
    box.setDecimals(2)
    box.setSingleStep(0.1)
    box.setSuffix(" s")
    box.setFixedWidth(120)
    box.valueChanged.connect(win.timeline_inspector_timing_changed)
    return box


def _decibels(value: float) -> str:
    return f"{value:+.1f} dB" if value else "0 dB"


def build(win) -> QWidget:
    win.timeline_item_inspector_header = label("", "Heading", wrap=True)
    win.timeline_item_inspector_summary = label("", "Soft", wrap=True)
    win.selected_done_button = button("Done", "Link", win.clear_timeline_choice)

    win.timeline_inspector_enabled = Switch(checked=True)
    win.timeline_inspector_enabled.toggled.connect(win.timeline_inspector_enabled_changed)
    win.swap_sfx_button = button("Change sound", "", win.swap_selected_sfx_clip)
    win.delete_sfx_button = button("Delete", "Remove", win.delete_selected_sfx_clip)
    win.swap_emoji_button = button("Change emoji", "", win.swap_selected_emoji_clip)
    win.delete_emoji_button = button("Delete", "Remove", win.delete_selected_emoji_clip)
    win.sfx_context_frame, win.emoji_context_frame = QWidget(), QWidget()
    win.sfx_context_frame.setLayout(row(win.swap_sfx_button, win.delete_sfx_button))
    win.emoji_context_frame.setLayout(row(win.swap_emoji_button, win.delete_emoji_button))
    win.sfx_context_frame.setVisible(False)
    win.emoji_context_frame.setVisible(False)
    switch = QWidget()
    switch.setLayout(row(win.timeline_inspector_enabled, None))
    win.selected_use_setting = setting("Use it", "", switch)

    win.timeline_inspector_start, win.timeline_inspector_end = _seconds(win), _seconds(win)
    win.timeline_inspector_duration = label("", "Soft")
    times = QWidget()
    times.setLayout(
        column(
            row(win.timeline_inspector_start, label("to"), win.timeline_inspector_end, None),
            win.timeline_inspector_duration,
            spacing=6,
        )
    )
    win.selected_time_setting = setting("When", "Or drag it on the timeline", times)

    win.timeline_inspector_sfx_gain_db = NumberSlider(-30.0, 12.0, 0.0, 0.5, _decibels)
    win.timeline_inspector_sfx_gain_db.valueChanged.connect(win.timeline_inspector_sfx_gain_changed)
    win.timeline_inspector_sfx_controls = setting("Volume", "", win.timeline_inspector_sfx_gain_db)

    def percent(value: float) -> str:
        return f"{round(value * 100)}%"

    win.timeline_inspector_emoji_scale = NumberSlider(0.25, 3.0, 1.0, 0.05, percent)
    win.timeline_inspector_emoji_x = NumberSlider(0.0, 1.0, 0.5, 0.01, percent)
    win.timeline_inspector_emoji_y = NumberSlider(0.0, 1.0, 0.5, 0.01, percent)
    for control in (
        win.timeline_inspector_emoji_scale,
        win.timeline_inspector_emoji_x,
        win.timeline_inspector_emoji_y,
    ):
        control.valueChanged.connect(lambda _: win.timeline_inspector_emoji_transform_changed())
    win.timeline_inspector_emoji_controls = QWidget()
    win.timeline_inspector_emoji_controls.setLayout(
        column(
            setting("Size", "Or drag it on the preview", win.timeline_inspector_emoji_scale),
            setting("Left to right", "", win.timeline_inspector_emoji_x),
            setting("Top to bottom", "", win.timeline_inspector_emoji_y),
            spacing=14,
        )
    )

    scroll, body = page()
    heading = row(win.timeline_item_inspector_header, win.selected_done_button)
    heading.setStretch(0, 1)
    body.addLayout(heading)
    body.addWidget(win.timeline_item_inspector_summary)
    body.addWidget(win.selected_time_setting)
    body.addWidget(win.timeline_inspector_sfx_controls)
    body.addWidget(win.timeline_inspector_emoji_controls)
    body.addWidget(win.selected_use_setting)
    body.addWidget(line())
    body.addLayout(row(win.sfx_context_frame, win.emoji_context_frame, None, spacing=0))
    body.addStretch(1)
    win.timeline_item_inspector = scroll.widget()
    win.timeline_item_inspector.setVisible(False)
    return scroll
