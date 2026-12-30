"""Saving and loading files that hold the user's own work.

Plain ``write_text`` empties the file before filling it again, so a crash or a
full disk in between leaves half a file; the old loaders then read that as "no
edits" and the next save made the loss permanent. Here a save either happens
completely or not at all, the previous version is kept beside it as ``.bak``,
and a file that cannot be read is set aside instead of being overwritten.
"""
from __future__ import annotations

import json
import os
import time
from pathlib import Path
from typing import Any


def backup_path(path: Path) -> Path:
    return path.with_name(path.name + ".bak")


def _replace(source: Path, target: Path) -> None:
    # Windows refuses the swap while an antivirus scan or another process has
    # the target open; that clears within a moment.
    for attempt in range(8):
        try:
            os.replace(source, target)
            return
        except PermissionError:
            if attempt == 7:
                raise
            time.sleep(0.05 * (attempt + 1))


def write_text_atomic(path: Path, text: str, *, durable: bool = True) -> None:
    """``durable`` also survives a power cut, at the cost of a slower write."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(f".{path.name}.{os.getpid()}.tmp")
    try:
        with temporary.open("w", encoding="utf-8") as handle:
            handle.write(text)
            if durable:
                handle.flush()
                os.fsync(handle.fileno())
        _replace(temporary, path)
    finally:
        temporary.unlink(missing_ok=True)


def _parse_object(path: Path) -> dict[str, Any] | None:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) else None


def read_json_or_empty(path: Path) -> dict[str, Any]:
    """For files a step can do without: anything missing or unreadable is ``{}``."""
    return _parse_object(Path(path)) or {}


def read_json_required(path: Path) -> dict[str, Any]:
    """For files a step cannot run without: a missing or broken one stops it."""
    path = Path(path)
    if not path.exists():
        raise FileNotFoundError(f"File not found: {path}")
    return json.loads(path.read_text(encoding="utf-8"))


def write_json_atomic(
    path: Path, payload: dict[str, Any], *, keep_backup: bool = False, durable: bool = True
) -> None:
    path = Path(path)
    text = json.dumps(payload, indent=2, ensure_ascii=False) + "\n"
    if keep_backup and _parse_object(path) is not None:
        write_text_atomic(
            backup_path(path), path.read_text(encoding="utf-8"), durable=durable
        )
    write_text_atomic(path, text, durable=durable)


def read_json_recovering(path: Path) -> dict[str, Any]:
    """The saved object, falling back to its backup. ``{}`` if there is neither.

    A damaged file is renamed to ``<name>.damaged-<time>`` so the next save
    cannot destroy whatever is still readable in it."""
    path = Path(path)
    if not path.exists():
        return {}
    data = _parse_object(path)
    if data is not None:
        return data
    recovered = _parse_object(backup_path(path))
    try:
        damaged = path.with_name(f"{path.name}.damaged-{time.strftime('%Y%m%d-%H%M%S')}")
        _replace(path, damaged)
        outcome = "used the previous save" if recovered is not None else "no backup was available"
        print(f"WARNING: {path.name} was damaged; kept it as {damaged.name} and {outcome}.")
    except OSError:
        pass
    return recovered or {}
