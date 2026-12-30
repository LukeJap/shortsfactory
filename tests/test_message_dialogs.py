"""The small windows: long words wrap inside them, and only the yes button means yes."""

from __future__ import annotations

import re
from pathlib import Path

import pytest
from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QDialog, QLabel, QListWidget, QPushButton

from gui_app.helpers import confirm_message, show_message
from gui_app.panels import ask
from gui_app.style import stylesheet

LONG = "The narrator's voice server isn't running. Start it, then try again. " * 3


@pytest.fixture
def opened(monkeypatch):
    """Runs `act(window)` instead of waiting for someone to click."""
    app = QApplication.instance() or QApplication([])
    app.setStyleSheet(stylesheet())
    state = {"act": lambda window: window.reject(), "seen": []}

    def fake_exec(window):
        window.show()
        app.processEvents()
        state["seen"].append(window)
        state["act"](window)
        return window.result()

    monkeypatch.setattr(QDialog, "exec", fake_exec)
    yield state
    app.setStyleSheet("")


def _press(words):
    def act(window):
        next(b for b in window.findChildren(QPushButton) if b.text() == words).click()

    return act


def test_long_messages_wrap_inside_the_window(opened):
    show_message(None, None, "Recap", LONG, detail="Connection refused")
    window = opened["seen"][0]
    words = next(label for label in window.findChildren(QLabel) if label.text() == LONG)
    assert words.wordWrap()
    assert words.width() <= window.width()
    assert words.height() >= words.heightForWidth(words.width())


def test_a_long_file_path_wraps_too(opened):
    path = r"C:\Users\someone\Desktop\ShortsFactory\batches\a_very_long_episode_name_2026-12-30_151700"
    confirm_message(None, "Make 10?", f"They go in {path}")
    window = opened["seen"][0]
    words = next(lb for lb in window.findChildren(QLabel) if "They go in" in lb.text())
    longest = max(words.text().split("\u200b"), key=len)
    assert words.fontMetrics().horizontalAdvance(longest) <= words.width()
    assert words.height() >= words.heightForWidth(words.width()) > 2 * words.fontMetrics().height()


def _press_enter(window):
    QTest.keyClick(window, Qt.Key.Key_Return)


def test_enter_never_starts_a_long_job(opened):
    opened["act"] = _press_enter
    assert confirm_message(None, "Make 10?", LONG, yes="Make them") is False
    assert ask.ask_for_line(None, "Title", "Old") == "Old"  # but it does save typing


def test_enter_with_nothing_typed_picks_no_emoji(opened):
    chosen = []
    opened["act"] = _press_enter
    ask.pick_emoji(
        None, [{"path": "a.png"}, {"path": "b.png"}], lambda _window, **choice: chosen.append(choice)
    )
    assert chosen == []


def test_only_the_yes_button_confirms(opened):
    opened["act"] = _press("Make them")
    assert confirm_message(None, "Make 10?", LONG, yes="Make them") is True
    opened["act"] = _press("Cancel")
    assert confirm_message(None, "Make 10?", LONG, yes="Make them") is False
    opened["act"] = lambda window: window.close()
    assert confirm_message(None, "Make 10?", LONG, yes="Make them") is False


def test_cancelled_questions_change_nothing(opened):
    assert ask.ask_for_line(None, "Title", "Old") is None
    assert ask.ask_for_text(None, "Fix words", "", "Old") is None
    assert ask.pick_from_list(None, "Change sound", ["a", "b"], 1, "Use it") is None


def test_answers_come_back(opened):
    opened["act"] = _press("Save")
    assert ask.ask_for_line(None, "Title", "Old") == "Old"
    assert ask.ask_for_text(None, "Fix words", "", "Two\nlines") == "Two\nlines"

    def pick_first(window):
        window.findChild(QListWidget).setCurrentRow(0)
        _press("Use it")(window)

    opened["act"] = pick_first
    assert ask.pick_from_list(None, "Change sound", ["a", "b"], 1, "Use it") == 0


def test_no_static_qmessagebox_calls_remain_under_gui_app():
    app_dir = Path(__file__).resolve().parent.parent / "app" / "gui_app"
    pattern = re.compile(r"QMessageBox\.(warning|information|critical)\(|QInputDialog")
    offenders = [
        str(path.relative_to(app_dir))
        for path in app_dir.rglob("*.py")
        if pattern.search(path.read_text(encoding="utf-8"))
    ]
    assert offenders == []
