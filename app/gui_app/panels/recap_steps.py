"""Making a Recap, one step at a time.

The steps follow what the code needs: a checked script, then Build (which
records the narrator, puts the recap together and renders it), then editing it
on the timeline. Export is the button at the top, as for a Short.
"""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QFrame, QScrollArea, QWidget

from .common import button, column, label, line, repolish, row


class Step(QFrame):
    def __init__(self, number: int, name: str, note: QWidget, *actions):
        super().__init__()
        self.setObjectName("StepRow")
        self.tick = label("✓", "StepTick")
        self.tick.setVisible(False)
        keep_room = self.tick.sizePolicy()
        keep_room.setRetainSizeWhenHidden(True)
        self.tick.setSizePolicy(keep_room)
        figure = label(str(number), "StepNumber")
        figure.setFixedWidth(28)
        words = column(label(name, "Strong"), note, spacing=3)
        for action in actions:
            words.addSpacing(8)
            if isinstance(action, QWidget):
                words.addWidget(action)
            else:
                words.addLayout(action)
        line_up = row(figure, words, self.tick, margins=(24, 16, 16, 16), spacing=10)
        line_up.setStretch(1, 1)
        line_up.setAlignment(figure, Qt.AlignmentFlag.AlignTop)
        line_up.setAlignment(self.tick, Qt.AlignmentFlag.AlignTop)
        self.setLayout(line_up)

    def set_state(self, done: bool, current: bool) -> None:
        self.tick.setVisible(done)
        if self.property("current") != current:
            self.setProperty("current", current)
            repolish(self)


def build(win) -> QWidget:
    win.recap_status_label = label("Open an episode first.", "StepNote", wrap=True)
    win.recap_import_script_button = button(
        "Choose a script", "", win.choose_external_recap_script, "Pick a recap script file (JSON)."
    )
    win.recap_paste_script_button = button(
        "Paste one", "Link", win.open_recap_paste_dialog, "Paste a recap script (JSON)."
    )
    win.validate_recap_script_button = button(
        "Check again", "Link", win.validate_active_recap_script,
        "Read this episode's saved script again and check it.",
    )

    win.recap_build_note = label("Records the narrator and puts the recap together.", "Soft", True)
    win.recap_outdated_label = label("", "Warning", wrap=True)
    win.recap_outdated_label.hide()
    win.generate_recap_sequence_button = button(
        "Build", "Primary", win.generate_recap,
        "Only records narrator parts that changed. Takes several minutes.",
    )
    win.generate_recap_sequence_button.setEnabled(False)

    win.recap_edit_note = label("Add sounds, emoji and a title on the timeline.", "Soft", True)
    win.recap_open_editor_button = button("Edit", "Primary", win.open_recap_in_editor)
    win.recap_open_editor_button.setEnabled(False)

    win.recap_steps = [
        Step(
            1, "Script", win.recap_status_label, win.recap_import_script_button,
            row(win.recap_paste_script_button, win.validate_recap_script_button, None),
        ),
        Step(
            2, "Build", column_widget(win.recap_build_note, win.recap_outdated_label),
            win.generate_recap_sequence_button,
        ),
        Step(3, "Edit", win.recap_edit_note, win.recap_open_editor_button),
    ]
    win.recap_frame = QWidget()
    body = column(row(label("Make a recap", "Heading"), margins=(24, 18, 24, 10)))
    for step in win.recap_steps:
        body.addWidget(step)
        body.addWidget(line())
    body.addStretch(1)
    win.recap_frame.setLayout(body)
    win.recap_scroll_area = QScrollArea()
    win.recap_scroll_area.setWidgetResizable(True)
    win.recap_scroll_area.setFrameShape(QFrame.Shape.NoFrame)
    win.recap_frame.setObjectName("Page")
    win.recap_scroll_area.setWidget(win.recap_frame)
    win.recap_scroll_area.viewport().setAutoFillBackground(False)
    win.recap_frame.setAutoFillBackground(False)
    return win.recap_scroll_area


def column_widget(*widgets) -> QWidget:
    holder = QWidget()
    holder.setLayout(column(*widgets, spacing=3))
    return holder


def refresh(win) -> None:
    """Tick what is done and point at the next thing to press."""
    script = bool(getattr(win, "recap_script_valid", False))
    warned = not win.recap_outdated_label.isHidden()
    built = script and getattr(win, "recap_existing_editor_assets", None) is not None
    editing = bool(getattr(win, "recap_editor_mode", False))
    done = (script, built and not warned, editing)
    current = done.index(False) if False in done else None
    for number, step in enumerate(win.recap_steps):
        step.set_state(done[number], number == current)
    win.recap_build_note.setVisible(not warned)
    win.generate_recap_sequence_button.setText("Build again" if built else "Build")
    win.recap_open_editor_button.setText("Open again" if editing else "Edit")
