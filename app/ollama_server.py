"""Starts Ollama when something needs it, and stops it when the app closes.

Ollama is the free program that runs the local AI: it finds the best clips,
spots repeated speech and writes recap scripts. It is only ever stopped here if
it was started here.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import tempfile
import time
from pathlib import Path
from urllib.error import HTTPError
from urllib.parse import urlparse
from urllib.request import urlopen

START_SECONDS = 30.0
STARTED_FILE = Path(tempfile.gettempdir()) / "shortsfactory_started_ollama.txt"
_HIDDEN = getattr(subprocess, "CREATE_NO_WINDOW", 0)


def answers(host: str, timeout: float = 2.0) -> bool:
    try:
        with urlopen(f"{host.rstrip('/')}/api/version", timeout=timeout):
            return True
    except HTTPError:
        return True  # something is there; the real request will say what is wrong
    except (OSError, ValueError):
        return False


def find_program() -> str | None:
    found = shutil.which("ollama")
    if found:
        return found
    usual = Path(os.environ.get("LOCALAPPDATA", "")) / "Programs" / "Ollama" / "ollama.exe"
    return str(usual) if usual.is_file() else None


def ensure_running(host: str, say=print, wait: float = START_SECONDS) -> bool:
    """True when Ollama answers, starting it first if it is on this computer."""
    if answers(host):
        return True
    if urlparse(host).hostname not in {"127.0.0.1", "localhost", "::1"}:
        return False
    program = find_program()
    if program is None:
        return False
    say("Starting Ollama...")
    try:
        # Its output goes nowhere: holding on to ours would make whoever started
        # this script wait for Ollama to end too.
        process = subprocess.Popen(
            [program, "serve"], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL, creationflags=_HIDDEN,
        )
    except OSError as exc:
        say(f"Ollama could not be started: {exc}")
        return False
    STARTED_FILE.write_text(str(process.pid), encoding="utf-8")
    deadline = time.monotonic() + wait
    while time.monotonic() < deadline:
        if answers(host, 1.0):
            say("Ollama is ready.")
            return True
        if process.poll() is not None:
            break
        time.sleep(0.25)
    return answers(host)


def stop_if_started() -> bool:
    """Called when the app closes. Leaves an Ollama it didn't start alone."""
    try:
        pid = int(STARTED_FILE.read_text(encoding="utf-8"))
        STARTED_FILE.unlink()
    except (OSError, ValueError):
        return False
    # Windows reuses process numbers, so the name has to match as well.
    done = subprocess.run(
        ["taskkill", "/F", "/T", "/FI", f"PID eq {pid}", "/FI", "IMAGENAME eq ollama.exe"],
        capture_output=True, text=True, creationflags=_HIDDEN, check=False,
    )
    return str(pid) in done.stdout
