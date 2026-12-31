"""The narrator is started when needed, and only stopped if the app started it."""

from __future__ import annotations

import subprocess

import pytest

import narrator_server as narrator
import ollama_server

API = "http://127.0.0.1:5005"


@pytest.fixture
def computer(monkeypatch, tmp_path):
    """Orpheus is installed and not running; starting it makes it answer."""
    state = {"up": False, "ollama": True, "starts": [], "dies": False}
    python = tmp_path / "venv" / "Scripts" / "python.exe"
    python.parent.mkdir(parents=True)
    python.touch()
    (tmp_path / ".env").write_text("ORPHEUS_API_URL=http://127.0.0.1:11434/api/generate\n")

    class Started:
        pid = 4321

        def poll(self):
            return 1 if state["dies"] else None

    def popen(command, **options):
        state["starts"].append((command, options))
        state["up"] = not state["dies"]
        if state["dies"]:
            options["stdout"].write("Traceback\nNo module named torch\n")
        return Started()

    monkeypatch.setattr(narrator, "FOLDER", tmp_path)
    monkeypatch.setattr(narrator, "_python", lambda: python)
    monkeypatch.setattr(narrator, "LOG", tmp_path / "logs" / "narrator.log")
    monkeypatch.setattr(narrator, "STARTED_FILE", tmp_path / "started.txt")
    monkeypatch.setattr(narrator, "answers", lambda *_: state["up"])
    monkeypatch.setattr(narrator.subprocess, "Popen", popen)
    monkeypatch.setattr(ollama_server, "answers", lambda *_: state["ollama"])
    monkeypatch.setattr(ollama_server, "ensure_running", lambda *_: state["ollama"])
    return state


def quiet(_words):
    pass


def test_it_is_started_on_this_computer_only(computer):
    assert not narrator.is_ready(API)
    narrator.ensure_running(API, quiet)
    command, options = computer["starts"][0]
    assert command[-4:] == ["--host", "127.0.0.1", "--port", "5005"]
    assert options["cwd"] == narrator.FOLDER
    assert narrator.is_ready(API)


def test_a_running_one_is_left_alone(computer, monkeypatch):
    computer["up"] = True
    monkeypatch.setattr(narrator.subprocess, "run", lambda *_a, **_k: pytest.fail("stopped it"))
    narrator.ensure_running(API, quiet)
    assert not computer["starts"] and not narrator.stop_if_started()


def test_it_needs_ollama_too(computer):
    computer.update(up=True, ollama=False)
    assert not narrator.is_ready(API)
    with pytest.raises(narrator.NarratorProblem, match="Ollama"):
        narrator.ensure_running(API, quiet)


def test_a_failed_start_says_why(computer, monkeypatch):
    computer["dies"] = True
    monkeypatch.setattr(
        narrator.subprocess, "run", lambda command, **_o: subprocess.CompletedProcess(command, 0, "", "")
    )
    with pytest.raises(narrator.NarratorProblem, match="No module named torch"):
        narrator.ensure_running(API, quiet)


def test_when_it_is_not_installed(computer, monkeypatch, tmp_path):
    monkeypatch.setattr(narrator, "_python", lambda: tmp_path / "nothing")
    with pytest.raises(narrator.NarratorProblem, match="isn't installed"):
        narrator.ensure_running(API, quiet)


@pytest.mark.parametrize("belongs_to, stops", [
    (r"C:\x\Orpheus-FastAPI\venv\Scripts\python.exe -m uvicorn", True),
    (r"C:\other\python.exe", False),  # Windows gave the number to something else
])
def test_only_the_narrator_itself_is_stopped(computer, monkeypatch, belongs_to, stops):
    narrator.ensure_running(API, quiet)
    ran = []

    def run(command, **_options):
        ran.append(command[0])
        return subprocess.CompletedProcess(command, 0, belongs_to, "")

    monkeypatch.setattr(narrator.subprocess, "run", run)
    assert narrator.stop_if_started() is stops
    assert ("taskkill" in ran) is stops
    assert not narrator.stop_if_started()
