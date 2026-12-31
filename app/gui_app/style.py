"""The window's stylesheet, built from theme.py's colours.

Rules are keyed by object name. The names say what a control *is for* (Primary,
Outline, Link, Heading...) rather than where it sits, so a panel picks a role
from panels/common.py instead of describing its own look.
"""

from __future__ import annotations

from string import Template

from . import theme

_SHEET = Template(
    """
QWidget {
    color: $ink;
    font-family: "$font";
    font-size: 15px;
    font-weight: 500;
}
QMainWindow, QDialog, QWidget#Root { background: $bg; }
QWidget:disabled { color: $soft; }

QFrame#Line { background: $line; border: none; }
QFrame#StepRow { background: $bg; border: none; }
QFrame#StepRow[current="true"] { background: $selection; }

/* ---- words ---- */
QLabel { background: transparent; }
QLabel#Hero { font-size: 60px; font-weight: 700; }
QLabel#Heading { font-size: 22px; font-weight: 700; }
QLabel#Strong { font-size: 17px; font-weight: 600; }
QLabel#Length { font-size: 19px; font-weight: 700; }
QLabel#Soft { color: $soft; font-size: 14px; }
QLabel#Lead { color: $soft; font-size: 19px; }
QLabel#Value { font-weight: 600; }
QLabel#StepNumber { color: $link; font-size: 26px; font-weight: 700; }
QLabel#StepTick { color: $link; font-size: 22px; font-weight: 700; }
QLabel#Warning { color: $warn; font-size: 14px; font-weight: 600; }
QLabel#StepNote { color: $soft; font-size: 14px; }
QLabel#StepNote[state="offline"] { color: $warn; font-weight: 600; }
QLabel#Clock { font-size: 18px; font-weight: 600; }
QLabel#ClockTotal { color: $soft; font-size: 18px; }

/* ---- buttons ---- */
QPushButton {
    background: transparent;
    border: 2px solid $link;
    border-radius: 0;
    color: $link;
    font-weight: 600;
    padding: 9px 18px;
}
QPushButton:hover { background: $selection; }
QPushButton:pressed { background: $well; }
QPushButton:focus { border-color: $ink; }
QPushButton:disabled { border-color: $line; color: $soft; background: transparent; }

QPushButton#Primary { background: $main; color: $on_main; }
QPushButton#Primary:hover { background: $main_hover; border-color: $main_hover; }
QPushButton#Primary:disabled { background: $well; border-color: $well; color: $soft; }

QPushButton#Action {
    background: $action; border-color: $action; color: $on_action;
    font-size: 17px; font-weight: 700; padding: 8px 30px;
}
QPushButton#Action:hover { background: $action_hover; border-color: $action_hover; }
QPushButton#Action:focus { border-color: $ink; }
QPushButton#Action:disabled { background: $well; border-color: $well; color: $soft; }

QPushButton#Link, QPushButton#Remove {
    border: 2px solid transparent; padding: 6px 4px; color: $link; background: transparent;
}
QPushButton#Link { border-bottom-color: $track; }
QPushButton#Remove { color: $warn; }
QPushButton#Link:hover, QPushButton#Remove:hover { color: $ink; background: transparent; border-bottom-color: $link; }
QPushButton#Link:focus, QPushButton#Remove:focus { border-bottom-color: $link; }
QPushButton#Link:disabled, QPushButton#Remove:disabled {
    color: $soft; border-bottom-color: transparent;
}

QPushButton#Edge { background: $edge; border-color: $edge; color: $on_edge; padding: 6px 14px; }
QPushButton#Edge[side="start"] { padding-left: 30px; }
QPushButton#Edge[side="end"] { padding-right: 30px; }
QPushButton#Edge:hover { background: $edge_hover; border-color: $edge_hover; }
QPushButton#Edge:focus { border-color: $ink; }
QPushButton#Quiet { border-color: $line; color: $soft; font-size: 14px; padding: 5px 12px; }
QPushButton#Quiet:hover { color: $ink; border-color: $soft; background: transparent; }
QPushButton#Quiet:disabled { color: $track; border-color: $line; }
QPushButton#Quiet:focus { border-color: $ink; }

QPushButton#Icon { border: 2px solid transparent; padding: 0; background: transparent; }
QPushButton#Icon:hover { background: $well; }
QPushButton#Icon:checked { background: $selection; }
QPushButton#Icon:focus { border-color: $main; }

QPushButton#Tab {
    border: none; border-bottom: 4px solid transparent; background: transparent;
    color: $soft; font-size: 17px; font-weight: 600; padding: 18px 0 13px 0;
}
QPushButton#Tab:hover { color: $ink; }
QPushButton#Tab:checked { color: $ink; border-bottom-color: $tab; }
QPushButton#Tab:focus { color: $ink; border-bottom-color: $main; }
QPushButton#Tab:checked:focus { border-bottom-color: $tab; }

QFrame#Segments { background: $well; border: none; }
QPushButton#Segment {
    border: 2px solid transparent; background: transparent; color: $soft; padding: 6px 24px;
}
QPushButton#Segment:hover { color: $ink; }
QPushButton#Segment:checked { background: $main; color: $on_main; }
QPushButton#Segment:focus { border-color: $ink; }

/* ---- fields ---- */
QLineEdit, QSpinBox, QDoubleSpinBox, QDateTimeEdit, QComboBox, QPlainTextEdit, QTextEdit {
    background: $well;
    border: 2px solid $well;
    border-radius: 0;
    color: $ink;
    font-weight: 600;
    padding: 7px 12px;
    selection-background-color: $main;
    selection-color: $on_main;
}
QLineEdit:focus, QSpinBox:focus, QDoubleSpinBox:focus, QDateTimeEdit:focus, QComboBox:focus,
QPlainTextEdit:focus, QTextEdit:focus { border-color: $main; }
QLineEdit#TitleField { font-size: 18px; padding: 9px 14px; }
QTextEdit#Log, QPlainTextEdit#Log { font-family: Consolas; font-size: 13px; font-weight: 400; }
QSpinBox::up-button, QSpinBox::down-button,
QDateTimeEdit::up-button, QDateTimeEdit::down-button,
QDoubleSpinBox::up-button, QDoubleSpinBox::down-button { width: 0; border: none; }
QComboBox::drop-down { width: 30px; border: none; }
QComboBox::down-arrow { image: url("$arrow"); width: 12px; height: 8px; }
QComboBox QAbstractItemView {
    background: $bg; border: 2px solid $main; outline: none;
    selection-background-color: $main; selection-color: $on_main;
}
QComboBox QAbstractItemView::item { min-height: 32px; padding: 0 10px; }

QCheckBox { background: transparent; spacing: 10px; }
QCheckBox::indicator { width: 18px; height: 18px; border: 2px solid $soft; background: transparent; }
QCheckBox::indicator:hover, QCheckBox::indicator:focus { border-color: $ink; }
QCheckBox::indicator:checked { border-color: $main; background: $main; }
QCheckBox::indicator:disabled { border-color: $track; }

/* ---- lists and scrolling ---- */
QListWidget { background: transparent; border: none; outline: none; }
QListWidget::item { padding: 10px 12px; border: none; }
QListWidget::item:selected { background: $selection; color: $ink; }
QScrollArea, QWidget#Page { background: transparent; border: none; }
QScrollBar:vertical { background: transparent; width: 12px; margin: 0; }
QScrollBar:horizontal { background: transparent; height: 12px; margin: 0; }
QScrollBar::handle { background: $track; }
QScrollBar::handle:hover { background: $main; }
QScrollBar::handle:vertical { min-height: 36px; margin: 0 3px; }
QScrollBar::handle:horizontal { min-width: 36px; margin: 3px 0; }
QScrollBar::add-line, QScrollBar::sub-line { width: 0; height: 0; }
QScrollBar::add-page, QScrollBar::sub-page { background: transparent; }

QSlider { background: transparent; }
QSlider::groove:horizontal { background: $track; height: 4px; }
QSlider::sub-page:horizontal { background: $slide; height: 4px; }
QSlider::handle:horizontal {
    background: $knob; border: 2px solid $slide; border-radius: 11px;
    width: 18px; height: 18px; margin: -9px 0;
}
QSlider::handle:horizontal:hover { background: $selection; }
QSlider::sub-page:horizontal:disabled { background: $track; }
QSlider::handle:horizontal:disabled { background: $well; border-color: $track; }

QProgressBar { background: $well; border: none; color: transparent; min-height: 8px; max-height: 8px; }
QProgressBar#Waves { min-height: 24px; max-height: 24px; }
QProgressBar::chunk { background: $slide; }

QToolTip {
    background: $ink; color: $bg; border: none; padding: 7px 10px; font-size: 14px;
}

/* ---- editing handles on the video (never exported) ---- */
QLabel#EmojiPreviewOverlay:hover, QLabel#CaptionPreviewOverlay:hover { border: 2px solid $handle; }
QLabel#PersistentTitlePreview { background: transparent; color: #FFFFFF; border: none; }
QLabel#EmojiResizeHandle, QLabel#CaptionResizeHandle, QLabel#PersistentTitleResizeHandle {
    background: $handle; border: 2px solid #FFFFFF;
}
QLabel#EmojiResizeReadout, QLabel#CaptionResizeReadout, QLabel#PersistentTitleResizeReadout {
    background: $handle; color: #FFFFFF; font-size: 13px; font-weight: 600; padding: 2px 7px;
}
QWidget#ProgramMonitorViewport { background: transparent; }
"""
)


_arrow_ink = ""


def _arrow_file(ink: str, settled: bool) -> str:
    """A stylesheet can only take the drop-down arrow from a file.

    While a colour is being dragged the last arrow stays: every new ink is a file.
    """
    from pathlib import Path
    from tempfile import gettempdir

    global _arrow_ink
    if settled or not _arrow_ink:
        _arrow_ink = ink
    path = Path(gettempdir()) / f"shortsfactory_arrow_{_arrow_ink.lstrip('#')}.svg"
    if not path.is_file():
        path.write_text(
            f'<svg xmlns="http://www.w3.org/2000/svg" width="12" height="8">'
            f'<path d="M1 1l5 5 5-5" fill="none" stroke="{_arrow_ink}" stroke-width="2"/></svg>',
            encoding="utf-8",
        )
    return path.as_posix()


def stylesheet(palette: theme.Palette | None = None, settled: bool = True) -> str:
    colors = palette or theme.colors()
    hovers = {
        f"{name}_hover": theme.under_mouse(getattr(colors, name))
        for name in ("main", "action", "edge")
    }
    return _SHEET.substitute(
        vars(colors), font=theme.font_family(), arrow=_arrow_file(colors.ink, settled), **hovers
    )
