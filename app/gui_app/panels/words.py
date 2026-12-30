"""The title on the video and what is being said in the clip."""

from __future__ import annotations

from PySide6.QtCore import QRect, QSize, Qt
from PySide6.QtGui import QFont, QPainter
from PySide6.QtWidgets import (
    QFrame,
    QLineEdit,
    QListWidget,
    QStyle,
    QStyledItemDelegate,
    QWidget,
)

from .. import theme
from .common import SIDE_MARGIN, button, column, label, row

TIME_ROLE = Qt.ItemDataRole.UserRole + 2
CUT_ROLE = Qt.ItemDataRole.UserRole + 3
EDITED_ROLE = Qt.ItemDataRole.UserRole + 4
INSET = 12
TIME_WIDTH = 60


class _LineDelegate(QStyledItemDelegate):
    def _font(self, chosen: bool) -> QFont:
        return theme.font(17, QFont.Weight.DemiBold if chosen else QFont.Weight.Medium)

    def _text_rect(self, view: QListWidget, rect: QRect, chosen: bool) -> QRect:
        actions = view.actions.sizeHint().width() + 12 if chosen else 0
        return rect.adjusted(INSET + TIME_WIDTH, 9, -INSET - actions, -9)

    def sizeHint(self, option, index) -> QSize:
        # Measured as if chosen, so picking a line never makes the list jump.
        view = self.parent()
        width = max(120, view.viewport().width())
        space = self._text_rect(view, QRect(0, 0, width, 0), True).width()
        from PySide6.QtGui import QFontMetrics

        box = QFontMetrics(self._font(True)).boundingRect(
            QRect(0, 0, max(60, space), 10_000), Qt.TextFlag.TextWordWrap, index.data()
        )
        return QSize(width, max(46, box.height() + 20))

    def paint(self, painter: QPainter, option, index) -> None:
        view = self.parent()
        chosen = bool(option.state & QStyle.StateFlag.State_Selected)
        cut = bool(index.data(CUT_ROLE))
        painter.save()
        if chosen:
            painter.fillRect(option.rect, theme.color("selection"))
        elif option.state & QStyle.StateFlag.State_MouseOver:
            painter.fillRect(option.rect, theme.color("well"))
        painter.setPen(theme.color("soft"))
        painter.setFont(theme.font(14))
        painter.drawText(
            option.rect.adjusted(INSET, 0, 0, 0), Qt.AlignmentFlag.AlignVCenter, index.data(TIME_ROLE)
        )
        font = self._font(chosen)
        font.setStrikeOut(cut)
        painter.setFont(font)
        painter.setPen(theme.color("soft" if cut else "ink"))
        painter.drawText(
            self._text_rect(view, option.rect, chosen),
            int(Qt.AlignmentFlag.AlignVCenter) | int(Qt.TextFlag.TextWordWrap),
            index.data(),
        )
        painter.restore()


class TranscriptList(QListWidget):
    """What can be done to a line appears on the line that is chosen."""

    def __init__(self, actions: QWidget):
        super().__init__()
        self.actions = actions
        actions.setParent(self.viewport())
        actions.hide()
        self.setItemDelegate(_LineDelegate(self))
        self.setMouseTracking(True)
        self.setWordWrap(True)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setVerticalScrollMode(QListWidget.ScrollMode.ScrollPerPixel)
        self.currentItemChanged.connect(lambda *_: self.place_actions())
        self.itemSelectionChanged.connect(self.place_actions)
        self.verticalScrollBar().valueChanged.connect(lambda _: self.place_actions())

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.scheduleDelayedItemsLayout()
        self.place_actions()

    def updateGeometries(self):
        super().updateGeometries()
        self.place_actions()

    def place_actions(self) -> None:
        item = self.currentItem()
        if item is None or not item.isSelected():
            self.actions.hide()
            return
        cut, edited = bool(item.data(CUT_ROLE)), bool(item.data(EDITED_ROLE))
        self.actions.show_for(cut, edited)
        spot = self.visualItemRect(item)
        size = self.actions.sizeHint()
        self.actions.setGeometry(
            spot.right() - INSET - size.width() + 4,
            spot.center().y() - size.height() // 2 + 1,
            size.width(),
            size.height(),
        )
        self.actions.show()


class _LineActions(QFrame):
    def __init__(self, edit, reset, cut, restore):
        super().__init__()
        self._edit, self._reset, self._cut, self._restore = edit, reset, cut, restore
        self.setLayout(row(reset, edit, cut, restore, spacing=14))
        self.show_for(False, False)

    def show_for(self, is_cut: bool, is_edited: bool) -> None:
        self._cut.setVisible(not is_cut)
        self._restore.setVisible(is_cut)
        self._edit.setVisible(not is_cut)
        self._reset.setVisible(is_edited and not is_cut)
        self.layout().activate()


def build_title(win) -> QWidget:
    """Shared by Words (Short) and Script (Recap); it moves between the two."""
    win.persistent_title_input = QLineEdit()
    win.persistent_title_input.setObjectName("TitleField")
    win.persistent_title_input.setPlaceholderText("Add a title that stays on the whole video")
    win.persistent_title_input.setMaxLength(180)
    win.persistent_title_input.textChanged.connect(win.persistent_video_title_changed)
    field = QWidget()
    field.setLayout(
        column(label("Title on the video", "Soft"), win.persistent_title_input, spacing=7)
    )
    return field


def build(win) -> QWidget:
    win.edit_transcript_button = button(
        "Fix words", "Link", win.edit_selected_transcript_segment,
        "Correct what the captions say on this line.",
    )
    win.reset_transcript_text_button = button(
        "Undo fix", "Link", win.reset_selected_transcript_text,
        "Go back to the words ShortsFactory heard.",
    )
    win.cut_transcript_button = button(
        "Cut this line", "Remove", win.cut_selected_transcript_segment,
        "Leave this line out of the finished video.",
    )
    win.restore_transcript_button = button(
        "Put back", "Remove", win.restore_selected_transcript_segment,
        "Keep this line in the finished video.",
    )
    actions = _LineActions(
        win.edit_transcript_button,
        win.reset_transcript_text_button,
        win.cut_transcript_button,
        win.restore_transcript_button,
    )
    win.transcript_list = TranscriptList(actions)
    win.transcript_list.itemClicked.connect(win.transcript_item_clicked)
    win.transcript_list.itemDoubleClicked.connect(win.edit_transcript_item)
    win.transcript_status_label = label("Open a video to see what is said in it.", "Soft", wrap=True)

    panel = QWidget()
    win.words_title_slot = column(margins=(SIDE_MARGIN, 20, SIDE_MARGIN, 0))
    panel.setLayout(
        column(
            win.words_title_slot,
            column(
                win.transcript_status_label, margins=(SIDE_MARGIN, 18, SIDE_MARGIN, 6)
            ),
            column(win.transcript_list, margins=(SIDE_MARGIN - INSET, 0, SIDE_MARGIN - INSET, 12)),
        )
    )
    panel.layout().setStretch(2, 1)
    win.transcript_frame = panel
    return panel
