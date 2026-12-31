"""What the desktop icon runs: opens ShortsFactory without a black text window.

Clicking it twice brings the open app forward instead of starting a second one,
because two at once would write over each other's files. If the app can't start,
it says why. The icon itself is put on the desktop by make_shortcut.ps1.
"""

from __future__ import annotations

import ctypes
import subprocess
import sys
from ctypes import wintypes
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PYTHON = ROOT / ".venv" / "Scripts" / "python.exe"
NAME = "ShortsFactory"
ALREADY_EXISTS = 183
RESTORE = 9
WARNING_ON_TOP = 0x30 | 0x10000

user32 = ctypes.WinDLL("user32", use_last_error=True)
kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)


def open_window() -> int:
    """The app's main window, or 0. A folder can have the same name, so it also
    has to be a Qt window."""
    found = []

    @ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    def look(window, _extra):
        title, kind = ctypes.create_unicode_buffer(64), ctypes.create_unicode_buffer(64)
        user32.GetWindowTextW(window, title, 64)
        user32.GetClassNameW(window, kind, 64)
        if title.value == NAME and kind.value.startswith("Qt") and user32.IsWindowVisible(window):
            found.append(window)
        return True

    user32.EnumWindows(look, 0)
    return found[0] if found else 0


def bring_forward(window: int) -> None:
    if user32.IsIconic(window):
        user32.ShowWindow(window, RESTORE)
    user32.SetForegroundWindow(window)


def say(words: str) -> None:
    user32.MessageBoxW(None, words, NAME, WARNING_ON_TOP)


def why_it_stopped() -> str:
    """Tries to load the app once more, just to read the error."""
    check = subprocess.run(
        [PYTHON, "-c", "import app.gui"], cwd=ROOT, capture_output=True,
        text=True, errors="replace", creationflags=subprocess.CREATE_NO_WINDOW,
    )
    lines = check.stderr.strip().splitlines()
    return lines[-1] if check.returncode and lines else "Details are in output\\logs\\app.log."


def main() -> None:
    window = open_window()
    if window:
        bring_forward(window)
        return
    # Held until the app closes. Covers the seconds before its window is there.
    only_one = kernel32.CreateMutexW(None, False, f"Local\\{NAME}Icon")
    if not only_one or ctypes.get_last_error() == ALREADY_EXISTS:
        return
    if not PYTHON.exists():
        say(f"ShortsFactory couldn't start. This is missing:\n\n{PYTHON}")
        return
    # A hidden text window, not none at all: without one, every helper program
    # the app runs would flash up its own.
    app = subprocess.Popen(
        [PYTHON, "-m", "app.gui", *sys.argv[1:]], cwd=ROOT,
        creationflags=subprocess.CREATE_NO_WINDOW,
    )
    if app.wait():
        say(f"ShortsFactory stopped unexpectedly.\n\n{why_it_stopped()}")


if __name__ == "__main__":
    main()
