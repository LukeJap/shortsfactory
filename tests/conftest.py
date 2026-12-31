"""Keep the tests away from the user's real edits and app settings.

Runs before any app module is imported. Several GUI tests save an editor plan
through the real code path; without this they wrote fixture clips over
output/editor_asset_plan.json and preferences into the Windows registry.
"""
import os
import sys
import tempfile
from pathlib import Path

_SANDBOX = Path(tempfile.mkdtemp(prefix="shortsfactory_tests_"))
os.environ["SHORTSFACTORY_OUTPUT_DIR"] = str(_SANDBOX / "output")
(_SANDBOX / "output").mkdir()
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
# Without real fonts the hidden test window measures every word far too wide.
if Path("C:/Windows/Fonts").is_dir():
    os.environ.setdefault("QT_QPA_FONTDIR", "C:/Windows/Fonts")
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "app"))

import pytest  # noqa: E402
from PySide6 import QtCore  # noqa: E402

_RealSettings = QtCore.QSettings

import ollama_server  # noqa: E402

# No test may start or stop the real one.
ollama_server.find_program = lambda: None
ollama_server.STARTED_FILE = _SANDBOX / "started_ollama.txt"

import narrator_server  # noqa: E402

narrator_server.FOLDER = _SANDBOX / "no narrator"
narrator_server.STARTED_FILE = _SANDBOX / "started_narrator.txt"
narrator_server.answers = lambda *_args: True


import post_file  # noqa: E402
import post_words  # noqa: E402


def _no_ai(*_args, **_kwargs):
    raise OSError("no AI in tests")


# Exports write a title in the background, and list what is in batches/.
post_words.ask = _no_ai
post_file.BATCHES = _SANDBOX / "batches"


class _SandboxSettings(_RealSettings):
    def __init__(self, *_args, **_kwargs):
        super().__init__(str(_SANDBOX / "settings.ini"), _RealSettings.Format.IniFormat)


QtCore.QSettings = _SandboxSettings


@pytest.fixture(autouse=True)
def _throw_away_closed_windows():
    """deleteLater() only happens while the app itself runs. Without this every
    test's window stayed, and restyling them all took minutes."""
    yield
    if QtCore.QCoreApplication.instance() is not None:
        QtCore.QCoreApplication.sendPostedEvents(None, QtCore.QEvent.Type.DeferredDelete)


def pytest_unconfigure(config):
    import shutil

    shutil.rmtree(_SANDBOX, ignore_errors=True)
