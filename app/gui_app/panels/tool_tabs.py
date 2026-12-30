"""The tabs beside the clip list. Which ones show depends on Short or Recap;
choosing something on the timeline replaces them with that thing's settings."""

from __future__ import annotations

from PySide6.QtWidgets import QButtonGroup, QStackedWidget, QWidget

from . import emoji, pace, recap_script, recap_voice, selected_item, sound, words
from .common import SIDE_MARGIN, button, column, line, row

TABS = (
    ("words", "Words", ("standard",)),
    ("script", "Script", ("recap",)),
    ("pace", "Pace and look", ("standard",)),
    ("voice", "Voice and speed", ("recap",)),
    ("sound", "Sound", ("standard", "recap")),
    ("emoji", "Emoji", ("standard", "recap")),
)
BUILDERS = {
    "words": words, "script": recap_script, "pace": pace, "voice": recap_voice,
    "sound": sound, "emoji": emoji,
}


class ToolTabs(QWidget):
    def __init__(self, win):
        super().__init__()
        self._win = win
        self._title = words.build_title(win)
        self.stack = QStackedWidget()
        self.pages: dict[str, QWidget] = {}
        self.buttons = {}
        self._mode = "standard"
        self._last = {"standard": "words", "recap": "script"}
        group = QButtonGroup(self)
        group.setExclusive(True)
        self._group = group
        for key, name, _modes in TABS:
            self.pages[key] = BUILDERS[key].build(win)
            self.stack.addWidget(self.pages[key])
            tab = button(name, "Tab", lambda _checked=False, chosen=key: self.open(chosen))
            tab.setCheckable(True)
            group.addButton(tab)
            self.buttons[key] = tab
        self.selected_page = selected_item.build(win)
        self.stack.addWidget(self.selected_page)
        self.setLayout(
            column(
                row(*self.buttons.values(), None, margins=(SIDE_MARGIN, 0, 12, 0), spacing=32),
                line(),
                self.stack,
            )
        )
        self.layout().setStretch(2, 1)
        self.set_mode("standard")

    def current(self) -> str:
        return self._last[self._mode]

    def showing_selected_item(self) -> bool:
        return self.stack.currentWidget() is self.selected_page

    def open(self, key: str) -> None:
        self._last[self._mode] = key
        self.buttons[key].setChecked(True)
        self.stack.setCurrentWidget(self.pages[key])

    def set_mode(self, mode: str) -> None:
        self._mode = mode
        slot = self._win.words_title_slot if mode == "standard" else self._win.script_title_slot
        slot.addWidget(self._title)
        for key, _name, modes in TABS:
            self.buttons[key].setVisible(mode in modes)
        self._win.audio_pitch_setting.setVisible(mode == "standard")
        self.open(self._last[mode])

    def show_selected_item(self) -> None:
        self._group.setExclusive(False)
        for tab in self.buttons.values():
            tab.setChecked(False)
        self._group.setExclusive(True)
        self.stack.setCurrentWidget(self.selected_page)

    def hide_selected_item(self) -> None:
        if self.showing_selected_item():
            self.open(self._last[self._mode])
