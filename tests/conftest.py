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
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "app"))

from PySide6 import QtCore  # noqa: E402

_RealSettings = QtCore.QSettings


class _SandboxSettings(_RealSettings):
    def __init__(self, *_args, **_kwargs):
        super().__init__(str(_SANDBOX / "settings.ini"), _RealSettings.Format.IniFormat)


QtCore.QSettings = _SandboxSettings


def pytest_unconfigure(config):
    import shutil

    shutil.rmtree(_SANDBOX, ignore_errors=True)
