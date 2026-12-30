"""The timeline, the clip's length, and getting around in it."""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QWidget

from ..timeline_widget import SuggestionSlider
from ..widgets import TimelineNavigator
from .common import EdgeButton, Slider, button, column, label, row


def build(win) -> QWidget:
    # Laid out like the clip itself: its start, how long it is, its end.
    win.start_button = EdgeButton(
        "Start here", True, win.set_start, "Start the clip where the playing position is."
    )
    win.end_button = EdgeButton(
        "End here", False, win.set_end, "End the clip where the playing position is."
    )
    win.clip_start_label = label("", "Soft")
    win.selection_label = label("", "Length")
    win.clip_end_label = label("", "Soft")
    win.repeat_label = label("", "Soft")
    win.repeat_label.setIndent(8)
    win.fit_selection_button = button(
        "Fit clip", "Quiet", win.fit_timeline_selection, "Zoom to the clip (F)"
    )
    win.fit_source_button = button(
        "Whole video", "Quiet", win.fit_timeline_source, "Zoom out to the whole video (Ctrl+0)"
    )
    win.timeline_zoom_slider = Slider(0, 100, 0)
    win.timeline_zoom_slider.setFixedWidth(170)
    win.timeline_zoom_slider.setToolTip("Zoom")
    win.timeline_zoom_slider.valueChanged.connect(win.timeline_zoom_slider_changed)

    win.timeline = SuggestionSlider(Qt.Orientation.Horizontal)
    win.timeline.setRange(0, 0)
    win.timeline.emoji_feature_enabled = win.emoji_enabled
    win.timeline.sliderMoved.connect(win.seek_video)
    win.timeline.sliderReleased.connect(win.seek_to_slider_position)
    win.timeline.suggestionClicked.connect(win.select_ai_suggestion)
    win.timeline.selectionChanged.connect(win.timeline_selection_changed)
    win.timeline.viewportChanged.connect(win.timeline_viewport_changed)
    win.timeline.assetClipSelected.connect(win.editor_asset_clip_selected)
    win.timeline.assetClipChanged.connect(win.editor_asset_clip_changed)
    win.timeline.assetClipDoubleClicked.connect(win.editor_asset_clip_double_clicked)

    win.timeline_navigator = TimelineNavigator()
    win.timeline_navigator.viewportChangeRequested.connect(win.timeline_navigator_changed)

    # Fixed widths, so End here stays put while the numbers change.
    for words, wide in ((win.clip_start_label, 56), (win.selection_label, 128), (win.clip_end_label, 56)):
        words.setFixedWidth(wide)
        words.setAlignment(Qt.AlignmentFlag.AlignCenter)
    win.zoom_label = label("Zoom", "Soft")
    tools = row(
        win.start_button, win.clip_start_label, win.selection_label, win.clip_end_label,
        win.end_button, win.repeat_label, None, win.zoom_label, win.timeline_zoom_slider,
        win.fit_selection_button, win.fit_source_button,
        margins=(24, 10, 24, 6), spacing=8,
    )
    panel = QWidget()
    panel.setLayout(column(tools, win.timeline, win.timeline_navigator, margins=(0, 0, 0, 10)))
    win.timeline_panel = panel
    return panel
