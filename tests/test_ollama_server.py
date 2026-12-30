"""Ollama is started when needed, and only stopped if the app started it."""

from __future__ import annotations

import subprocess

import pytest

import ollama_server
from tools import batch_shorts

HOST = "http://127.0.0.1:11434"


class _Started:
    pid = 4321

    def poll(self):
        return None


@pytest.fixture
def computer(monkeypatch, tmp_path):
    """Ollama is installed and not running; starting it makes it answer."""
    state = {"up": False, "commands": []}

    def popen(command, **options):
        state["commands"].append((command, options))
        state["up"] = True
        return _Started()

    monkeypatch.setattr(ollama_server, "find_program", lambda: "ollama.exe")
    monkeypatch.setattr(ollama_server, "answers", lambda *_: state["up"])
    monkeypatch.setattr(ollama_server.subprocess, "Popen", popen)
    monkeypatch.setattr(ollama_server, "STARTED_FILE", tmp_path / "started.txt")
    return state


def test_it_is_started_when_it_is_not_running(computer):
    assert ollama_server.ensure_running(HOST, lambda _words: None)
    command, options = computer["commands"][0]
    assert command == ["ollama.exe", "serve"]
    # Sharing our output would keep the window waiting for Ollama to end.
    assert options["stdout"] == options["stderr"] == subprocess.DEVNULL
    assert ollama_server.STARTED_FILE.read_text() == "4321"


def test_a_running_one_is_left_alone_and_never_stopped(computer, monkeypatch):
    computer["up"] = True
    monkeypatch.setattr(ollama_server.subprocess, "run", lambda *_a, **_k: pytest.fail("stopped it"))
    assert ollama_server.ensure_running(HOST)
    assert computer["commands"] == []
    assert ollama_server.stop_if_started() is False


def test_closing_the_app_stops_the_one_it_started_once(computer, monkeypatch):
    stopped = []

    def run(command, **_options):
        stopped.append(command)
        return subprocess.CompletedProcess(command, 0, "SUCCESS: PID 4321 terminated", "")

    monkeypatch.setattr(ollama_server.subprocess, "run", run)
    ollama_server.ensure_running(HOST, lambda _words: None)
    assert ollama_server.stop_if_started() is True
    assert "PID eq 4321" in stopped[0] and "IMAGENAME eq ollama.exe" in stopped[0]
    assert ollama_server.stop_if_started() is False


def test_nothing_is_started_for_another_computer_or_without_ollama(computer, monkeypatch):
    assert not ollama_server.ensure_running("http://192.168.1.20:11434")
    monkeypatch.setattr(ollama_server, "find_program", lambda: None)
    assert not ollama_server.ensure_running(HOST)
    assert computer["commands"] == []


def test_a_failed_batch_step_shows_what_it_said(tmp_path):
    log = tmp_path / "analyze.log"
    log.write_text("one\ntwo\n\nIt isn't installed.\nGet it here\n\n", encoding="utf-8")
    assert batch_shorts.last_lines(log, 2) == ["It isn't installed.", "Get it here"]
