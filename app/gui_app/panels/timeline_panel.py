"""The timeline, the clip's length, and getting around in it."""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QWidget

from ..timeline_widget import SuggestionSlider
from ..widgets import TimelineNavigator
from .common import Slider, button, column, label, row


def build(win) -> QWidget:
    win.selection_label = label("", "Strong")
    win.start_button = button(
        "Start here", "Link", win.set_start, "Start the clip where the red line is."
    )
    win.end_button = button("End here", "Link", win.set_end, "End the clip where the red line is.")
    win.fit_selection_button = button(
        "Fit clip", "Link", win.fit_timeline_selection, "Zoom to the clip (F)"
    )
    win.fit_source_button = button(
        "Whole video", "Link", win.fit_timeline_source, "Zoom out to the whole video (Ctrl+0)"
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

    tools = row(
        win.selection_label, win.start_button, win.end_button, None, win.fit_selection_button,
        win.fit_source_button, win.timeline_zoom_slider,
        margins=(24, 8, 24, 4), spacing=20,
    )
    win.selection_label.setMinimumWidth(80)
    panel = QWidget()
    panel.setLayout(column(tools, win.timeline, win.timeline_navigator, margins=(0, 0, 0, 10)))
    win.timeline_panel = panel
    return panel
