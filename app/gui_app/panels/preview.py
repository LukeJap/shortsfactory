"""The 9:16 preview and its play controls."""

from __future__ import annotations

from PySide6.QtMultimediaWidgets import QVideoWidget
from PySide6.QtWidgets import QStackedWidget, QWidget

from ..widgets import AspectRatioContainer, ProgramMonitorComposition
from .common import IconButton, PlayButton, Slider, column, label, paint_icon, row
from .waves import WavePicture

SIDE = 24
TOP = 16
TRANSPORT_HEIGHT = 80


class _VolumeIcon(QWidget):
    def __init__(self):
        super().__init__()
        self.setFixedSize(26, 26)

    def paintEvent(self, _event):
        from PySide6.QtGui import QPainter

        paint_icon(QPainter(self), "volume", 0, 0, 26, "ink")


class PreviewColumn(QWidget):
    """As wide as a full-height 9:16 picture, so no space is wasted beside it."""

    def fit(self, window_width: int, height: int) -> None:
        picture = (height - TOP - TRANSPORT_HEIGHT) * 9 / 16
        self.setFixedWidth(round(min(picture, window_width * 0.34)) + SIDE * 2)


def build(win) -> QWidget:
    win.program_monitor_viewport = AspectRatioContainer(9, 16)
    win.program_monitor_viewport.setObjectName("ProgramMonitorViewport")
    win.program_monitor_composition = ProgramMonitorComposition()
    win.program_monitor_composition.overlay_stack_invalidated.connect(
        win.restore_program_monitor_overlay_stack
    )
    win.video_widget = QVideoWidget()
    win.video_widget.setObjectName("VideoPreview")
    win.program_monitor_composition.set_foreground_video(win.video_widget)
    win.program_monitor_viewport.set_content(win.program_monitor_composition)
    win.player.setVideoOutput(win.video_widget)
    video_sink = win.video_widget.videoSink()
    if video_sink is not None:
        video_sink.videoFrameChanged.connect(win.program_monitor_composition.set_background_frame)
    win.refresh_program_monitor_filter_preview()

    waves = AspectRatioContainer(9, 16)
    waves.set_content(WavePicture())
    win.preview_pages = QStackedWidget()
    win.preview_pages.addWidget(win.program_monitor_viewport)
    win.preview_pages.addWidget(waves)

    win.play_button = PlayButton()
    win.play_button.setToolTip("Play or pause (Space)")
    win.play_button.setEnabled(False)
    win.play_button.clicked.connect(win.toggle_playback)
    win.current_time_label = label("0:00", "Clock")
    win.duration_label = label("0:00", "ClockTotal")
    win.youtube_ui_preview_toggle = IconButton(
        "phone", "Show where the Shorts buttons sit. Never exported."
    )
    win.youtube_ui_preview_toggle.setCheckable(True)
    win.youtube_ui_preview_toggle.toggled.connect(win.set_youtube_ui_preview_enabled)
    win.preview_volume_slider = Slider(0, 100, win.preview_volume)
    win.preview_volume_slider.setMinimumWidth(56)
    win.preview_volume_slider.setMaximumWidth(110)
    win.preview_volume_slider.setToolTip("How loud it plays here. The finished video doesn't change.")
    win.preview_volume_slider.valueChanged.connect(win.preview_volume_changed)

    win.transport = QWidget()
    win.transport.setFixedHeight(TRANSPORT_HEIGHT)
    win.transport.setLayout(
        row(
            win.play_button, win.current_time_label, label("/", "ClockTotal"), win.duration_label,
            None, win.youtube_ui_preview_toggle, _VolumeIcon(), win.preview_volume_slider,
            spacing=6,
        )
    )
    win.transport.layout().insertSpacing(1, 4)
    win.transport.layout().setStretchFactor(win.preview_volume_slider, 3)

    panel = PreviewColumn()
    panel.setLayout(column(win.preview_pages, win.transport, margins=(SIDE, TOP, SIDE, 0)))
    panel.layout().setStretch(0, 1)
    return panel
