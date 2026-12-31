"""Starts the narrator's voice (Orpheus) when a Recap needs it.

Orpheus is a separate program with its own Python, in the Orpheus-FastAPI
folder. It thinks with Ollama, so that is started too. It is only stopped here
if it was started here.
"""

from __future__ import annotations

import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from urllib.error import HTTPError
from urllib.parse import urlparse
from urllib.request import urlopen

import ollama_server
from pipeline_paths import ROOT, WORK_DIR

FOLDER = ROOT / "Orpheus-FastAPI"
LOG = WORK_DIR / "logs" / "narrator.log"
STARTED_FILE = Path(tempfile.gettempdir()) / "shortsfactory_started_narrator.txt"
START_SECONDS = 120.0
_HIDDEN = getattr(subprocess, "CREATE_NO_WINDOW", 0)


class NarratorProblem(Exception):
    """In words for the window."""


def answers(api: str, timeout: float = 2.0) -> bool:
    try:
        with urlopen(f"{api.rstrip('/')}/v1/audio/voices", timeout=timeout):
            return True
    except HTTPError:
        return True
    except (OSError, ValueError):
        return False


def _python() -> Path:
    inside = "Scripts/python.exe" if sys.platform == "win32" else "bin/python"
    return FOLDER / "venv" / inside


def _ollama_address() -> str:
    """Where Orpheus was told to find Ollama, or nothing if it uses something else."""
    try:
        settings = (FOLDER / ".env").read_text(encoding="utf-8")
    except OSError:
        return ""
    for line in settings.splitlines():
        name, _, value = line.partition("=")
        if name.strip() == "ORPHEUS_API_URL" and "/api/generate" in value:
            address = urlparse(value.strip())
            return f"{address.scheme}://{address.netloc}"
    return ""


def is_ready(api: str) -> bool:
    ollama = _ollama_address()
    return answers(api, 0.5) and (not ollama or ollama_server.answers(ollama, 0.5))


def ensure_running(api: str, say=print, wait: float = START_SECONDS) -> None:
    """Returns when the narrator can speak, or raises NarratorProblem."""
    ollama = _ollama_address()
    if ollama and not ollama_server.ensure_running(ollama, say):
        raise NarratorProblem("The narrator needs Ollama, and Ollama couldn't be started.")
    if answers(api):
        return
    where = urlparse(api)
    if where.hostname not in {"127.0.0.1", "localhost"}:
        raise NarratorProblem(f"The narrator isn't answering at {api}.")
    if not _python().is_file():
        raise NarratorProblem(
            f"The narrator isn't installed on this computer. It belongs in {FOLDER}."
        )
    say("Starting the narrator...")
    LOG.parent.mkdir(parents=True, exist_ok=True)
    with LOG.open("w", encoding="utf-8") as log:
        process = subprocess.Popen(
            # Only reachable from this computer, so Windows has no reason to ask.
            [_python(), "-m", "uvicorn", "app:app", "--host", "127.0.0.1",
             "--port", str(where.port or 5005)],
            cwd=FOLDER, stdin=subprocess.DEVNULL, stdout=log, stderr=log,
            # It prints emoji, which a plain text file can't take otherwise.
            env={**os.environ, "PYTHONIOENCODING": "utf-8"}, creationflags=_HIDDEN,
        )
    STARTED_FILE.write_text(str(process.pid), encoding="utf-8")
    deadline = time.monotonic() + wait
    while time.monotonic() < deadline:
        if answers(api, 1.0):
            say("The narrator is ready.")
            return
        if process.poll() is not None:
            break
        time.sleep(0.25)
    stop_if_started()
    raise NarratorProblem(f"The narrator couldn't start. {_last_line()}".strip())


def _last_line() -> str:
    try:
        lines = LOG.read_text(encoding="utf-8", errors="replace").strip().splitlines()
    except OSError:
        return ""
    return lines[-1] if lines else ""


def stop_if_started() -> bool:
    """Called when the app closes, or it would keep running with nothing to show it."""
    try:
        pid = int(STARTED_FILE.read_text(encoding="utf-8"))
        STARTED_FILE.unlink()
    except (OSError, ValueError):
        return False
    # Windows reuses process numbers, so make sure it is still the narrator.
    asked = subprocess.run(
        ["powershell", "-NoProfile", "-Command",
         f"(Get-CimInstance Win32_Process -Filter 'ProcessId={pid}').CommandLine"],
        capture_output=True, text=True, errors="replace", creationflags=_HIDDEN, check=False,
    )
    if "Orpheus-FastAPI" not in asked.stdout:
        return False
    done = subprocess.run(
        ["taskkill", "/F", "/T", "/PID", str(pid)],
        capture_output=True, creationflags=_HIDDEN, check=False,
    )
    return done.returncode == 0
